#!/usr/bin/env python3
"""Télécommande web du Fire Stick, servie par le NAS (ADB). Python stdlib uniquement.

Installation / mise à jour sur le NAS :
  sudo curl -fsSL -o /usr/local/bin/telecommande-tv.py \
    https://raw.githubusercontent.com/Nomacast/FireStick/main/server/telecommande-tv.py
  sudo systemctl restart telecommande-tv
"""
import http.server, json, os, re, subprocess, threading, time, urllib.request

FIRESTICK = os.environ.get("FIRESTICK", "192.168.1.127:5555")
PORT = int(os.environ.get("PORT", "8110"))
JETON = os.environ.get("JETON", "")
NAS_BOUTON = os.environ.get("NAS_BOUTON", "http://100.67.8.41:8095")
BT_CLAVIER = os.environ.get("BT_CLAVIER", "http://127.0.0.1:8111")  # réveil Bluetooth (bt-clavier.py)
LANCEUR = os.environ.get("LANCEUR", "com.spocky.projengmenu/.ui.home.MainActivity")  # Projectivy

# Applis lancées directement (premier paquet installé trouvé)
APPLIS = {
    "jellyfin": ["org.jellyfin.androidtv"],
    "smarttube": ["com.teamsmart.videomanager.tv", "com.liskovsoft.smarttubetv.beta", "com.liskovsoft.smarttubetv"],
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
            reconnecter()
        return False, sortie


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
    "volmoins": '<path d="M3 10v4h4l5 4V6L7 10z"/><path d="M16 12h5"/>',
    "muet": '<path d="M3 10v4h4l5 4V6L7 10z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>',
    "volplus": '<path d="M3 10v4h4l5 4V6L7 10z"/><path d="M16 12h5M18.5 9.5v5"/>',
    "power": '<path d="M12 3v9"/><path d="M6.4 6.6a8 8 0 1011.2 0"/>',
    "envoyer": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "reglages": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 014 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 010 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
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
.wrap{margin:auto;display:flex;flex-direction:column;align-items:center;gap:20px;width:100%;max-width:340px;padding:16px 20px 24px}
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
.astuce{font-size:12px;color:#5d5e68;margin-top:-12px}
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
.sel select option{background:#1b1c22;color:var(--txt)}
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
<div class="astuce">Glisse sur le cercle pour naviguer</div>
<div class="row">
 <button class="r" data-k="retour">@retour@</button>
 <button class="r" data-k="accueil">@accueil@</button>
 <button class="r" data-k="menu">@menu@</button>
</div>
<div class="pill">
 <button data-app="jellyfin">Jellyfin</button><button data-app="smarttube">SmartTube</button><button data-app="moonlight">Moonlight</button>
</div>
<div class="pill"><button data-k="recul">@recul@</button><button data-k="lecture">@lecture@</button><button data-k="avance">@avance@</button></div>
<div class="pill"><button data-k="volmoins" data-r>@volmoins@</button><button data-k="muet">@muet@</button><button data-k="volplus" data-r>@volplus@</button></div>
<div class="txt"><input id="t" placeholder="Texte à envoyer" enterkeyhint="send"><button id="env">@envoyer@</button></div>
<div class="bas">
 <button class="c" id="reg">@reglages@<span>Paramètres</span></button>
 <label class="c sel">@enceinte@<select id="enc"><option value="aucune">Aucune enceinte</option></select></label>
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
let encOcc=false;
function chargerEnceintes(){
  if(encOcc)return;
  fetch('/enceintes',{method:'POST',headers:{'X-Jeton':j||''}}).then(r=>r.json()).then(d=>{
    if(d.erreur){return;}
    const choix=(d.enceintes||[]).find(e=>e.connectee||e.connexion);
    enc.innerHTML='<option value="aucune">Aucune enceinte</option>'+
      (d.enceintes||[]).map(e=>'<option value="'+e.mac+'">'+e.nom.replace(/</g,'&lt;')+'</option>').join('');
    enc.value=choix?choix.mac:'aucune';
    enc.closest('.c').classList.toggle('actif',!!choix);
  }).catch(()=>{});
}
enc.addEventListener('change',()=>{
  vib();encOcc=true;msg(enc.value==='aucune'?'Déconnexion de l’enceinte…':'Connexion à '+enc.options[enc.selectedIndex].text+'…');
  fetch('/enceinte',{method:'POST',headers:{'X-Jeton':j||''},body:enc.value}).then(r=>r.json()).then(d=>{
    encOcc=false;
    if(d.erreur){msg('Enceinte : '+d.erreur);}else if(d.verrou===false){msg('Connecté, mais Fire OS refuse de bloquer la reconnexion automatique');}else{msg('');}
    chargerEnceintes();
  }).catch(()=>{encOcc=false;msg('NAS injoignable');});
});
chargerEnceintes();setInterval(()=>{if(!document.hidden)chargerEnceintes();},20000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)chargerEnceintes();});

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


def nas_bouton(route):
    """Appelle une route du service nas-bouton (même jeton)."""
    req = urllib.request.Request(NAS_BOUTON + route, data=b"", method="POST", headers={"X-Jeton": JETON})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status == 200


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

        if p == "/enceinte":
            mac = corps.strip()
            if mac != "aucune" and not re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", mac):
                return self._rep(400, b'{"erreur":"adresse invalide"}', "application/json")
            return self._rep(200, json.dumps(assistant("fr.nomacast.CONNECTER", mac)).encode(), "application/json")

        if p == "/parametres":
            try:
                return self._ok(nas_bouton("/firestick-reglages"))
            except Exception as e:
                return self._ok(False, str(e))

        self._rep(404)


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
