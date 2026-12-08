#!/usr/bin/env python3
"""Télécommande web du Fire Stick, servie par le NAS (ADB). Python stdlib uniquement.

Installation / mise à jour sur le NAS :
  sudo curl -fsSL -o /usr/local/bin/telecommande-tv.py \
    https://raw.githubusercontent.com/Nomacast/FireStick/main/server/telecommande-tv.py
  sudo systemctl restart telecommande-tv
"""
import http.server, os, re, subprocess, threading, urllib.request

FIRESTICK = os.environ.get("FIRESTICK", "192.168.1.127:5555")
PORT = int(os.environ.get("PORT", "8110"))
JETON = os.environ.get("JETON", "")
NAS_BOUTON = os.environ.get("NAS_BOUTON", "http://100.67.8.41:8095")
LANCEUR = os.environ.get("LANCEUR", "com.spocky.projengmenu/.ui.home.MainActivity")  # Projectivy
VLC = os.environ.get("VLC_PAQUET", "org.videolan.vlc")
MIROIR = os.environ.get("MIROIR_ACTIVITE", "com.amazon.cast.sink/.DisplayMirroringSinkActivity")

TOUCHES = {
    "haut": 19, "bas": 20, "gauche": 21, "droite": 22, "ok": 23,
    "retour": 4, "accueil": 3, "menu": 82,
    "lecture": 85, "recul": 89, "avance": 90,
    "volplus": 24, "volmoins": 25, "muet": 164,
    "power": 223,  # KEYCODE_SLEEP (26 ignoré par Fire OS)
}

verrou = threading.Lock()


def adb(*args, timeout=8):
    return subprocess.run(["adb", "-s", FIRESTICK, *args],
                          capture_output=True, text=True, timeout=timeout)


