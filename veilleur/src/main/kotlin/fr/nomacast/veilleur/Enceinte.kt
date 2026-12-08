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
        // Déconnecte les autres enceintes
        for (d in a2dp.connectedDevices) {
            if (d.address != mac) appel(a2dp, "disconnect", d)
        }
        if (mac != "aucune") {
            val cible = bt.getRemoteDevice(mac)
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

    /** connect()/disconnect() de BluetoothA2dp sont masquées : appel par réflexion. */
    private fun appel(a2dp: BluetoothA2dp, methode: String, d: BluetoothDevice): Boolean {
        val m = BluetoothA2dp::class.java.getMethod(methode, BluetoothDevice::class.java)
        val ok = m.invoke(a2dp, d) as Boolean
        Log.i(TAG, "$methode(${d.address}) = $ok")
        return ok
    }

    private fun liste(bt: BluetoothAdapter, a2dp: BluetoothA2dp): JSONObject {
        val tab = JSONArray()
        for (d in bt.bondedDevices) {
            val audio = d.bluetoothClass?.majorDeviceClass == BluetoothClass.Device.Major.AUDIO_VIDEO ||
                d.uuids?.any { it.toString().startsWith("0000110b", ignoreCase = true) } == true
            if (!audio) continue
            val etat = a2dp.getConnectionState(d)
            tab.put(
                JSONObject()
                    .put("nom", d.name ?: d.address)
                    .put("mac", d.address)
                    .put("connectee", etat == BluetoothProfile.STATE_CONNECTED)
                    .put("connexion", etat == BluetoothProfile.STATE_CONNECTING)
            )
        }
        return JSONObject().put("enceintes", tab)
    }

    companion object {
        const val ACTION_CONNECTER = "fr.nomacast.CONNECTER"
        private const val TAG = "AssistantFireStick"
    }
}
