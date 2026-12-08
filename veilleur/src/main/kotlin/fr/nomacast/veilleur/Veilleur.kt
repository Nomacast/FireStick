package fr.nomacast.veilleur

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.os.Bundle
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import android.widget.Toast

private const val TAG = "Veilleur"

private fun demarrer(ctx: Context) {
    ctx.startForegroundService(Intent(ctx, VeilleurService::class.java))
}

/**
 * Service au premier plan qui tient :
 * - un verrou processeur (PARTIAL_WAKE_LOCK) : le Fire Stick ne passe pas en veille profonde ;
 * - un verrou Wi-Fi haute performance : la radio reste connectée, écran éteint.
 * L'écran, lui, s'éteint normalement (KEYCODE_SLEEP) et se rallume par KEYCODE_WAKEUP via ADB.
 */
class VeilleurService : Service() {

    private var cpu: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(1, notification())
        if (cpu?.isHeld != true) {
            cpu = getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "veilleur:cpu")
                .apply { setReferenceCounted(false); acquire() }
        }
        if (wifi?.isHeld != true) {
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            wifi = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "veilleur:wifi")
                .apply { setReferenceCounted(false); acquire() }
        }
        Log.i(TAG, "Verrous actifs : cpu=${cpu?.isHeld} wifi=${wifi?.isHeld}")
        return START_STICKY
    }

    override fun onDestroy() {
        try { cpu?.release() } catch (_: Exception) {}
        try { wifi?.release() } catch (_: Exception) {}
        Log.i(TAG, "Verrous relâchés")
        super.onDestroy()
    }

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel("veilleur", "Veilleur", NotificationManager.IMPORTANCE_MIN)
        )
        return Notification.Builder(this, "veilleur")
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentTitle("Veilleur")
            .setContentText("Garde le Fire Stick joignable en veille")
            .setOngoing(true)
            .build()
    }
}

/** Ouverture manuelle : démarre le service et se ferme aussitôt. */
class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        demarrer(this)
        Toast.makeText(this, "Veilleur actif", Toast.LENGTH_SHORT).show()
        finish()
    }
}

/** Relance au démarrage du Fire Stick et après une mise à jour de l'appli. */
class Demarrage : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Log.i(TAG, "Démarrage : ${intent.action}")
        demarrer(context)
    }
}
