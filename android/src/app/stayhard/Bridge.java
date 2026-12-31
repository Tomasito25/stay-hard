package app.stayhard;

import android.util.Log;
import android.webkit.JavascriptInterface;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeoutException;

/**
 * Lo que el panel (focus/panel/sin-ordenador.js) le pide a la app: `window.StayHardApp`. Es solo para él:
 * el WebView no abre ninguna otra página. Todo se hace en el hilo del vigilante, que es quien tiene los datos.
 */
final class Bridge {
    interface Job<T> {
        T run(WatchService watch) throws JSONException;
    }

    private static <T> T ask(T otherwise, Job<T> job) {
        try {
            for (int i = 0; WatchService.running == null && i < 30; i++) Thread.sleep(100); // recién abierta la app
            WatchService watch = WatchService.running;
            return watch == null ? otherwise : watch.ask(() -> job.run(watch));
        } catch (InterruptedException | ExecutionException | TimeoutException e) {
            Log.e("StayHard", "El panel ha pedido algo que no se ha podido hacer", e);
            return otherwise;
        }
    }

    /** "si": contesta el ordenador; "no": hay que apañarse aquí; "probando": aún no se sabe. */
    @JavascriptInterface
    public String link() {
        return ask("no", WatchService::link);
    }

    /** No ha contestado al panel: que se compruebe ya. */
    @JavascriptInterface
    public void lost() {
        ask(null, watch -> {
            watch.linked = false;
            watch.hurry();
            return null;
        });
    }

    /** Se ha cambiado algo en el ordenador desde aquí: que las reglas y la copia se enteren ya. */
    @JavascriptInterface
    public void hurry() {
        ask(null, watch -> {
            watch.hurry();
            return null;
        });
    }

    @JavascriptInterface
    public String look(String held) {
        return ask("", watch -> watch.look(held));
    }

    @JavascriptInterface
    public boolean saveDocs(String rows) {
        return ask(false, watch -> watch.saved(watch.local.saveDocs(new JSONArray(rows))));
    }

    @JavascriptInterface
    public boolean saveSession(String session) {
        return ask(false, watch -> watch.saved(watch.local.saveSession(new JSONObject(session))));
    }

    @JavascriptInterface
    public boolean savePost(String post) {
        return ask(false, watch -> watch.saved(watch.local.savePost(new JSONObject(post))));
    }

    @JavascriptInterface
    public void today(String tasks) {
        ask(null, watch -> {
            watch.memory.saveToday(tasks);
            Widgets.refresh(watch, true);
            return null;
        });
    }

    /** Lo que ha contado el ordenador al juntar los cambios. Se borra con `read`, cuando ya lo has visto. */
    @JavascriptInterface
    public String said() {
        return ask("[]", watch -> watch.local.said().toString());
    }

    @JavascriptInterface
    public void read() {
        ask(null, watch -> {
            watch.local.read();
            return null;
        });
    }
}
