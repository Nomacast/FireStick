#!/usr/bin/env python3
"""Clavier Bluetooth émulé par le NAS, pour réveiller le Fire Stick en veille profonde.

En veille profonde, le Fire Stick coupe son Wi-Fi (ADB injoignable) mais garde le Bluetooth
à l'écoute. Ce service fait passer le NAS pour un clavier Bluetooth (HID classique) appairé
au Fire Stick : pour le réveiller, il se reconnecte à lui et envoie un appui sur Maj.

Contrôle local (127.0.0.1:8111) :
  POST /appairage  → rend le NAS visible 3 min (pour l'appairer depuis le Fire Stick)
  POST /reveil     → reconnexion Bluetooth + appui sur Maj
  GET  /etat       → JSON (hôte connu, connecté)

Nécessite : root, bluez (bluetoothd lancé avec --noplugin=input,hostname), python3-dbus, python3-gi.
Voir bt-clavier-install.sh.
"""
import http.server, json, os, socket, struct, threading, time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

PORT_CTRL = 17   # L2CAP PSM contrôle HID
PORT_INTR = 19   # L2CAP PSM interruption HID
FICHIER_HOTE = "/var/lib/bt-clavier/hote"
NOM = "Clavier NAS"
UUID_HID = "00001124-0000-1000-8000-00805f9b34fb"

# Descripteur HID : clavier standard, report ID 1
DESCRIPTEUR = "".join("""
05 01 09 06 a1 01 85 01 05 07 19 e0 29 e7 15 00 25 01 75 01 95 08 81 02
95 01 75 08 81 03 95 05 75 01 05 08 19 01 29 05 91 02 95 01 75 03 91 03
95 06 75 08 15 00 25 65 05 07 19 00 29 65 81 00 c0
""".split())

SDP = f"""<?xml version="1.0" encoding="UTF-8" ?>
<record>
  <attribute id="0x0001"><sequence><uuid value="0x1124" /></sequence></attribute>
  <attribute id="0x0004"><sequence>
    <sequence><uuid value="0x0100" /><uint16 value="0x0011" /></sequence>
    <sequence><uuid value="0x0011" /></sequence>
  </sequence></attribute>
  <attribute id="0x0005"><sequence><uuid value="0x1002" /></sequence></attribute>
  <attribute id="0x0006"><sequence>
    <uint16 value="0x656e" /><uint16 value="0x006a" /><uint16 value="0x0100" />
  </sequence></attribute>
  <attribute id="0x0009"><sequence><sequence>
    <uuid value="0x1124" /><uint16 value="0x0101" />
  </sequence></sequence></attribute>
  <attribute id="0x000d"><sequence><sequence>
    <sequence><uuid value="0x0100" /><uint16 value="0x0013" /></sequence>
    <sequence><uuid value="0x0011" /></sequence>
  </sequence></sequence></attribute>
  <attribute id="0x0100"><text value="{NOM}" /></attribute>
  <attribute id="0x0101"><text value="Clavier" /></attribute>
  <attribute id="0x0102"><text value="Nomacast" /></attribute>
  <attribute id="0x0200"><uint16 value="0x0100" /></attribute>
  <attribute id="0x0201"><uint16 value="0x0111" /></attribute>
  <attribute id="0x0202"><uint8 value="0x40" /></attribute>
  <attribute id="0x0203"><uint8 value="0x00" /></attribute>
  <attribute id="0x0204"><boolean value="true" /></attribute>
  <attribute id="0x0205"><boolean value="true" /></attribute>
  <attribute id="0x0206"><sequence><sequence>
    <uint8 value="0x22" /><text encoding="hex" value="{DESCRIPTEUR}" />
  </sequence></sequence></attribute>
  <attribute id="0x0207"><sequence><sequence>
    <uint16 value="0x0409" /><uint16 value="0x0100" />
  </sequence></sequence></attribute>
  <attribute id="0x020b"><uint16 value="0x0100" /></attribute>
  <attribute id="0x020c"><uint16 value="0x0c80" /></attribute>
  <attribute id="0x020d"><boolean value="false" /></attribute>
  <attribute id="0x020e"><boolean value="false" /></attribute>
  <attribute id="0x020f"><uint16 value="0x0640" /></attribute>
  <attribute id="0x0210"><uint16 value="0x0320" /></attribute>
</record>
"""

