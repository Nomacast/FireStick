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
- Menus **Audio** et **Sous-titres** : pistes de la vidéo en cours dans l'appli Jellyfin du Fire Stick (API Jellyfin, commandes `SetAudioStreamIndex` / `SetSubtitleStreamIndex`). Grisés hors lecture Jellyfin.
- **Barre de temps** : position dans la vidéo Jellyfin ou SmartTube en cours ; on glisse et la vidéo saute au moment choisi (`POST /position/jellyfin|smarttube`, en secondes). SmartTube passe par la session multimédia d'Android (`dumpsys media_session` + `server/lecture/`, embarqué dans le serveur). Grisée sinon, et pendant un direct.

## Serveur sur le NAS
```
sudo curl -fsSL -o /usr/local/bin/telecommande-tv.py https://raw.githubusercontent.com/Nomacast/FireStick/main/server/telecommande-tv.py
sudo systemctl restart telecommande-tv
```

Les menus Audio / Sous-titres et la barre de temps ont besoin de `JELLYFIN_CLE` (et `JELLYFIN_URL`, par défaut `http://127.0.0.1:8096`) dans l'environnement du service, par exemple avec un `EnvironmentFile=`. La clé ne va jamais dans ce dépôt.

La clé de signature `app/firestick.jks` est volontairement dans le dépôt pour que les mises à jour s'installent par-dessus ; appli à usage perso uniquement.

## Assistant Fire Stick (à installer sur le Fire Stick)
Petite appli (`veilleur/`, paquet `fr.nomacast.veilleur`) pilotée par ADB : liste les enceintes Bluetooth appairées et connecte celle choisie dans le menu de la télécommande (ou aucune).
```
curl -fL -o /tmp/assistant.apk https://github.com/Nomacast/FireStick/releases/download/latest/veilleur.apk
adb install -r /tmp/assistant.apk
adb shell am broadcast -f 32 -n fr.nomacast.veilleur/.Enceinte -a fr.nomacast.LISTE
```

## Réveil Bluetooth (veille profonde)
En veille profonde le Fire Stick coupe son Wi-Fi. `server/bt-clavier.py` fait passer le NAS pour un clavier Bluetooth appairé au Fire Stick ; le bouton power l'utilise quand le Fire Stick est injoignable.
```
curl -fsSL https://raw.githubusercontent.com/Nomacast/FireStick/main/server/bt-clavier-install.sh | sudo sh
curl -X POST http://127.0.0.1:8111/appairage   # puis appairer « Clavier NAS » depuis le Fire Stick
```
