package fr.nomacast.firestick;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.text.InputType;
import android.view.KeyEvent;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.Toast;

/**
 * Télécommande Fire Stick : affiche la page servie par le NAS (telecommande-tv.py)
 * en plein écran. Les boutons de volume du téléphone règlent le volume du Fire Stick.
 * Appui long sur Retour : changer l'adresse.
 */
public class MainActivity extends Activity {

    private static final String CLE_URL = "url";
    private SharedPreferences prefs;
    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(Color.BLACK);
        getWindow().setNavigationBarColor(Color.BLACK);

        prefs = getSharedPreferences("config", MODE_PRIVATE);

        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    Toast.makeText(MainActivity.this,
                            "NAS injoignable (Tailscale actif ?)", Toast.LENGTH_LONG).show();
                }
            }
        });
        setContentView(web);

        String url = prefs.getString(CLE_URL, null);
        if (url == null) {
            demanderAdresse();
        } else {
            web.loadUrl(url);
        }
    }

    private void demanderAdresse() {
        EditText champ = new EditText(this);
        champ.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        champ.setHint("http://100.67.8.41:8097/?j=…");
        champ.setText(prefs.getString(CLE_URL, ""));
        new AlertDialog.Builder(this)
                .setTitle("Adresse de la télécommande")
                .setMessage("Colle l'adresse complète avec le jeton.")
                .setView(champ)
                .setCancelable(prefs.contains(CLE_URL))
                .setPositiveButton("OK", (d, w) -> {
                    String url = champ.getText().toString().trim();
                    if (url.isEmpty()) {
                        demanderAdresse();
                        return;
                    }
                    prefs.edit().putString(CLE_URL, url).apply();
                    web.loadUrl(url);
                })
                .show();
    }

    private void envoyer(String touche) {
        web.evaluateJavascript("typeof post==='function'&&post('/touche/" + touche + "')", null);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP) {
            envoyer("volplus");
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) {
            envoyer("volmoins");
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            event.startTracking();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyLongPress(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            demanderAdresse();
            return true;
        }
        return super.onKeyLongPress(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && event.isTracking() && !event.isCanceled()) {
            finish();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) {
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }
}
