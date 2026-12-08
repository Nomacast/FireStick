package fr.nomacast.firestick

import android.content.Context
import android.net.Uri
import java.net.HttpURLConnection
import java.net.URL

/** Adresse de la télécommande (avec jeton) et appels au serveur du NAS. */
object Config {
    private const val PREFS = "config"
    private const val CLE_URL = "url"

    fun url(ctx: Context): String? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(CLE_URL, null)

    fun enregistrer(ctx: Context, url: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(CLE_URL, url).apply()
    }

    /** POST vers le serveur (ex. "/power"). Renvoie le code HTTP, ou -1. À appeler hors du thread principal. */
    fun post(ctx: Context, chemin: String): Int = try {
        val u = Uri.parse(url(ctx) ?: return -1)
        val jeton = u.getQueryParameter("j") ?: return -1
        val port = if (u.port > 0) ":${u.port}" else ""
        val c = URL("${u.scheme}://${u.host}$port$chemin").openConnection() as HttpURLConnection
        c.requestMethod = "POST"
        c.connectTimeout = 5000
        c.readTimeout = 15000
        c.doOutput = true
        c.setRequestProperty("X-Jeton", jeton)
        c.outputStream.use { it.write(ByteArray(0)) }
        c.responseCode.also { c.disconnect() }
    } catch (e: Exception) {
        -1
    }
}
