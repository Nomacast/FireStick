package fr.nomacast.firestick

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.KeyEvent
import android.webkit.JavascriptInterface
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.Toast

/**
 * Télécommande Fire Stick : page servie par le NAS (telecommande-tv.py) en plein écran.
 * - Boutons de volume du téléphone → volume du Fire Stick.
 * - Appui long sur Retour → changer l'adresse.
 * - Bouton « Caster » de la page → capture écran + son du téléphone (RTSP) et lecture dans VLC sur le Fire Stick.
 */
class MainActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var web: WebView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.BLACK
        window.navigationBarColor = Color.BLACK
        prefs = getSharedPreferences("config", MODE_PRIVATE)

        web = WebView(this).apply {
            setBackgroundColor(Color.BLACK)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            addJavascriptInterface(Pont(), "FireApp")
            webViewClient = object : WebViewClient() {
                override fun onReceivedError(v: WebView, req: WebResourceRequest, err: WebResourceError) {
                    if (req.isForMainFrame) {
                        Toast.makeText(this@MainActivity, "NAS injoignable (Tailscale actif ?)", Toast.LENGTH_LONG).show()
                    }
                }

                override fun onPageFinished(view: WebView, url: String) {
                    majEtatCast()
                }
            }
        }
        setContentView(web)

        val url = prefs.getString(CLE_URL, null)
        if (url == null) demanderAdresse() else web.loadUrl(url)
    }

    override fun onResume() {
        super.onResume()
        majEtatCast()
    }

    // ---------- Pont JavaScript ----------

    inner class Pont {
        @JavascriptInterface
        fun caster() = runOnUiThread { basculerCast() }

        @JavascriptInterface
        fun enCast(): Boolean = CastService.actif
    }

    private fun majEtatCast() {
        if (::web.isInitialized) {
            web.evaluateJavascript("window.etatCast && etatCast(${CastService.actif})", null)
        }
    }

    // ---------- Cast ----------

    private fun basculerCast() {
        if (CastService.actif) {
            startService(Intent(this, CastService::class.java).setAction(CastService.ACTION_STOP))
            web.postDelayed({ majEtatCast() }, 500)
            return
        }
        val manquantes = listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)
            .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (manquantes.isNotEmpty()) {
            requestPermissions(manquantes.toTypedArray(), REQ_PERMS)
        } else {
            lancerCapture()
        }
    }

    private fun lancerCapture() {
        val mpm = getSystemService(MediaProjectionManager::class.java)
        @Suppress("DEPRECATION")
        startActivityForResult(mpm.createScreenCaptureIntent(), REQ_CAPTURE)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        if (requestCode != REQ_PERMS) return
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            lancerCapture()
        } else {
            Toast.makeText(this, "Autorise l'audio pour caster le son", Toast.LENGTH_LONG).show()
        }
    }

    @Deprecated("API Activity")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != REQ_CAPTURE) return
        if (resultCode != RESULT_OK || data == null) {
            Toast.makeText(this, "Cast annulé", Toast.LENGTH_SHORT).show()
            return
        }
        val (base, jeton) = baseEtJeton() ?: run {
            Toast.makeText(this, "Adresse de la télécommande invalide", Toast.LENGTH_LONG).show()
            return
        }
        val i = Intent(this, CastService::class.java)
            .setAction(CastService.ACTION_START)
            .putExtra(CastService.EXTRA_CODE, resultCode)
            .putExtra(CastService.EXTRA_DATA, data)
            .putExtra(CastService.EXTRA_BASE, base)
            .putExtra(CastService.EXTRA_JETON, jeton)
        startForegroundService(i)
        web.postDelayed({ majEtatCast() }, 1500)
    }

    /** http://100.67.8.41:8110/?j=xxx → ("http://100.67.8.41:8110", "xxx") */
    private fun baseEtJeton(): Pair<String, String>? {
        val u = Uri.parse(prefs.getString(CLE_URL, "") ?: return null)
        val jeton = u.getQueryParameter("j") ?: return null
        val host = u.host ?: return null
        val port = if (u.port > 0) ":${u.port}" else ""
        return Pair("${u.scheme}://$host$port", jeton)
    }

    // ---------- Adresse ----------

    private fun demanderAdresse() {
        val champ = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            hint = "http://100.67.8.41:8110/?j=…"
            setText(prefs.getString(CLE_URL, ""))
        }
        AlertDialog.Builder(this)
            .setTitle("Adresse de la télécommande")
            .setMessage("Colle l'adresse complète avec le jeton.")
            .setView(champ)
            .setCancelable(prefs.contains(CLE_URL))
            .setPositiveButton("OK") { _, _ ->
                val url = champ.text.toString().trim()
                if (url.isEmpty()) {
                    demanderAdresse()
                } else {
                    prefs.edit().putString(CLE_URL, url).apply()
                    web.loadUrl(url)
                }
            }
            .show()
    }

    // ---------- Touches physiques ----------

    private fun envoyer(touche: String) {
        web.evaluateJavascript("typeof post==='function'&&post('/touche/$touche')", null)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        when (keyCode) {
            KeyEvent.KEYCODE_VOLUME_UP -> { envoyer("volplus"); return true }
            KeyEvent.KEYCODE_VOLUME_DOWN -> { envoyer("volmoins"); return true }
            KeyEvent.KEYCODE_BACK -> { event.startTracking(); return true }
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onKeyLongPress(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            demanderAdresse()
            return true
        }
        return super.onKeyLongPress(keyCode, event)
    }

    override fun onKeyUp(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK && event.isTracking && !event.isCanceled) {
            moveTaskToBack(true)  // garde le cast actif en arrière-plan
            return true
        }
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) return true
        return super.onKeyUp(keyCode, event)
    }

    companion object {
        private const val CLE_URL = "url"
        private const val REQ_PERMS = 1
        private const val REQ_CAPTURE = 2
    }
}
