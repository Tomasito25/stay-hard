package app.stayhard;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputFilter;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * Lo que se ve al abrir la app: los permisos la primera vez y tu panel de siempre, que está guardado
 * aquí y se abre haya o no ordenador. Hasta que él conteste por primera vez, un sitio donde apuntar.
 */
public final class MainActivity extends Activity {
    private final Handler hand = new Handler(Looper.getMainLooper());
    private Memory memory;
    private FrameLayout root;
    private WebView web;
    private View offline, permits;
    private TextView headline, detail, waiting;
    private boolean failed; // la página que se estaba cargando no llegó
    private String shown = ""; // qué panel se está viendo

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        memory = new Memory(this);
        root = new FrameLayout(this);
        root.setBackgroundColor(Look.BACK);
        setContentView(root);
        WatchService.start(this);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (WatchService.running != null) WatchService.running.hurry();
        if (Permits.enough(this) && memory.flag("ready")) showPanel();
        else showPermits();
        hand.post(refresh);
    }

    /** Se ha tocado un widget con la app ya abierta, quizá en otra pestaña. */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (Widgets.OPEN.equals(intent.getAction()) && web != null) web.evaluateJavascript("location.hash = '#hoy'", null);
    }

    @Override
    protected void onPause() {
        super.onPause();
        hand.removeCallbacks(refresh);
        if (WatchService.running != null) WatchService.running.hurry(); // si acabas de empezar una sesión, que valga ya
        if (web != null) web.onPause();
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }

    @Override
    @SuppressWarnings("deprecation") // el gesto de atrás nuevo exige targetSdk 36 y aquí no aporta nada
    public void onBackPressed() {
        if (web != null && offline == null && permits == null && web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    /** Cada segundo mientras se ve: la pantalla sin conexión al día, y el panel en cuanto vuelva el ordenador. */
    private final Runnable refresh = new Runnable() {
        @Override
        public void run() {
            WatchService watch = WatchService.running;
            if (offline != null && watch != null) {
                headline.setText(watch.headline);
                detail.setText(watch.detail);
                int notes = memory.notes().length();
                waiting.setText(notes == 0 ? "" : notes == 1 ? "1 nota esperando al ordenador." : notes + " notas esperando al ordenador.");
                if (watch.linked) loadPanel();
            }
            hand.postDelayed(this, 1000);
        }
    };

    // -- permisos --------------------------------------------------------------------------------------
    private void showPermits() {
        if (permits != null) root.removeView(permits);
        LinearLayout box = Look.column(this);
        int side = Look.dp(this, 22);
        box.setPadding(side, Look.dp(this, 28), side, Look.dp(this, 28));
        Look.add(box, Look.brand(this, 40), 0);
        Look.add(box, Look.text(this, "Antes de empezar, dale permiso para mirar y para bloquear. Se da una vez.", 17, Look.TEXT, false), 10);

        Uri me = Uri.parse("package:" + getPackageName());
        permit(box, "Ver qué app tienes delante", "Para contar el tiempo. Busca Stay Hard en la lista y actívalo.", Permits.usage(this),
            new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS, me), new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));
        permit(box, "Ponerse encima de otras apps", "Para tapar la que esté bloqueada.", Permits.overlay(this),
            new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, me), new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION));
        if (Build.VERSION.SDK_INT >= 33 && !Permits.enough(this)) {
            Look.add(box, Look.text(this, "¿Sale en gris o «ajuste restringido»? Toca abajo «Ficha de la app», luego ⋮ arriba y «Permitir ajustes restringidos», y vuelve.", 14, Look.DIM, false), 10);
            Look.add(box, Look.button(this, "Ficha de la app", false, () -> open(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, me))), 8);
        }

        Look.add(box, Look.text(this, "Para que Android no la cierre", 20, Look.TEXT, true), 30);
        if (Build.VERSION.SDK_INT >= 33 && !Permits.notices(this)) {
            row(box, "Mostrar notificaciones", "Arriba verás siempre cuánto ocio te queda.", false, () -> requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1));
        } else {
            permit(box, "Mostrar notificaciones", "Arriba verás siempre cuánto ocio te queda.", Permits.notices(this),
                new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
        }
        permit(box, "Batería sin restricciones", "Sin esto, el móvil la apaga al rato.", Permits.battery(this),
            new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, me));
        if ("xiaomi".equalsIgnoreCase(Build.MANUFACTURER)) {
            // Xiaomi no deja preguntar si estos dos están dados: se marca que ya los has abierto.
            manual(box, "autostart", "Inicio automático", "Activa Stay Hard en la lista, para que siga al reiniciar el móvil.",
                new Intent().setComponent(new ComponentName("com.miui.securitycenter", "com.miui.permcenter.autostart.AutoStartManagementActivity")));
            manual(box, "popups", "Ventanas emergentes en segundo plano", "Está en «Otros permisos». Ponlo en permitir, para poder sacarte de la app bloqueada.",
                new Intent("miui.intent.action.APP_PERM_EDITOR").setClassName("com.miui.securitycenter", "com.miui.permcenter.permissions.PermissionsEditorActivity").putExtra("extra_pkgname", getPackageName()));
        }
        if (Permits.enough(this)) {
            Look.add(box, Look.button(this, "Empezar", true, () -> {
                memory.setFlag("ready");
                showPanel();
            }), 30);
        } else {
            Look.add(box, Look.text(this, "Faltan los dos primeros: sin ellos no puede hacer nada.", 15, Look.DIM, false), 30);
        }
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Look.BACK);
        scroll.addView(box);
        permits = scroll;
        root.addView(permits);
    }

    private void permit(LinearLayout box, String name, String why, boolean given, Intent... ways) {
        row(box, name, why, given, () -> open(ways));
    }

    private void manual(LinearLayout box, String flag, String name, String why, Intent way) {
        row(box, name, why, memory.flag(flag), () -> {
            memory.setFlag(flag);
            open(way, new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
        });
    }

    private void row(LinearLayout box, String name, String why, boolean given, Runnable press) {
        LinearLayout card = Look.column(this);
        int pad = Look.dp(this, 16);
        card.setPadding(pad, pad, pad, pad);
        card.setBackgroundColor(Look.PANEL);
        Look.add(card, Look.text(this, (given ? "✓  " : "") + name, 18, given ? Look.DIM : Look.TEXT, true), 0);
        if (!given) {
            Look.add(card, Look.text(this, why, 15, Look.DIM, false), 4);
            Look.add(card, Look.button(this, "Abrir", true, press), 12);
        }
        Look.add(box, card, 14);
    }

    /** Abre el primero de estos ajustes que exista en este móvil. */
    private void open(Intent... ways) {
        for (Intent way : ways) {
            try {
                startActivity(way);
                return;
            } catch (ActivityNotFoundException | SecurityException e) {
                // este móvil no lo tiene ahí: el siguiente
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (permits != null) showPermits();
    }

    // -- el panel ------------------------------------------------------------------------------------------
    private void showPanel() {
        if (permits != null) root.removeView(permits);
        permits = null;
        if (web != null) {
            web.onResume();
            if (!shown.equals(Panel.get(this).stamp())) loadPanel(); // ha llegado uno más nuevo
            return;
        }
        web = new WebView(this);
        web.setBackgroundColor(Look.BACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.setWebChromeClient(new WebChromeClient()); // los «¿seguro?» del panel
        web.addJavascriptInterface(new Bridge(), "StayHardApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri to = request.getUrl();
                boolean mine = (to.getScheme() + "://" + to.getAuthority()).equals(Config.URL) && "GET".equals(request.getMethod());
                return mine && Local.exists(MainActivity.this) ? Panel.get(MainActivity.this).open(to.getPath()) : null;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri to = request.getUrl();
                if ((to.getScheme() + "://" + to.getAuthority()).equals(Config.URL)) return false;
                if ("https".equals(to.getScheme()) || "http".equals(to.getScheme())) open(new Intent(Intent.ACTION_VIEW, to));
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) fail();
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (request.isForMainFrame()) fail();
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!failed) hideOffline();
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail gone) {
                // Falta de memoria: se rehace la pantalla en vez de caer la app entera, y con ella la vigilancia.
                root.removeView(web);
                web.destroy();
                web = null;
                recreate();
                return true;
            }
        });
        root.addView(web);
        loadPanel();
    }

    private void loadPanel() {
        failed = false;
        shown = Panel.get(this).stamp();
        web.loadUrl(Config.URL + "/panel/");
    }

    private void fail() {
        failed = true;
        if (offline != null) return;
        LinearLayout box = Look.column(this);
        int side = Look.dp(this, 22);
        box.setPadding(side, Look.dp(this, 28), side, Look.dp(this, 28));
        box.setGravity(Gravity.CENTER_VERTICAL);
        Look.add(box, Look.brand(this, 40), 0);
        headline = Look.text(this, "", 26, Look.TEXT, true);
        headline.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        Look.add(box, headline, 18);
        detail = Look.text(this, "", 16, Look.DIM, false);
        Look.add(box, detail, 4);
        Look.add(box, Look.text(this, "No llego al ordenador. Mira que esté encendido y que Tailscale esté conectado aquí. El panel vuelve solo.", 16, Look.TEXT, false), 18);

        Look.add(box, Look.text(this, "Apunta algo", 20, Look.TEXT, true), 34);
        EditText note = new EditText(this);
        note.setTextColor(Look.TEXT);
        note.setHintTextColor(Look.DIM);
        note.setHint("Irá a tu bandeja");
        note.setSingleLine(true);
        note.setFilters(new InputFilter[] {new InputFilter.LengthFilter(1000)});
        note.setImeOptions(EditorInfo.IME_ACTION_DONE);
        Runnable save = () -> {
            String text = note.getText().toString().trim();
            if (text.isEmpty() || !memory.addNote(text)) return;
            note.setText("");
            if (WatchService.running != null) WatchService.running.hurry();
        };
        note.setOnEditorActionListener((v, action, event) -> {
            save.run();
            return true;
        });
        Look.add(box, note, 6);
        Look.add(box, Look.button(this, "Apuntar", true, save), 10);
        waiting = Look.text(this, "", 15, Look.DIM, false);
        Look.add(box, waiting, 10);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Look.BACK);
        scroll.setFillViewport(true);
        scroll.addView(box, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        offline = scroll;
        root.addView(offline);
    }

    private void hideOffline() {
        if (offline != null) root.removeView(offline);
        offline = null;
    }
}
