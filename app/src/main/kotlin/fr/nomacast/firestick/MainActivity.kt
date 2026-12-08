package fr.nomacast.firestick

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Color
import android.os.Bundle
import android.text.InputType
import android.view.KeyEvent
import android.view.WindowInsets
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
 */
class MainActivity : Activity() {

    private lateinit var web: WebView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.BLACK
        window.navigationBarColor = Color.BLACK

        web = WebView(this).apply {
            setBackgroundColor(Color.BLACK)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = object : WebViewClient() {
                override fun onReceivedError(v: WebView, req: WebResourceRequest, err: WebResourceError) {
                    if (req.isForMainFrame) {
                        Toast.makeText(this@MainActivity, "NAS injoignable (Tailscale actif ?)", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }
        // Android 15 affiche l'appli bord à bord : on décale la page sous la barre d'état et au-dessus de la barre de navigation
        web.setOnApplyWindowInsetsListener { v, insets ->
            val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            insets
        }
        setContentView(web)

        val url = Config.url(this)
        if (url == null) demanderAdresse() else web.loadUrl(url)
    }

    private fun demanderAdresse() {
        val champ = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            hint = "http://100.67.8.41:8110/?j=…"
            setText(Config.url(this@MainActivity) ?: "")
        }
        AlertDialog.Builder(this)
            .setTitle("Adresse de la télécommande")
            .setMessage("Colle l'adresse complète avec le jeton.")
            .setView(champ)
            .setCancelable(Config.url(this) != null)
            .setPositiveButton("OK") { _, _ ->
                val url = champ.text.toString().trim()
                if (url.isEmpty()) {
                    demanderAdresse()
                } else {
                    Config.enregistrer(this, url)
                    web.loadUrl(url)
                }
            }
            .show()
    }

    private fun envoyer(touche: String) {
        web.evaluateJavascript("typeof touche==='function'&&touche('$touche')", null)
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
            finish()
            return true
        }
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) return true
        return super.onKeyUp(keyCode, event)
    }
}
