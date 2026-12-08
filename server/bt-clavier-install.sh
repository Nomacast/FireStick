#!/bin/sh
# Installe le clavier Bluetooth émulé (réveil du Fire Stick) sur le NAS.
# Usage : curl -fsSL https://raw.githubusercontent.com/Nomacast/FireStick/main/server/bt-clavier-install.sh | sudo sh
set -e
BASE=https://raw.githubusercontent.com/Nomacast/FireStick/main/server

apt-get install -y bluez python3-dbus python3-gi

# 1. bluetoothd sans les plugins « input » (il occupe les canaux HID 17/19) et « hostname » (il impose la classe « ordinateur »)
mkdir -p /etc/systemd/system/bluetooth.service.d
cat > /etc/systemd/system/bluetooth.service.d/clavier.conf <<'EOF'
[Service]
ExecStart=
ExecStart=/usr/libexec/bluetooth/bluetoothd --noplugin=input,hostname
EOF

# 2. Le NAS se présente comme un clavier (classe Bluetooth « périphérique / clavier »)
CONF=/etc/bluetooth/main.conf
cp -n $CONF $CONF.avant-clavier 2>/dev/null || true
if grep -qE '^#?Class *=' $CONF; then
  sed -i -E 's/^#?Class *=.*/Class = 0x002540/' $CONF
else
  sed -i 's/^\[General\]/[General]\nClass = 0x002540/' $CONF
fi
if grep -qE '^#?JustWorksRepairing *=' $CONF; then
  sed -i -E 's/^#?JustWorksRepairing *=.*/JustWorksRepairing = always/' $CONF
fi

# 3. Le service
curl -fsSL -o /usr/local/bin/bt-clavier.py $BASE/bt-clavier.py
cat > /etc/systemd/system/bt-clavier.service <<'EOF'
[Unit]
Description=Clavier Bluetooth emule (reveil du Fire Stick)
After=bluetooth.service
Requires=bluetooth.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/bt-clavier.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl restart bluetooth
sleep 2
systemctl enable --now bt-clavier
sleep 2
systemctl --no-pager status bt-clavier | head -5
echo
echo "OK. Pour appairer : curl -X POST http://127.0.0.1:8111/appairage"
