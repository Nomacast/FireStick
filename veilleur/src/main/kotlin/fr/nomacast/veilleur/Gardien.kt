package fr.nomacast.veilleur

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.bluetooth.BluetoothA2dp
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothProfile
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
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
            reactiverAccessibilite(c)
            surveiller()
        }
    }

    /** Enceinte choisie dans la télécommande : si une autre se reconnecte seule, on la déconnecte. */
    private val enceintes = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (i.getIntExtra(BluetoothProfile.EXTRA_STATE, -1) != BluetoothProfile.STATE_CONNECTED) return
            @Suppress("DEPRECATION")
            val d: BluetoothDevice = i.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE) ?: return
            val choix = Enceinte.choix(c)
            if (choix == null || d.address == choix) return
            Log.i(TAG, "${d.address} s'est reconnectée alors que le choix est $choix : déconnexion")
            @Suppress("DEPRECATION")
            val bt = BluetoothAdapter.getDefaultAdapter() ?: return
            bt.getProfileProxy(applicationContext, object : BluetoothProfile.ServiceListener {
                override fun onServiceConnected(p: Int, proxy: BluetoothProfile) {
                    try {
                        BluetoothA2dp::class.java.getMethod("disconnect", BluetoothDevice::class.java)
                            .invoke(proxy, d)
                    } catch (e: Throwable) {
                        Log.w(TAG, "Déconnexion impossible : ${e.cause ?: e}")
                    }
                    bt.closeProfileProxy(BluetoothProfile.A2DP, proxy)
                }
                override fun onServiceDisconnected(p: Int) {}
            }, BluetoothProfile.A2DP)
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
        registerReceiver(enceintes, IntentFilter(BluetoothA2dp.ACTION_CONNECTION_STATE_CHANGED))
        reactiverAccessibilite(this)
        surveiller()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        try { unregisterReceiver(ecran) } catch (_: Exception) {}
        try { unregisterReceiver(enceintes) } catch (_: Exception) {}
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
        if (Vigie.active) return   // la vigie (accessibilité) s'en charge, de façon plus fiable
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

        /** Services d'accessibilité à garder actifs (Fire OS les efface parfois). */
        private val ACCESSIBILITE = listOf(
            "com.spocky.projengmenu/.services.ProjectivyAccessibilityService",
            "fr.nomacast.veilleur/.Vigie",
        )

        /**
         * Remet Projectivy et la Vigie dans les services d'accessibilité s'ils ont disparu.
         * Nécessite une fois : adb shell pm grant fr.nomacast.veilleur android.permission.WRITE_SECURE_SETTINGS
         */
        fun reactiverAccessibilite(ctx: Context) {
            val cr = ctx.contentResolver
            val actuel = Settings.Secure.getString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
                .orEmpty().split(':').filter { it.isNotBlank() && it != "null" }
            val presents = actuel.mapNotNull { ComponentName.unflattenFromString(it) }.toSet()
            val manquants = ACCESSIBILITE.filter { ComponentName.unflattenFromString(it) !in presents }
            if (manquants.isEmpty()) return
            try {
                Settings.Secure.putString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                    (actuel + manquants).joinToString(":"))
                Settings.Secure.putString(cr, Settings.Secure.ACCESSIBILITY_ENABLED, "1")
                Log.i(TAG, "Accessibilité réactivée : $manquants")
            } catch (e: SecurityException) {
                Log.w(TAG, "Accessibilité effacée ($manquants) mais WRITE_SECURE_SETTINGS non accordée")
            }
        }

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
