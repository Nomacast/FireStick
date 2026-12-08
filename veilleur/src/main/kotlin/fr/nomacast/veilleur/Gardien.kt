package fr.nomacast.veilleur

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log

/**
 * Gardien : à chaque allumage de l'écran (et au démarrage), si l'accueil Amazon passe au
 * premier plan, on ouvre Projectivy à la place.
 *
 * Réglages ADB nécessaires (une fois) :
 *   appops set fr.nomacast.veilleur SYSTEM_ALERT_WINDOW allow   (lancer une activité depuis l'arrière-plan)
 *   appops set fr.nomacast.veilleur GET_USAGE_STATS allow       (savoir quelle appli est au premier plan)
 */
class Gardien : Service() {

    private val ui = Handler(Looper.getMainLooper())

    private val ecran = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            Log.i(TAG, "Écran : ${i.action}")
            surveiller()
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        startForeground(2, notification())
        registerReceiver(ecran, IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        })
        surveiller()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        try { unregisterReceiver(ecran) } catch (_: Exception) {}
        super.onDestroy()
    }

    /** Vérifie plusieurs fois après l'allumage : l'accueil Amazon peut arriver avec un peu de retard. */
    private fun surveiller() {
        ui.removeCallbacksAndMessages(null)
        listOf(1500L, 3500L, 6000L, 10000L).forEachIndexed { i, delai ->
            ui.postDelayed({ verifier(premiereVerif = i == 0) }, delai)
        }
    }

    private fun verifier(premiereVerif: Boolean) {
        val premier = premierPlan()
        Log.i(TAG, "Premier plan : $premier")
        // Sans l'autorisation « usage » on ne sait pas ce qui est affiché : une seule ouverture, au début
        if (premier in ACCUEILS_AMAZON || (premier == null && premiereVerif)) {
            ouvrirProjectivy()
        }
    }

    /** Paquet de la dernière appli passée au premier plan (null si l'autorisation manque). */
    private fun premierPlan(): String? {
        val usm = getSystemService(UsageStatsManager::class.java) ?: return null
        val fin = System.currentTimeMillis()
        val ev = usm.queryEvents(fin - 5 * 60_000, fin) ?: return null
        val e = UsageEvents.Event()
        var dernier: String? = null
        while (ev.hasNextEvent()) {
            ev.getNextEvent(e)
            @Suppress("DEPRECATION")
            if (e.eventType == UsageEvents.Event.MOVE_TO_FOREGROUND) dernier = e.packageName
        }
        return dernier
    }

    private fun ouvrirProjectivy() {
        try {
            startActivity(
                Intent(Intent.ACTION_MAIN)
                    .setComponent(ComponentName.unflattenFromString(PROJECTIVY))
                    .addCategory(Intent.CATEGORY_HOME)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
            )
            Log.i(TAG, "Projectivy ouvert")
        } catch (e: Exception) {
            Log.w(TAG, "Impossible d'ouvrir Projectivy : $e")
        }
    }

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("gardien", "Gardien", NotificationManager.IMPORTANCE_MIN))
        return Notification.Builder(this, "gardien")
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Assistant Fire Stick")
            .setContentText("Ouvre Projectivy au réveil")
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val TAG = "GardienFireStick"
        const val PROJECTIVY = "com.spocky.projengmenu/.ui.home.MainActivity"
        val ACCUEILS_AMAZON = setOf("com.amazon.tv.launcher", "com.amazon.firehomestarter")

        fun demarrer(ctx: Context) {
            try {
                ctx.startForegroundService(Intent(ctx, Gardien::class.java))
            } catch (e: Exception) {
                Log.w(TAG, "Démarrage impossible : $e")
            }
        }
    }
}

/** Démarre le gardien au boot du Fire Stick et après une mise à jour de l'appli. */
class Demarrage : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Gardien.demarrer(context)
    }
}
