package fr.nomacast.veilleur

import android.accessibilityservice.AccessibilityService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.accessibility.AccessibilityEvent

/**
 * Vigie : service d'accessibilité qui remplace l'accueil Amazon par Projectivy,
 * au démarrage, au réveil et à chaque fois qu'il revient au premier plan.
 *
 * Plus fiable que le gardien (UsageStats + BOOT_COMPLETED) : le système relance lui-même
 * un service d'accessibilité au boot, et la fenêtre active est connue avec certitude.
 *
 * Activation (une fois, depuis le NAS ; garder Projectivy, séparé par « : ») :
 *   adb shell settings put secure enabled_accessibility_services \
 *     com.spocky.projengmenu/.services.ProjectivyAccessibilityService:fr.nomacast.veilleur/.Vigie
 *   adb shell settings put secure accessibility_enabled 1
 */
class Vigie : AccessibilityService() {

    private val ui = Handler(Looper.getMainLooper())
    private var dernierLancement = 0L

    private val ecran = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            Log.i(TAG, "Écran : ${i.action}")
            verifierPlusieursFois()
        }
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        active = true
        Log.i(TAG, "Vigie active")
        registerReceiver(ecran, IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        })
        // Le gardien (enceintes) démarre aussi d'ici : plus sûr que BOOT_COMPLETED sur Fire OS
        Gardien.demarrer(this)
        verifierPlusieursFois()
    }

    override fun onAccessibilityEvent(e: AccessibilityEvent?) {
        if (e?.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return
        val paquet = e.packageName?.toString() ?: return
        if (paquet !in Gardien.ACCUEILS_AMAZON) return
        val classe = e.className?.toString().orEmpty()
        Log.i(TAG, "Fenêtre Amazon : $paquet / $classe")
        // On ne touche qu'à l'écran d'accueil : pas au menu de l'appui long sur Accueil, ni aux réglages
        if (estAccueil(classe)) ouvrirProjectivy()
    }

    override fun onInterrupt() {}

    override fun onDestroy() {
        active = false
        ui.removeCallbacksAndMessages(null)
        try { unregisterReceiver(ecran) } catch (_: Exception) {}
        super.onDestroy()
    }

    /** Au boot et au réveil, l'accueil Amazon peut revenir avec retard (rechargement des bandeaux). */
    private fun verifierPlusieursFois() {
        ui.removeCallbacksAndMessages(null)
        listOf(500L, 1500L, 3000L, 5000L, 8000L, 12000L, 20000L, 30000L).forEach { d ->
            ui.postDelayed({ verifierFenetre() }, d)
        }
    }

    private fun verifierFenetre() {
        val paquet = try { rootInActiveWindow?.packageName?.toString() } catch (_: Exception) { null }
        Log.i(TAG, "Fenêtre active : $paquet")
        if (paquet in Gardien.ACCUEILS_AMAZON) ouvrirProjectivy()
    }

    private fun ouvrirProjectivy() {
        val maintenant = SystemClock.elapsedRealtime()
        if (maintenant - dernierLancement < 1000) return   // évite les rafales
        dernierLancement = maintenant
        try {
            startActivity(
                Intent(Intent.ACTION_MAIN)
                    .setComponent(ComponentName.unflattenFromString(Gardien.PROJECTIVY))
                    .addCategory(Intent.CATEGORY_HOME)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
            )
            Log.i(TAG, "Projectivy ouvert")
        } catch (e: Exception) {
            Log.w(TAG, "Impossible d'ouvrir Projectivy : $e")
        }
    }

    companion object {
        private const val TAG = "VigieFireStick"

        /** Vrai quand la vigie tourne : le gardien laisse alors l'accueil tranquille. */
        @Volatile var active = false

        /** Activité d'accueil (HomeActivity_vNext…), ou classe inconnue (vue interne) : on redirige. */
        fun estAccueil(classe: String): Boolean =
            classe.isEmpty() || classe.contains("Home", ignoreCase = true)
    }
}
