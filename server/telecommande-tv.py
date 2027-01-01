#!/usr/bin/env python3
"""Télécommande web du Fire Stick, servie par le NAS (ADB). Python stdlib uniquement.

Installation / mise à jour sur le NAS :
  sudo curl -fsSL -o /usr/local/bin/telecommande-tv.py \
    https://raw.githubusercontent.com/Nomacast/FireStick/main/server/telecommande-tv.py
  sudo systemctl restart telecommande-tv

Menus Audio / Sous-titres et barre de temps : JELLYFIN_CLE (clé API) et JELLYFIN_URL, lues dans l'environnement du service.
"""
import datetime, hashlib, http.server, json, os, re, subprocess, threading, time, urllib.request

FIRESTICK = os.environ.get("FIRESTICK", "192.168.1.127:5555")
PORT = int(os.environ.get("PORT", "8110"))
JETON = os.environ.get("JETON", "")
BT_CLAVIER = os.environ.get("BT_CLAVIER", "http://127.0.0.1:8111")  # réveil Bluetooth (bt-clavier.py)
LANCEUR = os.environ.get("LANCEUR", "com.spocky.projengmenu/.ui.home.MainActivity")  # Projectivy

JELLYFIN_URL = os.environ.get("JELLYFIN_URL", "http://127.0.0.1:8096").rstrip("/")
JELLYFIN_CLE = os.environ.get("JELLYFIN_CLE", "")

# Applis lancées directement (premier paquet installé trouvé)
APPLIS = {
    "jellyfin": ["org.jellyfin.androidtv"],
    "smarttube": ["org.smarttube.stable", "org.smarttube.beta", "app.smarttube.fdroid",
                  "com.teamsmart.videomanager.tv", "com.liskovsoft.smarttubetv.beta", "com.liskovsoft.smarttubetv"],
    "moonlight": ["com.limelight"],
}

TOUCHES = {
    "haut": 19, "bas": 20, "gauche": 21, "droite": 22, "ok": 23,
    "retour": 4, "accueil": 3, "menu": 82,
    "lecture": 85, "recul": 89, "avance": 90,
    "volplus": 24, "volmoins": 25, "muet": 164,
}

verrou = threading.Lock()


def adb(*args, timeout=8):
    return subprocess.run(["adb", "-s", FIRESTICK, *args],
                          capture_output=True, text=True, timeout=timeout)


def reconnecter(timeout=10):
    subprocess.run(["adb", "disconnect", FIRESTICK], capture_output=True)
    subprocess.run(["adb", "connect", FIRESTICK], capture_output=True, timeout=timeout)


def shell(*cmd):
    """Exécute une commande sur le Fire Stick ; reconnecte une fois si besoin.
    Renvoie (ok, sortie)."""
    with verrou:
        sortie = ""
        for _ in range(2):
            try:
                r = adb("shell", *cmd)
                sortie = (r.stdout + r.stderr).strip()
                if r.returncode == 0 and "Error" not in sortie:
                    return True, sortie
            except Exception as e:
                sortie = str(e)
            try:
                reconnecter()
            except Exception:
                pass
        if re.search(r"timed out|offline|not found|no devices|unauthorized|refused|No route", sortie) and "inaccessible" not in sortie:
            sortie = "le Fire Stick ne répond pas"
        return False, sortie


# Pages des réglages Fire OS 8 : les actions android.settings.* n'y mènent pas
# (BLUETOOTH_SETTINGS inconnue, SETTINGS renvoyée sur l'accueil Amazon). On essaie dans l'ordre.
PAGE_BLUETOOTH = (
    "-a com.amazon.device.settings.action.INPUT_DEVICES",
    "-n com.amazon.tv.settings.v2/.tv.controllers_bluetooth_devices.ControllersAndBluetoothActivity",
    "-a com.amazon.device.settings.action.HURLEY",
)
PAGE_PARAMETRES = (
    "-n com.amazon.tv.launcher/.ui.MainSettingsActivity",
    "-a android.settings.SETTINGS",
)


def ouvrir_page(choix):
    essais = "; ".join(f'o=$(am start {c} 2>&1); case "$o" in *Error*|*Exception*) ;; *) exit 0;; esac' for c in choix)
    return shell(essais + "; echo Error: page introuvable sur ce Fire Stick; exit 1")


# ---------- État (pastille + Bluetooth), mis en cache 3 s ----------

_etat = {"t": 0, "val": None}
_verrou_etat = threading.Lock()
CMD_ETAT = "dumpsys power | grep -m1 mWakefulness=; echo BT=$(settings get global bluetooth_on)"


def etat():
    with _verrou_etat:
        if _etat["val"] and time.time() - _etat["t"] < 3:
            return _etat["val"]
        val = {"tv": "injoignable", "bt": False}
        try:
            r = adb("shell", CMD_ETAT, timeout=3)
            if "mWakefulness" not in r.stdout:
                subprocess.run(["adb", "connect", FIRESTICK], capture_output=True, timeout=4)
                r = adb("shell", CMD_ETAT, timeout=3)
            out = r.stdout
            if "mWakefulness" in out:
                val["tv"] = "allume" if "Awake" in out else "veille"
                val["bt"] = "BT=1" in out
        except Exception:
            pass
        _etat.update(t=time.time(), val=val)
        return val


def oublier_etat():
    _etat["t"] = 0


# ---------- Page ----------

IC = {
    "haut": '<path d="M6 15l6-6 6 6"/>',
    "bas": '<path d="M6 9l6 6 6-6"/>',
    "gauche": '<path d="M15 6l-6 6 6 6"/>',
    "droite": '<path d="M9 6l6 6-6 6"/>',
    "retour": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 010 11H11"/>',
    "accueil": '<path d="M3 11l9-8 9 8"/><path d="M5.5 9.5V20h13V9.5"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "recul": '<path d="M11 6l-7 6 7 6zM20 6l-7 6 7 6z"/>',
    "lecture": '<path d="M5 5l9 7-9 7z"/><path d="M17.5 5v14M21 5v14"/>',
    "avance": '<path d="M13 6l7 6-7 6zM4 6l7 6-7 6z"/>',
    "power": '<path d="M12 3v9"/><path d="M6.4 6.6a8 8 0 1011.2 0"/>',
    "envoyer": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "reglages": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 014 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 010 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
    "audio": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "soustitres": '<rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M6 11h5M14 11h4M6 15h8M17 15h1"/>',
    "enceinte": '<rect x="6" y="2" width="12" height="20" rx="2.5"/><circle cx="12" cy="14" r="3.5"/><path d="M12 6.5h.01"/>',
}


