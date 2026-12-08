# Fire Stick — télécommande

Micro-appli Android qui affiche en plein écran la télécommande web servie par le NAS (`server/telecommande-tv.py`, port 8110, via ADB).

## Appli
- Premier lancement : coller l'adresse complète avec le jeton (`http://100.67.8.41:8110/?j=…`). Le jeton n'est stocké que sur le téléphone.
- Boutons de volume du téléphone → volume du Fire Stick ; appui long sur Retour → changer l'adresse.
- Tuiles de réglages rapides : **Veille TV** (veille/réveil) et **Accueil TV** (Projectivy).
- APK : onglet **Releases** → `latest` → `firestick.apk` (recompilée à chaque push par GitHub Actions).

## Télécommande (page web)
- Pastille d'état (allumé / en veille / injoignable), bouton power (appui : veille/réveil, appui long : redémarrage).
- Croix : appui, maintien (répétition) ou glissement.
- Accueil → Projectivy ; raccourcis Jellyfin, SmartTube, Moonlight.
- Bluetooth : appui = on/off, appui long = réglages Bluetooth (via nas-bouton). Paramètres via nas-bouton.

## Serveur sur le NAS
```
sudo curl -fsSL -o /usr/local/bin/telecommande-tv.py https://raw.githubusercontent.com/Nomacast/FireStick/main/server/telecommande-tv.py
sudo systemctl restart telecommande-tv
```

La clé de signature `app/firestick.jks` est volontairement dans le dépôt pour que les mises à jour s'installent par-dessus ; appli à usage perso uniquement.

## Veilleur (à installer sur le Fire Stick)
Petite appli (`veilleur/`) qui garde le processeur et le Wi-Fi du Fire Stick actifs pendant la veille, pour que le bouton power puisse le rallumer par ADB même après une longue veille. Démarre seule au boot.
```
curl -fL -o /tmp/veilleur.apk https://github.com/Nomacast/FireStick/releases/download/latest/veilleur.apk
adb install -r /tmp/veilleur.apk
adb shell dumpsys deviceidle whitelist +fr.nomacast.veilleur
adb shell am start -n fr.nomacast.veilleur/.MainActivity
adb shell dumpsys power | grep -i veilleur
```

## Réveil Bluetooth (veille profonde)
En veille profonde le Fire Stick coupe son Wi-Fi. `server/bt-clavier.py` fait passer le NAS pour un clavier Bluetooth appairé au Fire Stick ; le bouton power l'utilise quand le Fire Stick est injoignable.
```
curl -fsSL https://raw.githubusercontent.com/Nomacast/FireStick/main/server/bt-clavier-install.sh | sudo sh
curl -X POST http://127.0.0.1:8111/appairage   # puis appairer « Clavier NAS » depuis le Fire Stick
```