SOL_BLUETOOTH, BT_SECURITY, BT_SECURITY_MEDIUM = 274, 4, 2


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------- BlueZ (D-Bus) ----------

class Agent(dbus.service.Object):
    """Appairage « Just Works » : tout est accepté (le NAS n'a ni écran ni clavier)."""
    I = "org.bluez.Agent1"

    @dbus.service.method(I, in_signature="", out_signature="")
    def Release(self): pass

    @dbus.service.method(I, in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        faire_confiance(device)

    @dbus.service.method(I, in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        faire_confiance(device); return "0000"

    @dbus.service.method(I, in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        faire_confiance(device); return dbus.UInt32(0)

    @dbus.service.method(I, in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered): pass

    @dbus.service.method(I, in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode): pass

    @dbus.service.method(I, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        faire_confiance(device)

    @dbus.service.method(I, in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        faire_confiance(device)

    @dbus.service.method(I, in_signature="", out_signature="")
    def Cancel(self): pass


class Profil(dbus.service.Object):
    I = "org.bluez.Profile1"

    @dbus.service.method(I, in_signature="", out_signature="")
    def Release(self): pass

    @dbus.service.method(I, in_signature="oha{sv}", out_signature="")
    def NewConnection(self, device, fd, props):
        os.close(fd.take())

    @dbus.service.method(I, in_signature="o", out_signature="")
    def RequestDisconnection(self, device): pass


bus = None
adaptateur = None


def faire_confiance(chemin):
    try:
        dev = dbus.Interface(bus.get_object("org.bluez", chemin), "org.freedesktop.DBus.Properties")
        dev.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True))
        log("Appareil approuvé :", chemin)
    except Exception as e:
        log("Approbation impossible :", e)


def init_bluez():
    global bus, adaptateur
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    adaptateur = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/hci0"),
                                "org.freedesktop.DBus.Properties")
    adaptateur.Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True))
    adaptateur.Set("org.bluez.Adapter1", "Alias", dbus.String(NOM))
    adaptateur.Set("org.bluez.Adapter1", "Pairable", dbus.Boolean(True))

    Agent(bus, "/nomacast/agent")
    am = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.AgentManager1")
    am.RegisterAgent("/nomacast/agent", "NoInputNoOutput")
    am.RequestDefaultAgent("/nomacast/agent")

    Profil(bus, "/nomacast/profil")
    pm = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.ProfileManager1")
    pm.RegisterProfile("/nomacast/profil", UUID_HID, {
        "ServiceRecord": SDP,
        "Role": "server",
        "RequireAuthentication": False,
        "RequireAuthorization": False,
    })
    log("BlueZ prêt (agent + profil HID)")


def rendre_visible(secondes=180):
    adaptateur.Set("org.bluez.Adapter1", "DiscoverableTimeout", dbus.UInt32(secondes))
    adaptateur.Set("org.bluez.Adapter1", "Discoverable", dbus.Boolean(True))
    log(f"Visible pendant {secondes} s")


# ---------- Liaison HID (L2CAP) ----------