def ic(nom):
    return f'<svg viewBox="0 0 24 24">{IC[nom]}</svg>'


PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#0b0b0f"><title>Fire Stick</title>
<style>
:root{--acc:#ff9f1a;--bg:#0b0b0f;--btn:#1b1c22;--btn2:#272832;--ligne:#2c2d36;--txt:#ececf1;--mut:#9a9ba6}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{height:100%;margin:0}
body{background:radial-gradient(130% 90% at 50% 0%,#1f2029 0%,var(--bg) 62%) fixed;color:var(--txt);
 font:15px system-ui,-apple-system,sans-serif;display:flex;flex-direction:column;
 user-select:none;-webkit-user-select:none;overflow-y:auto}
.wrap{margin:auto;display:flex;flex-direction:column;align-items:center;gap:12px;width:100%;max-width:340px;padding:46px 20px 6px}
svg{width:26px;height:26px;fill:none;stroke:currentColor;stroke-width:2.1;stroke-linecap:round;stroke-linejoin:round;transition:transform .08s}
.barre{display:flex;align-items:center;justify-content:space-between;width:100%}
.statut{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--mut);background:var(--btn);padding:8px 14px 8px 12px;border-radius:20px}
.dot{width:9px;height:9px;border-radius:50%;background:#55565f}
.dot.allume{background:#32d74b;box-shadow:0 0 8px #32d74b88}.dot.veille{background:#ff9f1a}.dot.injoignable{background:#ff453a}
.pw{width:46px;height:46px;border-radius:50%;border:1px solid #4a2a2a;background:#1d1416;color:#ff6b5e;display:flex;align-items:center;justify-content:center;touch-action:none}
.pw svg{width:22px;height:22px}
.pw:active{background:#ff453a;color:#141414;transform:scale(.92)}
.pad{position:relative;width:244px;height:244px;border-radius:50%;touch-action:none;
 background:radial-gradient(circle at 50% 30%,#2b2c36,#15161b 72%);
 box-shadow:0 22px 48px rgba(0,0,0,.65),inset 0 1px 0 rgba(255,255,255,.07),inset 0 -2px 6px rgba(0,0,0,.4)}
.pad>.f{position:absolute;display:flex;align-items:center;justify-content:center;color:var(--mut)}
.pad>.f svg{width:30px;height:30px}
.f.h{top:0;left:76px;width:92px;height:76px}.f.b{bottom:0;left:76px;width:92px;height:76px}
.f.g{left:0;top:76px;width:76px;height:92px}.f.d{right:0;top:76px;width:76px;height:92px}
.f.on{color:var(--acc)}.f.on svg{transform:scale(.85)}
.ok{position:absolute;left:76px;top:76px;width:92px;height:92px;border-radius:50%;display:flex;align-items:center;justify-content:center;
 background:radial-gradient(circle at 50% 28%,#383944,#1d1e25);color:var(--txt);font-weight:700;font-size:17px;letter-spacing:.1em;
 box-shadow:0 8px 18px rgba(0,0,0,.55),inset 0 1px 0 rgba(255,255,255,.09);transition:transform .08s}
.ok.on{background:var(--acc);color:#141414;transform:scale(.95)}
.row{display:flex;gap:22px;justify-content:center}
.r{width:60px;height:60px;border-radius:50%;border:0;background:var(--btn);color:var(--txt);display:flex;align-items:center;justify-content:center;
 box-shadow:0 8px 16px rgba(0,0,0,.45),inset 0 1px 0 rgba(255,255,255,.06);transition:transform .08s}
.r:active{transform:scale(.9);background:var(--btn2);color:var(--acc)}
.pill{width:100%;display:flex;background:var(--btn);border-radius:28px;overflow:hidden;box-shadow:0 8px 16px rgba(0,0,0,.4),inset 0 1px 0 rgba(255,255,255,.05)}
.pill button{flex:1;height:52px;border:0;background:none;color:var(--txt);display:flex;align-items:center;justify-content:center;padding:0;font-size:14px;font-weight:600}
.pill button svg{width:22px;height:22px}
.pill button+button{border-left:1px solid var(--ligne)}
.pill button:active{background:var(--btn2);color:var(--acc)}
.txt{display:flex;align-items:center;width:100%;gap:8px;background:var(--btn);border-radius:28px;padding:6px 6px 6px 20px;box-shadow:inset 0 1px 0 rgba(255,255,255,.05)}
.txt input{flex:1;min-width:0;border:0;background:none;color:var(--txt);font-size:15px;outline:none}
.txt input::placeholder{color:#6d6e78}
.txt button{width:42px;height:42px;flex:none;border-radius:50%;border:0;background:var(--acc);color:#141414;display:flex;align-items:center;justify-content:center}
.txt button svg{width:22px;height:22px}
.txt button:active{transform:scale(.92)}
.bas{display:flex;gap:12px;width:100%}
.c{flex:1;height:50px;border-radius:28px;border:1px solid var(--ligne);background:none;color:var(--txt);font-size:15px;
 display:flex;gap:10px;align-items:center;justify-content:center;touch-action:none}
.c svg{width:21px;height:21px}
.c:active{border-color:var(--acc);color:var(--acc)}
.c.actif{border-color:#0a84ff;color:#5eb0ff}
.sel{position:relative;gap:8px;padding:0 14px;overflow:hidden}
.sel select{flex:1;min-width:0;background:transparent;border:0;color:var(--txt);font-size:15px;outline:none;
 appearance:none;-webkit-appearance:none;text-overflow:ellipsis;padding-right:14px;
 background-image:linear-gradient(45deg,transparent 50%,var(--mut) 50%),linear-gradient(135deg,var(--mut) 50%,transparent 50%);
 background-position:right 6px center,right 1px center;background-size:5px 5px,5px 5px;background-repeat:no-repeat}
.sel select:disabled{color:var(--mut);opacity:1}
.sel select option{background:#1b1c22;color:var(--txt)}
.temps{width:100%;margin-bottom:-8px}
.temps.off{opacity:.35}
.temps input{display:block;width:100%;height:28px;margin:0;background:none;appearance:none;-webkit-appearance:none;outline:none;touch-action:pan-y}
.temps input::-webkit-slider-runnable-track{height:6px;border-radius:3px;
 background:linear-gradient(to right,var(--acc) var(--p,0%),#33343e var(--p,0%))}
.temps input::-webkit-slider-thumb{-webkit-appearance:none;width:22px;height:22px;margin-top:-8px;border-radius:50%;background:var(--acc);
 border:0;box-shadow:0 2px 8px rgba(0,0,0,.6)}
.temps.off input::-webkit-slider-thumb{visibility:hidden}
.temps div{display:flex;justify-content:space-between;align-items:center;height:24px;font-size:13px;color:var(--mut);font-variant-numeric:tabular-nums}
.temps.vise #pos{color:var(--acc);font-size:20px;font-weight:700}
#msg{min-height:18px;font-size:13px;color:#ff6b5e;text-align:center;margin-top:-8px}
</style></head><body><div class="wrap">
<div class="barre">
 <div class="statut"><span class="dot" id="dot"></span><span id="lbl">…</span></div>
 <button class="pw" id="pw" title="Appui : veille / réveil — appui long : redémarrer">@power@</button>
</div>
<div class="pad" id="pad">
 <div class="f h" data-p="haut">@haut@</div>
 <div class="f g" data-p="gauche">@gauche@</div>
 <div class="ok" data-p="ok">OK</div>
 <div class="f d" data-p="droite">@droite@</div>
 <div class="f b" data-p="bas">@bas@</div>
</div>
<div class="row">
 <button class="r" data-k="retour">@retour@</button>
 <button class="r" data-k="accueil">@accueil@</button>
 <button class="r" data-k="menu">@menu@</button>
</div>
<div class="pill">
 <button data-app="jellyfin">Jellyfin</button><button data-app="smarttube">SmartTube</button><button data-app="moonlight">Moonlight</button>
</div>
<div class="temps off" id="temps">
 <input type="range" id="bar" min="0" max="1" value="0" step="1" aria-label="Position dans la vidéo" disabled>
 <div><span id="pos">--:--</span><span id="dur">--:--</span></div>
</div>
<div class="pill"><button data-k="recul">@recul@</button><button data-k="lecture">@lecture@</button><button data-k="avance">@avance@</button></div>
<div class="bas">
 <label class="c sel">@audio@<select id="aud" aria-label="Piste audio" disabled><option>Audio</option></select></label>
 <label class="c sel">@soustitres@<select id="st" aria-label="Sous-titres" disabled><option>Sous-titres</option></select></label>
</div>
<div class="txt"><input id="t" placeholder="Texte à envoyer" enterkeyhint="send"><button id="env">@envoyer@</button></div>
<div class="bas">
 <button class="c" id="reg">@reglages@<span>Paramètres</span></button>
 <label class="c sel">@enceinte@<select id="enc"><option value="aucune">Aucune enceinte</option><option value="ajouter">+ Ajouter une enceinte…</option></select></label>
</div>
<div id="msg"></div>
</div>
<script>
let j=new URLSearchParams(location.search).get('j');
try{ if(j) localStorage.setItem('j',j); else j=localStorage.getItem('j'); }catch(e){}
const msgEl=document.getElementById('msg');
function msg(t){msgEl.textContent=t||'';}
function vib(p){if(navigator.vibrate)navigator.vibrate(p||10);}
function post(url,body){
  return fetch(url,{method:'POST',headers:{'X-Jeton':j||''},body:body||''})
   .then(r=>r.text().then(t=>{msg(r.ok?'':('Erreur '+r.status+(t?' : '+t:'')));return r.ok;}))
   .catch(()=>{msg('NAS injoignable');return false;});
}
function touche(k){vib();return post('/touche/'+k);}

/* Boutons simples (avec répétition si data-r) */
document.querySelectorAll('[data-k]').forEach(b=>{
  let t1,t2; const k=b.dataset.k;
  const stop=()=>{clearTimeout(t1);clearInterval(t2)};
  b.addEventListener('pointerdown',e=>{e.preventDefault();touche(k);
    if(b.hasAttribute('data-r')) t1=setTimeout(()=>{t2=setInterval(()=>touche(k),160)},450);});
  ['pointerup','pointerleave','pointercancel'].forEach(ev=>b.addEventListener(ev,stop));
});

/* Applis */
document.querySelectorAll('[data-app]').forEach(b=>b.addEventListener('click',()=>{vib();post('/appli/'+b.dataset.app);}));

/* Croix : appui, maintien (répétition) et glissement */
const pad=document.getElementById('pad');
let sx=null,sy=0,k0=null,glisse=false,tm,ti;
function flash(k){const el=pad.querySelector('[data-p="'+k+'"]');if(!el)return;el.classList.add('on');setTimeout(()=>el.classList.remove('on'),140);}
function envoiPad(k){flash(k);touche(k);}
pad.addEventListener('pointerdown',e=>{
  e.preventDefault();pad.setPointerCapture(e.pointerId);
  sx=e.clientX;sy=e.clientY;glisse=false;
  const el=e.target.closest('[data-p]');k0=el?el.dataset.p:null;
  if(k0&&k0!=='ok'){const k=k0;tm=setTimeout(()=>{k0=null;envoiPad(k);ti=setInterval(()=>envoiPad(k),160);},450);}
});
pad.addEventListener('pointermove',e=>{
  if(sx===null)return;
  const dx=e.clientX-sx,dy=e.clientY-sy;
  if(Math.hypot(dx,dy)<36)return;
  clearTimeout(tm);clearInterval(ti);glisse=true;k0=null;
  envoiPad(Math.abs(dx)>Math.abs(dy)?(dx>0?'droite':'gauche'):(dy>0?'bas':'haut'));
  sx=e.clientX;sy=e.clientY;
});
function finPad(envoyer){clearTimeout(tm);clearInterval(ti);if(envoyer&&!glisse&&k0)envoiPad(k0);sx=null;k0=null;}
pad.addEventListener('pointerup',()=>finPad(true));
pad.addEventListener('pointercancel',()=>finPad(false));

/* Appui court / appui long */
function appuiLong(el,court,long){
  let t,l=false;
  el.addEventListener('pointerdown',e=>{e.preventDefault();l=false;t=setTimeout(()=>{l=true;vib([30,40,30]);long();},900);});
  el.addEventListener('pointerup',()=>{clearTimeout(t);if(!l){vib();court();}});
  ['pointerleave','pointercancel'].forEach(ev=>el.addEventListener(ev,()=>clearTimeout(t)));
}
appuiLong(document.getElementById('pw'),
  ()=>{if(lbl.textContent!=='Allumé'&&lbl.textContent!=='En veille')msg('Réveil en cours…');post('/power').then(()=>setTimeout(maj,1500));},
  ()=>{post('/reboot').then(ok=>{if(ok)msg('Redémarrage du Fire Stick… (1 à 2 min)');});});
document.getElementById('reg').addEventListener('click',()=>{vib();post('/parametres');});

/* Texte */
const champ=document.getElementById('t');
function envoyer(){ if(champ.value){post('/texte',champ.value);champ.value='';} }
document.getElementById('env').onclick=envoyer;
champ.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();envoyer();}});

/* Enceinte Bluetooth */
const enc=document.getElementById('enc');
let encOcc=false,encVal='aucune',encMacs=null,ajout=null;
function choisirEnceinte(mac,nom){
  encOcc=true;msg(mac==='aucune'?'Déconnexion de l’enceinte…':'Connexion à '+nom+'…');
  return fetch('/enceinte',{method:'POST',headers:{'X-Jeton':j||''},body:mac}).then(r=>r.json()).then(d=>{
    encOcc=false;
    if(d.erreur){msg('Enceinte : '+d.erreur);}else{msg('');}
    chargerEnceintes();
  }).catch(()=>{encOcc=false;msg('NAS injoignable');});
}
/* Ajout : ouvre la page Bluetooth de la télé, puis branche l'enceinte dès qu'elle est appairée (3 min) */
function ajouterEnceinte(){
  if(ajout){clearInterval(ajout.t);ajout=null;}
  const connues=encMacs;
  post('/enceinte/ajouter').then(ok=>{
    if(!ok)return;
    msg('Enceinte en mode appairage, puis « Ajouter » sur la télé');
    if(!connues)return;
    const a={connues:connues,fin:Date.now()+180000};
    a.t=setInterval(()=>{
      if(Date.now()>a.fin){clearInterval(a.t);if(ajout===a)ajout=null;return;}
      if(!document.hidden)chargerEnceintes();
    },5000);
    ajout=a;
  });
}
function chargerEnceintes(){
  if(encOcc)return;
  fetch('/enceintes',{method:'POST',headers:{'X-Jeton':j||''}}).then(r=>r.json()).then(d=>{
    if(d.erreur||encOcc){return;}
    encMacs=(d.enceintes||[]).map(e=>e.mac);
    if(ajout){
      const n=(d.enceintes||[]).find(e=>!ajout.connues.includes(e.mac));
      if(n){clearInterval(ajout.t);ajout=null;choisirEnceinte(n.mac,n.nom);return;}
    }
    const choix=(d.enceintes||[]).find(e=>e.connectee||e.connexion);
    enc.innerHTML='<option value="aucune">Aucune enceinte</option>'+
      (d.enceintes||[]).map(e=>'<option value="'+e.mac+'">'+e.nom.replace(/</g,'&lt;')+'</option>').join('')+
      '<option value="ajouter">+ Ajouter une enceinte…</option>';
    enc.value=encVal=choix?choix.mac:'aucune';
    enc.closest('.c').classList.toggle('actif',!!choix);
  }).catch(()=>{});
}
enc.addEventListener('change',()=>{
  vib();
  if(enc.value==='ajouter'){enc.value=encVal;ajouterEnceinte();return;}
  choisirEnceinte(enc.value,enc.options[enc.selectedIndex].text);
});
chargerEnceintes();setInterval(()=>{if(!document.hidden)chargerEnceintes();},20000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)chargerEnceintes();});

/* Pistes audio et sous-titres du média en cours (Jellyfin) */
const PISTES={audio:{el:document.getElementById('aud'),vide:'Audio'},
              soustitres:{el:document.getElementById('st'),vide:'Sous-titres'}};
let pistesErr='';
function remplir(m,liste,actuel){
  const sig=JSON.stringify(liste);
  if(m.sig!==sig){
    m.sig=sig;m.attente=null;
    m.el.replaceChildren(...(liste.length?liste.map(p=>new Option(p.nom,p.index)):[new Option(m.vide,'')]));
    m.el.disabled=!liste.length;
  }
  if(!liste.length)return;
  /* Jellyfin confirme le changement après 3 s en lecture, 15 s en pause */
  if(m.attente){
    if(m.attente.v===String(actuel)){m.attente=null;}
    else if(Date.now()-m.attente.t<20000)return;
    else{m.attente=null;msg('Jellyfin n’a pas confirmé le changement de piste');}
  }
  m.el.value=String(actuel);
}
/* Barre de temps : on glisse, la vidéo saute quand on relâche */
const tps=document.getElementById('temps'),bar=document.getElementById('bar'),
      posEl=document.getElementById('pos'),durEl=document.getElementById('dur');
let tl=null,vise=false,saut=null;   /* tl = dernier temps connu, saut = cible pas encore confirmée */
function hms(s){s=Math.max(0,Math.round(s));const h=Math.floor(s/3600),m=Math.floor(s/60)%60,x=String(s%60).padStart(2,'0');
  return h?h+':'+String(m).padStart(2,'0')+':'+x:m+':'+x;}
function posActuelle(){return Math.min(tl.duree,tl.position+(tl.pause?0:(Date.now()-tl.t)/1000));}
function dessinerTemps(){
  const actif=!!(tl&&tl.duree);
  tps.classList.toggle('off',!actif);bar.disabled=!actif;
  if(!actif){bar.value=0;bar.style.setProperty('--p','0%');posEl.textContent=durEl.textContent='--:--';return;}
  if(+bar.max!==tl.duree)bar.max=tl.duree;
  if(!vise)bar.value=posActuelle();
  bar.style.setProperty('--p',(100*bar.value/tl.duree)+'%');
  posEl.textContent=hms(+bar.value);durEl.textContent=hms(tl.duree);
}
function majTemps(t){
  if(!t||(tl&&t.media!==tl.media)){vise=false;saut=null;tps.classList.remove('vise');}
  if(t&&saut){
    const attendu=saut.v+(t.pause?0:(Date.now()-saut.t)/1000);
    if(Math.abs(t.position-attendu)>15&&Date.now()-saut.t<20000)return;   /* Jellyfin annonce encore l'ancienne position */
    saut=null;
  }
  tl=t?{...t,t:Date.now()}:null;dessinerTemps();
}
function finVise(){vise=false;tps.classList.remove('vise');}
bar.addEventListener('input',()=>{vise=true;tps.classList.add('vise');dessinerTemps();});
bar.addEventListener('change',()=>{
  finVise();if(!tl)return;
  vib();const v=+bar.value,a=saut={v:v,t:Infinity};
  tl={...tl,position:v,t:Date.now()};dessinerTemps();
  const lent=setTimeout(()=>msg(tl&&tl.source==='jellyfin'?'Reconnexion de Jellyfin, le film reprend dans 20 à 40 s…':'Saut en cours…'),2500);
  post('/position/'+tl.source,String(v)).then(ok=>{clearTimeout(lent);a.t=Date.now();if(!ok&&saut===a){saut=null;chargerPistes();}});
});
bar.addEventListener('pointercancel',()=>{finVise();dessinerTemps();});
setInterval(()=>{if(!document.hidden&&tl&&!vise)dessinerTemps();},1000);
function chargerPistes(){
  fetch('/pistes',{method:'POST',headers:{'X-Jeton':j||''}}).then(r=>r.json()).then(d=>{
    if((d.erreur||'')!==pistesErr){pistesErr=d.erreur||'';msg(pistesErr);}
    majTemps(d.temps);
    remplir(PISTES.audio,d.audio||[],d.audio_actuel);
    remplir(PISTES.soustitres,d.soustitres||[],d.soustitres_actuel);
  }).catch(()=>{});
}
Object.entries(PISTES).forEach(([type,m])=>m.el.addEventListener('change',()=>{
  vib();const a=m.attente={v:m.el.value,t:Infinity};
  /* réponse lente = l'appli Jellyfin avait perdu la liaison, le serveur la relance */
  const lent=setTimeout(()=>msg('Reconnexion de Jellyfin, le film reprend dans 20 à 40 s…'),2500);
  post('/piste/'+type,a.v).then(ok=>{clearTimeout(lent);a.t=Date.now();if(!ok&&m.attente===a){m.attente=null;chargerPistes();}});
}));
chargerPistes();setInterval(()=>{if(!document.hidden)chargerPistes();},4000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)chargerPistes();});

/* Pastille d'état */
const dot=document.getElementById('dot'),lbl=document.getElementById('lbl');
const NOMS={allume:'Allumé',veille:'En veille',injoignable:'Injoignable'};
function maj(){
  fetch('/etat',{method:'POST',headers:{'X-Jeton':j||''}}).then(r=>r.json()).then(s=>{
    dot.className='dot '+s.tv;lbl.textContent=NOMS[s.tv]||s.tv;
  }).catch(()=>{dot.className='dot injoignable';lbl.textContent='NAS injoignable';});
}
maj();setInterval(()=>{if(!document.hidden)maj();},6000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)maj();});
</script></body></html>"""

for _nom in IC:
    PAGE = PAGE.replace(f"@{_nom}@", ic(_nom))


def reveil_bluetooth():
    """Veille profonde : Wi-Fi coupé. On réveille par le clavier Bluetooth du NAS,
    puis on attend que le Fire Stick revienne sur le réseau."""
    try:
        req = urllib.request.Request(BT_CLAVIER + "/reveil", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status != 200:
                return False, "Réveil Bluetooth refusé"
    except Exception as e:
        return False, f"Réveil Bluetooth impossible ({e})"
    for _ in range(12):
        time.sleep(2)
        oublier_etat()
        if etat()["tv"] != "injoignable":
            # au cas où l'écran serait resté éteint, puis Projectivy plutôt que l'accueil Amazon
            shell("input", "keyevent", "224")
            time.sleep(2)
            shell("am", "start", "-n", LANCEUR)
            oublier_etat()
            return True, ""
    return False, "Réveillé en Bluetooth mais pas revenu sur le Wi-Fi"


ASSISTANT = os.environ.get("ASSISTANT", "fr.nomacast.veilleur/.Enceinte")


def assistant(action, mac=None):
    """Appelle l'appli « Assistant Fire Stick » (broadcast) et renvoie son JSON."""
    cmd = ["am", "broadcast", "-f", "32", "-n", ASSISTANT, "-a", action]
    if mac:
        cmd += ["--es", "mac", mac]
    with verrou:
        try:
            r = adb("shell", *cmd, timeout=15)
        except Exception as e:
            return {"erreur": f"Fire Stick injoignable ({e})"}
    out = r.stdout
    if 'data="' not in out:
        if "Broadcast completed" in out:
            return {"erreur": "Assistant Fire Stick absent ou trop ancien"}
        return {"erreur": "Fire Stick injoignable"}
    try:
        return json.loads(out.split('data="', 1)[1].rsplit('"', 1)[0])
    except ValueError:
        return {"erreur": "Réponse illisible de l'assistant"}


# ---------- Jellyfin : pistes du média en cours ----------

LANGUES = {
    "fre": "Français", "fra": "Français", "fr": "Français", "eng": "Anglais", "en": "Anglais",
    "spa": "Espagnol", "es": "Espagnol", "ger": "Allemand", "deu": "Allemand", "de": "Allemand",
    "ita": "Italien", "it": "Italien", "por": "Portugais", "pt": "Portugais", "jpn": "Japonais", "ja": "Japonais",
    "kor": "Coréen", "ko": "Coréen", "chi": "Chinois", "zho": "Chinois", "zh": "Chinois", "rus": "Russe", "ru": "Russe",
    "ara": "Arabe", "ar": "Arabe", "dut": "Néerlandais", "nld": "Néerlandais", "nl": "Néerlandais",
    "swe": "Suédois", "sv": "Suédois", "dan": "Danois", "da": "Danois", "nor": "Norvégien", "nob": "Norvégien",
    "no": "Norvégien", "fin": "Finnois", "fi": "Finnois", "pol": "Polonais", "pl": "Polonais",
    "tur": "Turc", "tr": "Turc", "hin": "Hindi", "hi": "Hindi",
}
COMMANDES_PISTE = {"audio": "SetAudioStreamIndex", "soustitres": "SetSubtitleStreamIndex"}


def jellyfin(methode, chemin, corps=None):
    req = urllib.request.Request(
        JELLYFIN_URL + chemin, method=methode,
        data=None if corps is None else json.dumps(corps).encode(),
        headers={"Authorization": f'MediaBrowser Token="{JELLYFIN_CLE}"', "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        t = r.read()
    return json.loads(t) if t else None


def erreur_jellyfin(e):
    if getattr(e, "code", None) in (401, 403):
        return "Jellyfin refuse la clé API"
    return f"Jellyfin injoignable ({e})"


def session_jellyfin():
    """Session de l'appli Jellyfin du Fire Stick si une vidéo est en cours, sinon None."""
    ip = FIRESTICK.split(":")[0]
    tv = [s for s in jellyfin("GET", "/Sessions")
          if s.get("NowPlayingItem") and "android tv" in (s.get("Client") or "").lower()]
    # Une autre box Android TV peut lire aussi : celle du Fire Stick d'abord
    tv.sort(key=lambda s: ip not in (s.get("RemoteEndPoint") or ""))
    return tv[0] if tv else None


def nom_piste(m):
    code = (m.get("Language") or "").lower()
    langue = LANGUES.get(code.split("-")[0]) or (code if code not in ("", "und", "mis", "mul", "zxx") else "")
    titre = (m.get("Title") or "").strip()
    bouts = [langue] if langue else []
    if titre and titre.lower() != langue.lower():
        bouts.append(titre)
    if m.get("Type") == "Audio":
        bouts.append(" ".join(x for x in ((m.get("Codec") or "").upper(), m.get("ChannelLayout") or "") if x))
    else:
        if m.get("IsForced") and "forc" not in titre.lower():
            bouts.append("forcés")
        if m.get("IsHearingImpaired") and "sdh" not in titre.lower():
            bouts.append("SDH")
        bouts.append((m.get("Codec") or "").upper().replace("SUBRIP", "SRT").replace("PGSSUB", "PGS"))
    return " · ".join(b for b in bouts if b) or f"Piste {m['Index']}"


def pistes():
    vide = {"audio": [], "soustitres": []}
    if not JELLYFIN_CLE:
        return {**vide, "erreur": "Clé Jellyfin absente du service telecommande-tv"}
    try:
        s = session_jellyfin()
    except Exception as e:
        return {**vide, "erreur": erreur_jellyfin(e)}
    if not s:
        return vide
    flux = s["NowPlayingItem"].get("MediaStreams") or []
    etat_lecture = s.get("PlayState") or {}

    def liste(genre):
        return [{"index": m["Index"], "nom": nom_piste(m)} for m in flux if m.get("Type") == genre]

    audio, st = liste("Audio"), liste("Subtitle")
    a, t = etat_lecture.get("AudioStreamIndex"), etat_lecture.get("SubtitleStreamIndex")
    if audio and a not in [p["index"] for p in audio]:
        a = audio[0]["index"]
    if t not in [p["index"] for p in st]:
        t = -1
    return {"temps": temps_lecture(s), "audio": audio, "audio_actuel": a,
            "soustitres": ([{"index": -1, "nom": "Sans sous-titres"}] + st) if st else [], "soustitres_actuel": t}


CMD_APPLI = ("c=$(cmd package resolve-activity --brief -c android.intent.category.LEANBACK_LAUNCHER {0} | tail -n1); "
             'am force-stop {0}; sleep 1; am start -n "$c"')
_reprise = threading.Lock()


def envoyer_piste(s, genre, index):
    jellyfin("POST", f"/Sessions/{s['Id']}/Command",
             {"Name": COMMANDES_PISTE[genre], "Arguments": {"Index": str(index)}})


def attendre(test, duree, pas=1):
    fin = time.time() + duree
    while time.time() < fin:
        time.sleep(pas)
        try:
            v = test()
        except Exception:
            v = None
        if v:
            return v
    return None


def reprendre_lecture(s, genre=None, index=None, position=None):
    """L'appli Jellyfin a perdu sa liaison avec le serveur (elle lit la vidéo mais ne reçoit plus les commandes).
    On la relance, on reprend le film (au même endroit, ou à `position` en ticks), puis on remet les pistes."""
    etat_lecture, ident = s.get("PlayState") or {}, s["Id"]
    film = etat_lecture.get("MediaSourceId") or s["NowPlayingItem"]["Id"]
    if position is None:
        position = max(0, (etat_lecture.get("PositionTicks") or 0) - 50_000_000)   # 5 s avant
    voulu = {"audio": etat_lecture.get("AudioStreamIndex"), "soustitres": etat_lecture.get("SubtitleStreamIndex")}
    if genre:
        voulu[genre] = index
    vu_a = s.get("LastPlaybackCheckIn")

    def lire():
        return next((x for x in jellyfin("GET", "/Sessions") if x["Id"] == ident), None)

    ok, sortie = shell(CMD_APPLI.format(APPLIS["jellyfin"][0]))
    if not ok:
        return False, sortie
    if not attendre(lambda: (lire() or {}).get("SupportsRemoteControl"), 40):
        return False, "Jellyfin relancé, mais toujours injoignable : relance le film à la main"
    time.sleep(2)   # le temps que l'accueil s'affiche
    jellyfin("POST", f"/Sessions/{ident}/Playing?playCommand=PlayNow&itemIds={film}&startPositionTicks={position}")

    def en_lecture():
        x = lire() or {}
        return x if x.get("NowPlayingItem") and x.get("LastPlaybackCheckIn") != vu_a else None

    if not attendre(en_lecture, 40):
        return False, "Jellyfin relancé, mais le film n'a pas repris : relance-le à la main"

    def pistes_en_place():
        x = en_lecture()
        if not x:
            return False
        etat_x = x.get("PlayState") or {}
        for g, cle in (("audio", "AudioStreamIndex"), ("soustitres", "SubtitleStreamIndex")):
            v = -1 if voulu[g] is None and g == "soustitres" else voulu[g]
            a = etat_x.get(cle)
            if v is not None and v != (-1 if a is None and g == "soustitres" else a):
                envoyer_piste(x, g, v)
                return False      # une piste à la fois : l'appli relance parfois la vidéo
        return True

    if not attendre(pistes_en_place, 45, 5):
        return False, "Film repris, mais la piste n'a pas changé"
    return True, ""


def commander_lecture(envoyer, **reprise):
    """Envoie une commande à la vidéo en cours ; si l'appli a perdu la liaison, relance le film."""
    try:
        s = session_jellyfin()
        if not s:
            return False, "Aucune lecture Jellyfin en cours"
        if s.get("SupportsRemoteControl") is not False:
            envoyer(s)
            return True, ""
        if not _reprise.acquire(blocking=False):
            return False, "Reconnexion de Jellyfin déjà en cours"
        try:
            return reprendre_lecture(s, **reprise)
        finally:
            _reprise.release()
    except Exception as e:
        return False, erreur_jellyfin(e)


def changer_piste(genre, index):
    return commander_lecture(lambda s: envoyer_piste(s, genre, index), genre=genre, index=index)


def aller_a(secondes):
    ticks = secondes * 10_000_000
    return commander_lecture(
        lambda s: jellyfin("POST", f"/Sessions/{s['Id']}/Playing/Seek?seekPositionTicks={ticks}"), position=ticks)


def age(date):
    """Secondes écoulées depuis une date Jellyfin (UTC, 7 décimales)."""
    try:
        d = datetime.datetime.strptime(date[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
        return min(20, max(0, time.time() - d.timestamp()))
    except (TypeError, ValueError):
        return 0


def temps_lecture(s):
    """Position et durée en secondes, position avancée depuis le dernier rapport de l'appli."""
    e = s.get("PlayState") or {}
    duree = (s["NowPlayingItem"].get("RunTimeTicks") or 0) / 1e7
    pause = bool(e.get("IsPaused"))
    pos = (e.get("PositionTicks") or 0) / 1e7 + (0 if pause else age(s.get("LastPlaybackCheckIn")))
    return {"position": round(min(pos, duree)), "duree": round(duree), "pause": pause, "media": s["NowPlayingItem"]["Id"],
            "source": "jellyfin", "frais": age(s.get("LastPlaybackCheckIn")) < 20}


# ---------- SmartTube : position et saut par la session multimédia d'Android ----------

# server/lecture/Lecture.java compilé (construire.sh), copié sur le Fire Stick au premier usage
LECTURE_DEX = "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RVVSPQAVRVJSRVVSPWF1Y3VuZSBsZWN0dXJlAAFJAAFKAAJKTAABTAACTEoAAkxMAAtMTGVjdHVyZSQxOwAJTExlY3R1cmU7ABxMYW5kcm9pZC9hcHAvQWN0aXZpdHlUaHJlYWQ7ABlMYW5kcm9pZC9hcHAvQ29udGV4dEltcGw7AB9MYW5kcm9pZC9jb250ZW50L0NvbXBvbmVudE5hbWU7ABlMYW5kcm9pZC9jb250ZW50L0NvbnRleHQ7ACBMYW5kcm9pZC9jb250ZW50L0NvbnRleHRXcmFwcGVyOwAdTGFuZHJvaWQvbWVkaWEvTWVkaWFNZXRhZGF0YTsAOUxhbmRyb2lkL21lZGlhL3Nlc3Npb24vTWVkaWFDb250cm9sbGVyJFRyYW5zcG9ydENvbnRyb2xzOwAnTGFuZHJvaWQvbWVkaWEvc2Vzc2lvbi9NZWRpYUNvbnRyb2xsZXI7ACpMYW5kcm9pZC9tZWRpYS9zZXNzaW9uL01lZGlhU2Vzc2lvbiRUb2tlbjsAK0xhbmRyb2lkL21lZGlhL3Nlc3Npb24vTWVkaWFTZXNzaW9uTWFuYWdlcjsAJUxhbmRyb2lkL21lZGlhL3Nlc3Npb24vUGxheWJhY2tTdGF0ZTsAE0xhbmRyb2lkL29zL0xvb3BlcjsAI0xkYWx2aWsvYW5ub3RhdGlvbi9FbmNsb3NpbmdNZXRob2Q7AB5MZGFsdmlrL2Fubm90YXRpb24vSW5uZXJDbGFzczsADExlY3R1cmUuamF2YQAVTGphdmEvaW8vUHJpbnRTdHJlYW07ABBMamF2YS9sYW5nL0xvbmc7ABJMamF2YS9sYW5nL09iamVjdDsAEkxqYXZhL2xhbmcvU3RyaW5nOwAZTGphdmEvbGFuZy9TdHJpbmdCdWlsZGVyOwASTGphdmEvbGFuZy9TeXN0ZW07ABRMamF2YS91dGlsL0l0ZXJhdG9yOwAQTGphdmEvdXRpbC9MaXN0OwABVgACVkkAAlZKAAJWTAADVkxMAAFaAAJaTAATW0xqYXZhL2xhbmcvU3RyaW5nOwALYWNjZXNzRmxhZ3MAH2FuZHJvaWQubWVkaWEubWV0YWRhdGEuRFVSQVRJT04ABmFwcGVuZAARY29tLmFuZHJvaWQuc2hlbGwABmVxdWFscwAEZXhpdAAFZmFpcmUABWZsdXNoABFnZXRBY3RpdmVTZXNzaW9ucwAHZ2V0TG9uZwALZ2V0TWV0YWRhdGEAEGdldE9wUGFja2FnZU5hbWUADmdldFBhY2thZ2VOYW1lABBnZXRQbGF5YmFja1N0YXRlAA9nZXRTZXNzaW9uVG9rZW4ACGdldFN0YXRlABBnZXRTeXN0ZW1Db250ZXh0ABBnZXRTeXN0ZW1TZXJ2aWNlABRnZXRUcmFuc3BvcnRDb250cm9scwAHaGFzTmV4dAAIaXRlcmF0b3IABG1haW4ADW1lZGlhX3Nlc3Npb24ABG5hbWUABG5leHQAA291dAAJcGFyc2VMb25nABFwcmVwYXJlTWFpbkxvb3BlcgAHcHJpbnRsbgAGc2Vla1RvAApzeXN0ZW1NYWluAAh0b1N0cmluZwAFdmFsdWUAaH5+RDh7ImJhY2tlbmQiOiJkZXgiLCJjb21waWxhdGlvbi1tb2RlIjoicmVsZWFzZSIsImhhcy1jaGVja3N1bXMiOmZhbHNlLCJtaW4tYXBpIjoyOCwidmVyc2lvbiI6IjguNS4zNSJ9AAIQAUsaBAIRAisEAEIeAAABAgCAgATMCQEBnAkBAbQJAAADAAOBgASIDAEK5AkBCaAMAAIAAAAxDAAANwwAAGQMAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAEAAAAAAAAAAQAAAE0AAABwAAAAAgAAAB0AAACkAQAAAwAAABkAAAAYAgAABAAAAAEAAABEAwAABQAAACIAAABMAwAABgAAAAIAAABcBAAAASAAAAYAAACcBAAAAyAAAAYAAACDBgAAARAAAAgAAAC0BgAAAiAAAE0AAAD0BgAABCAAAAIAAAAxDAAAACAAAAIAAAA/DAAAAxAAAAEAAABkDAAABiAAAAEAAABwDAAAABAAAAEAAACADAAA"
_duree = {"cle": None, "ms": 0, "t": 0}


def lecture_android(paquet, ms=None):
    """Durée de la vidéo en cours dans l'appli (ms), après un saut à la position `ms` si elle est donnée."""
    f = f"/data/local/tmp/lecture-{hashlib.md5(LECTURE_DEX.encode()).hexdigest()[:8]}.dex"
    r = adb("shell", f"[ -s {f} ] || {{ echo {LECTURE_DEX} | base64 -d > {f}.tmp && mv {f}.tmp {f}; }}; "
                     f"CLASSPATH={f} app_process / Lecture {paquet}" + ("" if ms is None else f" {ms}"), timeout=12)
    m = re.search(r"DUREE=(-?\d+)", r.stdout)
    if not m:
        e = re.search(r"ERREUR=(.*)", r.stdout)
        raise RuntimeError(e[1] if e else (r.stdout + r.stderr).strip()[-200:] or "pas de réponse")
    return int(m[1])


def session_smarttube():
    """(paquet, titre, position s, en pause) de la vidéo ouverte dans SmartTube, sinon None."""
    if etat()["tv"] != "allume":
        return None
    sortie = adb("shell", "dumpsys media_session; echo UPTIME=$(cut -d' ' -f1 /proc/uptime)", timeout=4).stdout
    up = re.search(r"UPTIME=([\d.]+)", sortie)
    for bloc in re.split(r"\n(?=\s+package=)", sortie)[1:]:
        paquet = re.match(r"\s*package=(\S+)", bloc)[1]
        e = re.search(r"state=PlaybackState \{state=(?:\w+\()?(\d+)\)?, position=(-?\d+).*?speed=([\d.]+), updated=(\d+)", bloc)
        if paquet not in APPLIS["smarttube"] or "active=true" not in bloc or not e or int(e[1]) not in (2, 3, 6):
            continue
        pos = int(e[2])
        if e[1] == "3" and up:
            pos += max(0, float(up[1]) * 1000 - int(e[4])) * float(e[3])
        titre = re.search(r"metadata: ?(.*)", bloc)
        return paquet, titre[1] if titre else "", max(0, pos) / 1000, e[1] == "2"
    return None


def temps_smarttube():
    try:
        s = session_smarttube()
        if not s:
            return None
        paquet, titre, pos, pause = s
        # Durée demandée une fois par vidéo (puis toutes les 10 s tant qu'elle est inconnue)
        if _duree["cle"] != titre or (_duree["ms"] <= 0 and time.time() - _duree["t"] > 10):
            _duree.update(cle=titre, ms=0, t=time.time())
            _duree["ms"] = lecture_android(paquet)
    except subprocess.TimeoutExpired:
        return None
    except Exception as e:
        return {"erreur": f"SmartTube : {e}"}
    if _duree["ms"] <= 0:
        return None      # direct, ou vidéo pas encore chargée
    duree = _duree["ms"] / 1000
    return {"position": round(min(pos, duree)), "duree": round(duree), "pause": pause, "media": titre, "source": "smarttube"}


def aller_a_smarttube(secondes):
    try:
        s = session_smarttube()
        if not s:
            return False, "Aucune lecture SmartTube en cours"
        lecture_android(s[0], secondes * 1000)
        return True, ""
    except Exception as e:
        return False, f"SmartTube : {e}"


def en_cours():
    """Pistes et temps de la vidéo en cours : Jellyfin, sinon SmartTube."""
    d = pistes()
    t = d.get("temps")
    if t and not t["pause"] and t.pop("frais"):
        return d
    st = temps_smarttube()
    if not st or (t and st.get("pause", True)):
        return d
    if "erreur" in st:
        return {**d, "erreur": d.get("erreur") or st["erreur"]}
    return {"audio": [], "soustitres": [], "temps": st, **({"erreur": d["erreur"]} if "erreur" in d else {})}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _rep(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, ok, sortie=""):
        return self._rep(200 if ok else 502, (sortie if not ok else "").encode())

    def do_GET(self):
        if self.path.split("?")[0] == "/":
            self._rep(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self._rep(404)

    def do_POST(self):
        if not JETON or self.headers.get("X-Jeton") != JETON:
            return self._rep(403)
        n = int(self.headers.get("Content-Length") or 0)
        corps = self.rfile.read(n).decode("utf-8", "ignore") if n else ""
        p = self.path

        if p == "/etat":
            return self._rep(200, json.dumps(etat()).encode(), "application/json")

        if p.startswith("/touche/"):
            code = TOUCHES.get(p[len("/touche/"):])
            if code is None:
                return self._rep(404)
            if code == 3 and LANCEUR:
                # Accueil → Projectivy (la touche Home injectée ouvre l'accueil Amazon)
                return self._ok(*shell("am", "start", "-n", LANCEUR))
            return self._ok(*shell("input", "keyevent", str(code)))

        if p.startswith("/appli/"):
            paquets = APPLIS.get(p[len("/appli/"):])
            if not paquets:
                return self._rep(404)
            cmd = ("for p in " + " ".join(paquets) + "; do "
                   "c=$(cmd package resolve-activity --brief -c android.intent.category.LEANBACK_LAUNCHER $p | tail -n1); "
                   'case "$c" in */*) am start -n "$c"; exit 0;; esac; done; '
                   "echo Error: appli non installee; exit 1")
            return self._ok(*shell(cmd))

        if p == "/texte":
            t = "".join(c for c in corps if c not in "'\"\\`$;&|<>()").replace(" ", "%s")
            return self._ok(*(shell("input", "text", f"'{t}'") if t else (True, "")))

        if p == "/power":
            oublier_etat()
            if etat()["tv"] == "injoignable":
                return self._ok(*reveil_bluetooth())
            # Veille (223) si allumé, réveil (224) sinon — 26 est ignoré par Fire OS
            oublier_etat()
            # Au réveil, on ouvre Projectivy (sinon Fire OS ramène sur l'accueil Amazon)
            return self._ok(*shell("if dumpsys power | grep -q 'mWakefulness=Awake'; "
                                   "then input keyevent 223; "
                                   f"else input keyevent 224; sleep 2; am start -n {LANCEUR}; fi"))

        if p == "/reboot":
            oublier_etat()
            try:
                with verrou:
                    r = adb("reboot", timeout=10)
                return self._ok(r.returncode == 0, (r.stdout + r.stderr).strip())
            except Exception as e:
                return self._ok(False, str(e))

        if p == "/enceintes":
            return self._rep(200, json.dumps(assistant("fr.nomacast.LISTE")).encode(), "application/json")

        if p == "/enceinte/ajouter":
            return self._ok(*ouvrir_page(PAGE_BLUETOOTH))

        if p == "/enceinte":
            mac = corps.strip()
            if mac != "aucune" and not re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", mac):
                return self._rep(400, b'{"erreur":"adresse invalide"}', "application/json")
            return self._rep(200, json.dumps(assistant("fr.nomacast.CONNECTER", mac)).encode(), "application/json")

        if p == "/pistes":
            return self._rep(200, json.dumps(en_cours()).encode(), "application/json")

        if p.startswith("/piste/"):
            genre = p[len("/piste/"):]
            if genre not in COMMANDES_PISTE:
                return self._rep(404)
            if not re.fullmatch(r"-1|[0-9]{1,3}", corps.strip()):
                return self._rep(400, "piste invalide".encode())
            return self._ok(*changer_piste(genre, int(corps)))

        if p in ("/position/jellyfin", "/position/smarttube"):
            if not re.fullmatch(r"[0-9]{1,6}", corps.strip()):
                return self._rep(400, "position invalide".encode())
            return self._ok(*(aller_a if p.endswith("jellyfin") else aller_a_smarttube)(int(corps)))

        if p == "/parametres":
            # Direct (sans nas-bouton) : suit l'adresse FIRESTICK quand le Fire Stick change de réseau
            return self._ok(*ouvrir_page(PAGE_PARAMETRES))

        self._rep(404)


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
