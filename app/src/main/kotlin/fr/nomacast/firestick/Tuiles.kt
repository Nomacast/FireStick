package fr.nomacast.firestick

import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.widget.Toast
import kotlin.concurrent.thread

/** Tuile de base : envoie une commande au NAS et affiche le résultat. */
abstract class TuileFireStick(private val chemin: String, private val action: String) : TileService() {

    override fun onStartListening() {
        qsTile?.apply { state = Tile.STATE_INACTIVE; updateTile() }
    }

    override fun onClick() {
        qsTile?.apply { state = Tile.STATE_ACTIVE; updateTile() }
        val app = applicationContext
        thread {
            val code = Config.post(app, chemin)
            mainExecutor.execute {
                qsTile?.apply { state = Tile.STATE_INACTIVE; updateTile() }
                val texte = when (code) {
                    200 -> action
                    -1 -> "NAS injoignable"
                    else -> "Fire Stick injoignable ($code)"
                }
                Toast.makeText(app, texte, Toast.LENGTH_SHORT).show()
            }
        }
    }
}

/** Veille / réveil du Fire Stick. */
class TuilePower : TuileFireStick("/power", "Fire Stick : veille / réveil")

/** Retour à Projectivy. */
class TuileAccueil : TuileFireStick("/touche/accueil", "Fire Stick : accueil")
