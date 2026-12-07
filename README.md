# Fire Stick — télécommande

Micro-appli Android qui affiche en plein écran la télécommande web servie par le NAS (`telecommande-tv.py`, port 8097, via ADB).

- Premier lancement : coller l'adresse complète avec le jeton (`http://100.67.8.41:8097/?j=…`). Le jeton n'est stocké que sur le téléphone.
- Boutons de volume du téléphone → volume du Fire Stick.
- Appui long sur Retour → changer l'adresse.

APK : onglet **Releases** → `latest` → `firestick.apk` (recompilée à chaque push par GitHub Actions).

La clé de signature `app/firestick.jks` est volontairement dans le dépôt pour que les mises à jour s'installent par-dessus ; appli à usage perso uniquement.
