package fr.nomacast.firestick

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import android.widget.Toast
import com.pedro.common.ConnectChecker
import com.pedro.encoder.input.sources.audio.InternalAudioSource
import com.pedro.encoder.input.sources.video.ScreenSource
import com.pedro.rtspserver.RtspServerStream
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.URL
import kotlin.concurrent.thread

/**
 * Capture l'écran + le son du téléphone, les diffuse en RTSP (rtsp://<ip-wifi>:8554/)
 * et demande au NAS d'ouvrir ce flux dans VLC sur le Fire Stick.
 */
class CastService : Service(), ConnectChecker {

    private var projection: MediaProjection? = null
    private var stream: RtspServerStream? = null
    private var base = ""
    private var jeton = ""
    private val ui = Handler(Looper.getMainLooper())

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> { stopSelf(); return START_NOT_STICKY }
            ACTION_START -> demarrer(intent)
        }
        return START_NOT_STICKY
    }

    private fun demarrer(intent: Intent) {
        // Android 14+ : le service doit être au premier plan AVANT getMediaProjection
        startForeground(NOTIF_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)

        base = intent.getStringExtra(EXTRA_BASE) ?: ""
        jeton = intent.getStringExtra(EXTRA_JETON) ?: ""
        val code = intent.getIntExtra(EXTRA_CODE, 0)
        @Suppress("DEPRECATION")
        val data: Intent? = intent.getParcelableExtra(EXTRA_DATA)

        try {
            val mpm = getSystemService(MediaProjectionManager::class.java)
            val mp = mpm.getMediaProjection(code, data!!) ?: throw IllegalStateException("MediaProjection refusée")
            mp.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() { ui.post { stopSelf() } }
            }, ui)
            projection = mp

            val s = RtspServerStream(this, PORT, this, ScreenSource(applicationContext, mp), InternalAudioSource(mp))
            // Débit d'images constant même si l'écran ne bouge pas
            s.getGlInterface().setForceRender(true, 30)
            val ok = s.prepareVideo(1920, 1080, 12_000_000, 30, 1) && s.prepareAudio(48000, true, 128_000)
            if (!ok) throw IllegalStateException("Encodeur non supporté")
            s.startStream()
            stream = s
            actif = true

            val ip = ipWifi() ?: throw IllegalStateException("Pas d'adresse Wi-Fi")
            val url = "rtsp://$ip:$PORT/"
            Log.i(TAG, "Flux prêt : $url")
            thread {
                // Laisse le serveur RTSP démarrer avant que VLC se connecte
                Thread.sleep(800)
                val rep = nas("/caster", url)
                if (rep != 200) toast("Le Fire Stick n'a pas pu ouvrir le flux ($rep)")
            }
        } catch (e: Exception) {
            Log.e(TAG, "Échec du cast", e)
            toast("Cast impossible : ${e.message}")
            stopSelf()
        }
    }

    override fun onDestroy() {
        val etaitActif = actif
        actif = false
        try { stream?.stopStream() } catch (_: Exception) {}
        try { stream?.release() } catch (_: Exception) {}
        stream = null
        projection?.stop()
        projection = null
        if (etaitActif && base.isNotEmpty()) thread { nas("/caster-stop", "") }
        super.onDestroy()
    }

    // ---------- Réseau ----------

    /** IPv4 de l'interface Wi-Fi (pas celle de Tailscale). */
    private fun ipWifi(): String? {
        val cm = getSystemService(ConnectivityManager::class.java)
        for (n in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(n) ?: continue
            if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue
            val lp = cm.getLinkProperties(n) ?: continue
            lp.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
                ?.let { return it.hostAddress }
        }
        return null
    }

    private fun nas(chemin: String, corps: String): Int = try {
        val c = URL(base + chemin).openConnection() as HttpURLConnection
        c.requestMethod = "POST"
        c.connectTimeout = 5000
        c.readTimeout = 15000
        c.doOutput = true
        c.setRequestProperty("X-Jeton", jeton)
        c.outputStream.use { it.write(corps.toByteArray()) }
        c.responseCode.also { c.disconnect() }
    } catch (e: Exception) {
        Log.e(TAG, "NAS $chemin", e)
        -1
    }

    // ---------- Notification ----------

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CANAL, "Cast vers le Fire Stick", NotificationManager.IMPORTANCE_LOW))
        val stop = PendingIntent.getService(
            this, 0, Intent(this, CastService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        val ouvrir = PendingIntent.getActivity(
            this, 1, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CANAL)
            .setSmallIcon(android.R.drawable.ic_menu_upload)
            .setContentTitle("Cast vers le Fire Stick")
            .setContentText("Écran et son du téléphone diffusés sur la télé")
            .setContentIntent(ouvrir)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Arrêter", stop).build())
            .build()
    }

    private fun toast(msg: String) = ui.post { Toast.makeText(applicationContext, msg, Toast.LENGTH_LONG).show() }

    // ---------- ConnectChecker (événements du serveur RTSP) ----------

    override fun onConnectionStarted(url: String) {}
    override fun onConnectionSuccess() { Log.i(TAG, "Client RTSP connecté") }
    override fun onConnectionFailed(reason: String) { Log.w(TAG, "RTSP : $reason") }
    override fun onDisconnect() {}
    override fun onAuthError() {}
    override fun onAuthSuccess() {}

    companion object {
        const val ACTION_START = "fr.nomacast.firestick.START"
        const val ACTION_STOP = "fr.nomacast.firestick.STOP"
        const val EXTRA_CODE = "code"
        const val EXTRA_DATA = "data"
        const val EXTRA_BASE = "base"
        const val EXTRA_JETON = "jeton"
        private const val PORT = 8554
        private const val NOTIF_ID = 1
        private const val CANAL = "cast"
        private const val TAG = "FireCast"

        @Volatile
        var actif = false
    }
}
