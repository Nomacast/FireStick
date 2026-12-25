import android.app.ActivityThread;
import android.content.Context;
import android.content.ContextWrapper;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Looper;

/**
 * Petit programme lancé par ADB (app_process) sur le Fire Stick : durée de la vidéo en cours, ou saut à une position.
 *   CLASSPATH=/data/local/tmp/lecture.dex app_process / Lecture <paquet> [position en ms]
 * Affiche « DUREE=<ms> » ou « ERREUR=… ». Compilé par construire.sh, embarqué dans telecommande-tv.py.
 */
public class Lecture {
    public static void main(String[] args) {
        String r;
        try {
            r = faire(args);
        } catch (Throwable e) {
            r = "ERREUR=" + e;
        }
        System.out.println(r);
        System.out.flush();
        System.exit(0);
    }

    private static String faire(String[] args) {
        Looper.prepareMainLooper();
        Context ctx = new ContextWrapper(ActivityThread.systemMain().getSystemContext()) {
            @Override public String getPackageName() { return "com.android.shell"; }
            @Override public String getOpPackageName() { return "com.android.shell"; }
        };
        MediaSessionManager m = (MediaSessionManager) ctx.getSystemService(Context.MEDIA_SESSION_SERVICE);
        MediaController choix = null;
        for (MediaController c : m.getActiveSessions(null)) {
            if (!args[0].equals(c.getPackageName())) continue;
            PlaybackState e = c.getPlaybackState();
            if (choix == null || (e != null && e.getState() == PlaybackState.STATE_PLAYING)) choix = c;
        }
        if (choix == null) return "ERREUR=aucune lecture";
        if (args.length > 1) {
            // Contexte « shell » : le nom de paquet envoyé doit correspondre à l'appelant
            new MediaController(ctx, choix.getSessionToken()).getTransportControls().seekTo(Long.parseLong(args[1]));
        }
        MediaMetadata d = choix.getMetadata();
        return "DUREE=" + (d == null ? 0 : d.getLong(MediaMetadata.METADATA_KEY_DURATION));
    }
}