def reconnecter():
    subprocess.run(["adb", "disconnect", FIRESTICK], capture_output=True)
    subprocess.run(["adb", "connect", FIRESTICK], capture_output=True, timeout=10)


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
    "cast": '<path d="M3 17a4 4 0 014 4M3 13a8 8 0 018 8"/><path d="M3 9V6a2 2 0 012-2h14a2 2 0 012 2v12a2 2 0 01-2 2h-4"/>',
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
body{background:radial-gradient(130% 90% at 50% 0%,#1f2029 0%,var(--bg) 62%);color:var(--txt);
 font:15px system-ui,-apple-system,sans-serif;display:flex;align-items:center;justify-content:center;
 user-select:none;-webkit-user-select:none;overflow:hidden}
.wrap{display:flex;flex-direction:column;align-items:center;gap:26px;width:100%;max-width:340px;padding:20px}
svg{width:26px;height:26px;fill:none;stroke:currentColor;stroke-width:2.1;stroke-linecap:round;stroke-linejoin:round;transition:transform .08s}
.pad{position:relative;width:264px;height:264px;border-radius:50%;
 background:radial-gradient(circle at 50% 30%,#2b2c36,#15161b 72%);
 box-shadow:0 22px 48px rgba(0,0,0,.65),inset 0 1px 0 rgba(255,255,255,.07),inset 0 -2px 6px rgba(0,0,0,.4)}
.pad>button.f{position:absolute;background:none;border:0;color:var(--mut);display:flex;align-items:center;justify-content:center;padding:0}
.pad>button.f svg{width:30px;height:30px}
.f.h{top:0;left:82px;width:100px;height:82px}.f.b{bottom:0;left:82px;width:100px;height:82px}
.f.g{left:0;top:82px;width:82px;height:100px}.f.d{right:0;top:82px;width:82px;height:100px}
.f:active{color:var(--acc)}.f:active svg{transform:scale(.85)}
.ok{position:absolute;left:82px;top:82px;width:100px;height:100px;border-radius:50%;border:0;
 background:radial-gradient(circle at 50% 28%,#383944,#1d1e25);color:var(--txt);font-weight:700;font-size:17px;letter-spacing:.1em;
 box-shadow:0 8px 18px rgba(0,0,0,.55),inset 0 1px 0 rgba(255,255,255,.09);transition:transform .08s}
.ok:active{background:var(--acc);color:#141414;transform:scale(.95)}
.row{display:flex;gap:22px;justify-content:center}
.r{width:62px;height:62px;border-radius:50%;border:0;background:var(--btn);color:var(--txt);display:flex;align-items:center;justify-content:center;
 box-shadow:0 8px 16px rgba(0,0,0,.45),inset 0 1px 0 rgba(255,255,255,.06);transition:transform .08s}
.r:active{transform:scale(.9);background:var(--btn2);color:var(--acc)}
.pills{display:flex;gap:14px;width:100%}
.pill{flex:1;display:flex;background:var(--btn);border-radius:30px;overflow:hidden;box-shadow:0 8px 16px rgba(0,0,0,.4),inset 0 1px 0 rgba(255,255,255,.05)}
.pill button{flex:1;height:54px;border:0;background:none;color:var(--txt);display:flex;align-items:center;justify-content:center;padding:0}
.pill button svg{width:22px;height:22px}
.pill button+button{border-left:1px solid var(--ligne)}
.pill button:active{background:var(--btn2);color:var(--acc)}
.txt{display:flex;align-items:center;width:100%;gap:8px;background:var(--btn);border-radius:30px;padding:6px 6px 6px 20px;box-shadow:inset 0 1px 0 rgba(255,255,255,.05)}
.txt input{flex:1;min-width:0;border:0;background:none;color:var(--txt);font-size:15px;outline:none}
.txt input::placeholder{color:#6d6e78}
.txt button{width:44px;height:44px;flex:none;border-radius:50%;border:0;background:var(--acc);color:#141414;display:flex;align-items:center;justify-content:center}
.txt button svg{width:22px;height:22px}
.txt button:active{transform:scale(.92)}
.bas{display:flex;gap:12px;width:100%}
.miroir{flex:1;height:52px;border-radius:30px;border:1px solid var(--ligne);background:none;color:var(--txt);font-size:15px;
 display:flex;gap:10px;align-items:center;justify-content:center}
.miroir svg{width:22px;height:22px}
.miroir:active{border-color:var(--acc);color:var(--acc)}
.top{position:fixed;top:calc(14px + env(safe-area-inset-top));right:16px}
.pw{width:46px;height:46px;border-radius:50%;border:1px solid #4a2a2a;background:#1d1416;color:#ff6b5e;display:flex;align-items:center;justify-content:center}
.pw svg{width:22px;height:22px}
.pw:active{background:#ff453a;color:#141414;transform:scale(.92)}
#etat{min-height:18px;font-size:13px;color:#ff6b5e;text-align:center;margin-top:-12px}
</style></head><body><div class="top"><button class="pw" data-k="power" title="Veille">@power@</button></div><div class="wrap">
<div class="pad">
 <button class="f h" data-k="haut" data-r>@haut@</button>
 <button class="f g" data-k="gauche" data-r>@gauche@</button>
 <button class="ok" data-k="ok">OK</button>
 <button class="f d" data-k="droite" data-r>@droite@</button>
 <button class="f b" data-k="bas" data-r>@bas@</button>
</div>
<div class="row">
 <button class="r" data-k="retour">@retour@</button>
 <button class="r" data-k="accueil">@accueil@</button>
 <button class="r" data-k="menu">@menu@</button>
</div>
<div class="pills">
 <div class="pill"><button data-k="recul">@recul@</button><button data-k="lecture">@lecture@</button><button data-k="avance">@avance@</button></div>
</div>
<div class="pills">
 <div class="pill"><button data-k="volmoins" data-r>@volmoins@</button><button data-k="muet">@muet@</button><button data-k="volplus" data-r>@volplus@</button></div>
</div>
<div class="txt"><input id="t" placeholder="Texte à envoyer" enterkeyhint="send"><button id="env">@envoyer@</button></div>
<div class="bas">
 <button class="miroir" id="reglages">@reglages@<span>Paramètres</span></button>
 <button class="miroir" id="miroir">@cast@<span id="lcast">Caster</span></button>
</div>
<div id="etat"></div>
</div>
<script>
let j=new URLSearchParams(location.search).get('j');
try{ if(j) localStorage.setItem('j',j); else j=localStorage.getItem('j'); }catch(e){}
const etat=document.getElementById('etat');
function post(url,body,montrer){
  if(navigator.vibrate) navigator.vibrate(10);
  return fetch(url,{method:'POST',headers:{'X-Jeton':j||''},body:body||''})
   .then(r=>r.text().then(t=>{etat.textContent=r.ok?(montrer?t:''):('Erreur '+r.status+(t?' : '+t:''))}))
   .catch(()=>{etat.textContent='NAS injoignable'});
}
document.querySelectorAll('[data-k]').forEach(b=>{
  let t1,t2; const k=b.dataset.k;
  const stop=()=>{clearTimeout(t1);clearInterval(t2)};
  b.addEventListener('pointerdown',e=>{e.preventDefault();post('/touche/'+k);
    if(b.hasAttribute('data-r')) t1=setTimeout(()=>{t2=setInterval(()=>post('/touche/'+k),160)},450);});
  ['pointerup','pointerleave','pointercancel'].forEach(ev=>b.addEventListener(ev,stop));
});
const champ=document.getElementById('t');
function envoyer(){ if(champ.value){post('/texte',champ.value);champ.value='';} }
document.getElementById('env').onclick=envoyer;
champ.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();envoyer();}});
document.getElementById('reglages').onclick=()=>post('/parametres');
window.etatCast=function(on){document.getElementById('lcast').textContent=on?'Arrêter':'Caster';
  document.getElementById('miroir').style.borderColor=on?'var(--acc)':'';document.getElementById('miroir').style.color=on?'var(--acc)':'';};
document.getElementById('miroir').onclick=()=>{
  if(window.FireApp){FireApp.caster();return;}etat.style.color='#9a9ba6';etat.textContent='Ouverture de la recopie…';
  post('/miroir','',true).then(()=>{setTimeout(()=>{etat.style.color='';},4000)});};
</script></body></html>"""

for _nom in IC:
    PAGE = PAGE.replace(f"@{_nom}@", ic(_nom))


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
        if self.path.startswith("/touche/"):
            code = TOUCHES.get(self.path[len("/touche/"):])
            if code is None:
                return self._rep(404)
            if code == 223:
                # Power : bascule veille / réveil selon l'état de l'écran
                ok, _ = shell("if dumpsys power | grep -q 'mWakefulness=Awake'; then input keyevent 223; else input keyevent 224; fi")
                return self._rep(200 if ok else 502)
            if code == 3 and LANCEUR:
                # Accueil → Projectivy (la touche Home injectée par ADB ouvre l'accueil Amazon)
                ok, _ = shell("am", "start", "-n", LANCEUR)
            else:
                ok, _ = shell("input", "keyevent", str(code))
            return self._rep(200 if ok else 502)
        if self.path == "/texte":
            t = "".join(c for c in corps if c not in "'\"\\`$;&|<>()").replace(" ", "%s")
            ok, _ = shell("input", "text", f"'{t}'") if t else (True, "")
            return self._rep(200 if ok else 502)
        if self.path == "/miroir":
            ok, sortie = shell("am", "start", "-n", MIROIR)
            msg = "Recopie prête : touche « Caster » sur le téléphone." if ok else sortie
            return self._rep(200 if ok else 502, msg.encode())
        if self.path == "/caster":
            url = corps.strip()
            if not re.fullmatch(r"rtsp://\d{1,3}(\.\d{1,3}){3}:\d{2,5}/", url):
                return self._rep(400, b"URL invalide")
            ok, sortie = shell("am", "start", "-a", "android.intent.action.VIEW", "-d", url, "-p", VLC)
            return self._rep(200 if ok else 502, sortie.encode())
        if self.path == "/caster-stop":
            ok, _ = shell("am", "force-stop", VLC)
            return self._rep(200 if ok else 502)
        if self.path == "/parametres":
            # Même route que le raccourci HTTP Shortcuts (nas-bouton), qui marche déjà
            try:
                req = urllib.request.Request(NAS_BOUTON + "/firestick-reglages", data=b"",
                                             method="POST", headers={"X-Jeton": JETON})
                with urllib.request.urlopen(req, timeout=10) as r:
                    return self._rep(200 if r.status == 200 else 502)
            except Exception as e:
                return self._rep(502, str(e).encode())
        self._rep(404)


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