class Liaison:
    def __init__(self):
        self.verrou = threading.Lock()
        self.ctrl = None
        self.intr = None
        self.hote = self._lire_hote()

    @staticmethod
    def _lire_hote():
        try:
            return open(FICHIER_HOTE).read().strip() or None
        except OSError:
            return None

    def _noter_hote(self, mac):
        if mac != self.hote:
            os.makedirs(os.path.dirname(FICHIER_HOTE), exist_ok=True)
            open(FICHIER_HOTE, "w").write(mac)
            self.hote = mac
            log("Hôte enregistré :", mac)

    def connecte(self):
        return self.intr is not None

    def fermer(self):
        for s in (self.intr, self.ctrl):
            try:
                if s: s.close()
            except OSError:
                pass
        self.ctrl = self.intr = None

    # Le Fire Stick se connecte à nous (appairage, ou quand il est réveillé)
    def ecouter(self):
        def serveur(psm):
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((socket.BDADDR_ANY, psm))
            s.listen(1)
            return s
        sc, si = serveur(PORT_CTRL), serveur(PORT_INTR)
        log("En écoute sur les canaux HID 17/19")
        while True:
            c, (mac, _) = sc.accept()
            i, _ = si.accept()
            with self.verrou:
                self.fermer()
                self.ctrl, self.intr = c, i
                self._noter_hote(mac)
            log("Connecté par", mac)
            threading.Thread(target=self._surveiller, args=(c,), daemon=True).start()

    def _surveiller(self, ctrl):
        try:
            while True:
                d = ctrl.recv(64)
                if not d:
                    break
                # SET_PROTOCOL / SET_REPORT… : on acquitte (HANDSHAKE successful)
                if d[0] & 0xF0 in (0x70, 0x50, 0x90):
                    ctrl.send(b"\x00")
        except OSError:
            pass
        with self.verrou:
            if self.ctrl is ctrl:
                self.fermer()
        log("Déconnecté")

    # Nous nous connectons au Fire Stick (réveil)
    def reconnecter(self):
        if not self.hote:
            raise RuntimeError("Fire Stick pas encore appairé")
        socks = []
        for psm in (PORT_CTRL, PORT_INTR):
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
            try:
                s.setsockopt(SOL_BLUETOOTH, BT_SECURITY, struct.pack("BB", BT_SECURITY_MEDIUM, 0))
            except OSError:
                pass
            s.settimeout(12)
            s.connect((self.hote, psm))
            s.settimeout(None)
            socks.append(s)
        self.fermer()
        self.ctrl, self.intr = socks
        threading.Thread(target=self._surveiller, args=(self.ctrl,), daemon=True).start()
        log("Reconnecté à", self.hote)

    def touche(self, modif=0x02, code=0x00):
        """Appui puis relâchement (par défaut : Maj gauche, sans effet à l'écran)."""
        self.intr.send(bytes([0xA1, 0x01, modif, 0x00, code, 0, 0, 0, 0, 0]))
        time.sleep(0.05)
        self.intr.send(bytes([0xA1, 0x01, 0, 0, 0, 0, 0, 0, 0, 0]))

    def reveiller(self):
        with self.verrou:
            for essai in range(2):
                try:
                    if not self.connecte():
                        self.reconnecter()
                    self.touche()
                    return True, "ok"
                except Exception as e:
                    log("Réveil, essai", essai + 1, ":", e)
                    self.fermer()
                    time.sleep(1)
            return False, "Fire Stick injoignable en Bluetooth"


liaison = Liaison()


# ---------- Contrôle local ----------

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _rep(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/etat":
            return self._rep(200, {"hote": liaison.hote, "connecte": liaison.connecte()})
        self._rep(404, {})

    def do_POST(self):
        if self.path == "/reveil":
            ok, msg = liaison.reveiller()
            return self._rep(200 if ok else 502, {"ok": ok, "message": msg})
        if self.path == "/appairage":
            GLib.idle_add(rendre_visible)
            return self._rep(200, {"ok": True, "message": "Visible 3 min"})
        self._rep(404, {})


if __name__ == "__main__":
    init_bluez()
    threading.Thread(target=liaison.ecouter, daemon=True).start()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8111), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("Contrôle sur 127.0.0.1:8111")
    GLib.MainLoop().run()
