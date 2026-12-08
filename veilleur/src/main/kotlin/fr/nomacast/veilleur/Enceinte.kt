package fr.nomacast.veilleur

import android.bluetooth.BluetoothA2dp
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothClass
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothProfile
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject

/**
 * Assistant Fire Stick : choix de l'enceinte Bluetooth, piloté par ADB depuis le NAS.
 *
 *   am broadcast -f 32 -n fr.nomacast.veilleur/.Enceinte -a fr.nomacast.LISTE
 *   am broadcast -f 32 -n fr.nomacast.veilleur/.Enceinte -a fr.nomacast.CONNECTER --es mac AA:BB:…|aucune
 *
 * Le résultat (JSON) est renvoyé dans le « data » du broadcast :
 *   {"enceintes":[{"nom":"SRS-XB100","mac":"…","connectee":true}]}  ou  {"erreur":"…"}
 */
class Enceinte : BroadcastReceiver() {

    override fun onReceive(ctx: Context, intent: Intent) {
        Gardien.demarrer(ctx)   // au cas où le gardien ne tournerait pas encore
        contexte = ctx.applicationContext
        val attente = goAsync()
        @Suppress("DEPRECATION")
        val bt = BluetoothAdapter.getDefaultAdapter()
        if (bt == null || !bt.isEnabled) {
            attente.resultData = JSONObject().put("erreur", "Bluetooth désactivé").toString()
            attente.finish()
            return
        }
        bt.getProfileProxy(ctx.applicationContext, object : BluetoothProfile.ServiceListener {
            override fun onServiceConnected(profil: Int, proxy: BluetoothProfile) {
                val a2dp = proxy as BluetoothA2dp
                Thread {
                    attente.resultData = try {
                        if (intent.action == ACTION_CONNECTER) {
                            connecter(bt, a2dp, intent.getStringExtra("mac") ?: "aucune")
                        }
                        liste(bt, a2dp).toString()
                    } catch (e: Throwable) {
                        Log.e(TAG, "Échec", e)
                        JSONObject().put("erreur", e.cause?.message ?: e.message ?: e.toString()).toString()
                    }
                    bt.closeProfileProxy(BluetoothProfile.A2DP, proxy)
                    attente.finish()
                }.start()
            }

            override fun onServiceDisconnected(profil: Int) {}
        }, BluetoothProfile.A2DP)
    }

    private fun connecter(bt: BluetoothAdapter, a2dp: BluetoothA2dp, mac: String) {
        memoriser(mac)
        // Les autres enceintes : reconnexion automatique interdite, puis déconnexion
        for (d in enceintes(bt)) {
            if (d.address == mac) continue
            verrouiller(a2dp, d, autorise = false)
            if (a2dp.getConnectionState(d) != BluetoothProfile.STATE_DISCONNECTED) appel(a2dp, "disconnect", d)
        }
        if (mac != "aucune") {
            val cible = bt.getRemoteDevice(mac)
            verrouiller(a2dp, cible, autorise = true)
            appel(a2dp, "connect", cible)
            // Laisse le temps à la connexion de s'établir (5 s max)
            repeat(10) {
                if (a2dp.getConnectionState(cible) == BluetoothProfile.STATE_CONNECTED) return
                Thread.sleep(500)
            }
        } else {
            Thread.sleep(800)
        }
    }

    /**
     * Autorise ou interdit la (re)connexion automatique d'une enceinte.
     * Android 11 : setConnectionPolicy (100 = autorisé, 0 = interdit) ; plus ancien : setPriority.
     */
    private fun verrouiller(a2dp: BluetoothA2dp, d: BluetoothDevice, autorise: Boolean) {
        val valeur = if (autorise) 100 else 0
        for (nom in listOf("setConnectionPolicy", "setPriority")) {
            try {
                val m = BluetoothA2dp::class.java.getMethod(nom, BluetoothDevice::class.java, Int::class.javaPrimitiveType)
                val ok = m.invoke(a2dp, d, valeur) as Boolean
                Log.i(TAG, "$nom(${d.address}, $valeur) = $ok")
                if (ok) { verrouOk = true; return }
            } catch (e: Throwable) {
                Log.w(TAG, "$nom indisponible : ${e.cause ?: e}")
            }
        }
        verrouOk = false
    }

    private var verrouOk: Boolean? = null

    private fun enceintes(bt: BluetoothAdapter) = bt.bondedDevices.filter { d ->
        d.bluetoothClass?.majorDeviceClass == BluetoothClass.Device.Major.AUDIO_VIDEO ||
            d.uuids?.any { it.toString().startsWith("0000110b", ignoreCase = true) } == true
    }

    /** connect()/disconnect() de BluetoothA2dp sont masquées : appel par réflexion. */
    private fun appel(a2dp: BluetoothA2dp, methode: String, d: BluetoothDevice): Boolean {
        val m = BluetoothA2dp::class.java.getMethod(methode, BluetoothDevice::class.java)
        val ok = m.invoke(a2dp, d) as Boolean
        Log.i(TAG, "$methode(${d.address}) = $ok")
        return ok
    }

    private fun liste(bt: BluetoothAdapter, a2dp: BluetoothA2dp): JSONObject {
        val tab = JSONArray()
        for (d in enceintes(bt)) {
            val etat = a2dp.getConnectionState(d)
            tab.put(
                JSONObject()
                    .put("nom", d.name ?: d.address)
                    .put("mac", d.address)
                    .put("connectee", etat == BluetoothProfile.STATE_CONNECTED)
                    .put("connexion", etat == BluetoothProfile.STATE_CONNECTING)
            )
        }
        val r = JSONObject().put("enceintes", tab)
        verrouOk?.let { r.put("verrou", it) }
        return r
    }

    private var contexte: Context? = null

    private fun memoriser(mac: String) {
        contexte?.getSharedPreferences("enceinte", Context.MODE_PRIVATE)?.edit()?.putString("choix", mac)?.apply()
    }

    companion object {
        /** Choix mémorisé : adresse de l'enceinte, "aucune", ou null si jamais choisi. */
        fun choix(ctx: Context): String? =
            ctx.getSharedPreferences("enceinte", Context.MODE_PRIVATE).getString("choix", null)

        const val ACTION_CONNECTER = "fr.nomacast.CONNECTER"
        private const val TAG = "AssistantFireStick"
    }
}
