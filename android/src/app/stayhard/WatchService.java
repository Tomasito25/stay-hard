package app.stayhard;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.AlarmClock;
import android.provider.Settings;
import android.telecom.TelecomManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * El vigilante del móvil: mira cada segundo qué app tienes delante (con la pantalla encendida),
 * bloquea lo que toque y cada 20 segundos se pone de acuerdo con el ordenador.
 *
 * Todo lo suyo pasa en un solo hilo (`hand`): ni la red ni la pantalla tocan sus datos.
 */
public final class WatchService extends Service {
    private static final String TAG = "StayHard", CHANNEL = "vigilante";
    private static final long TICK = 1000, SYNC = 20_000, RELOAD_APPS = 60_000, FRESH = 45_000;
    /** Nunca se bloquean ni se cuentan: con ellas se arregla el móvil, se llama o se conecta con el ordenador. */
    private static final String[] ALWAYS_FREE = {
        "com.tailscale.ipn", "com.android.systemui", "com.android.settings", "com.miui.securitycenter", "com.android.emergency",
        "com.google.android.packageinstaller", "com.android.packageinstaller", "com.miui.packageinstaller",
        "com.google.android.permissioncontroller", "com.android.permissioncontroller",
    };

    static volatile WatchService running;
    /** Lo que enseña la pantalla sin conexión. */
    volatile String headline = "", detail = "";
    volatile boolean linked;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService net = Executors.newSingleThreadExecutor();
    private final Usage usage = new Usage();
    private final Runnable again = this::tick;
    private final Map<String, String> apps = new TreeMap<>(); // paquete → nombre, de las que cuentan
    private final Set<String> homes = new HashSet<>();
    private HandlerThread thread;
    private Handler hand;
    Memory memory;
    Local local;
    private Rules rules;
    private BlockScreen screen;
    private long readFrom, lastSync, lastApps, lastHome, topAt, answeredAt;
    private String top = "", shownFor = "", noticed = "";
    private boolean syncing;

    static void start(Context context) {
        try {
            context.startForegroundService(new Intent(context, WatchService.class));
            ReviveJob.schedule(context);
        } catch (RuntimeException e) { // Android no deja abrirlo ahora: lo reintenta ReviveJob
            Log.w(TAG, "No se puede vigilar todavía", e);
        }
    }

    private final BroadcastReceiver screenChanges = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            hand.post(() -> {
                lastSync = 0; // al encender, reglas frescas; al apagar, que el ordenador se quede con todo
                tick();
            });
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationChannel channel = new NotificationChannel(CHANNEL, "Vigilancia", NotificationManager.IMPORTANCE_LOW);
        channel.setShowBadge(false);
        getSystemService(NotificationManager.class).createNotificationChannel(channel);
        Notification first = notification("Stay Hard", "Vigilando");
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, first, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, first);
        memory = new Memory(this);
        local = new Local(this);
        rules = memory.rules();
        alone();
        long now = System.currentTimeMillis();
        readFrom = memory.since(now);
        memory.saveSince(readFrom);
        screen = new BlockScreen(this);
        thread = new HandlerThread("vigilante");
        thread.start();
        hand = new Handler(thread.getLooper());
        IntentFilter filter = new IntentFilter(Intent.ACTION_SCREEN_ON);
        filter.addAction(Intent.ACTION_SCREEN_OFF);
        registerReceiver(screenChanges, filter);
        running = this;
        hand.post(this::tick);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = null;
        unregisterReceiver(screenChanges);
        thread.quitSafely();
        net.shutdown();
        screen.hide();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    /** Sincronizar ya (se acaba de apuntar algo, se vuelve a abrir la app…). */
    void hurry() {
        hand.post(() -> {
            lastSync = 0;
            tick();
        });
    }

    // -- el panel, que pregunta desde otro hilo (Bridge) ----------------------------------------------
    <T> T ask(Callable<T> job) throws InterruptedException, ExecutionException, TimeoutException {
        FutureTask<T> task = new FutureTask<>(job);
        hand.post(task);
        return task.get(5, TimeUnit.SECONDS);
    }

    String link() {
        // Con algo tuyo sin mandar, lo que sabe el ordenador aún no es lo último: contesta el móvil.
        if (linked && local.clean() && Math.abs(System.currentTimeMillis() - answeredAt) < FRESH) return "si";
        return syncing ? "probando" : "no";
    }

    /** Guardado en el diario: las reglas lo tienen en cuenta ya, y se intenta mandar. */
    boolean saved(boolean ok) {
        if (ok) {
            alone();
            hurry();
        }
        return ok;
    }

    private void alone() {
        try {
            if (rules != null) Memory.alone(rules, local);
        } catch (JSONException e) {
            Log.e(TAG, "No entiendo el diario", e);
        }
    }

    /** Todo lo que el panel necesita para contestarse solo. Las horas, en segundos y con el reloj del ordenador. */
    String look(String held) throws JSONException {
        if (rules == null || !local.ready()) return "";
        long now = System.currentTimeMillis();
        List<Usage.Span> spans = usage.spans(now);
        Rules.Leisure leisure = rules.leisure(now, spans);
        JSONArray use = new JSONArray(), windows = new JSONArray();
        for (Rules.Piece p : rules.pieces(0, now, spans)) use.put(new JSONArray().put((p.start + rules.skew) / 1000.0).put((p.end + rules.skew) / 1000.0).put(p.app).put(p.what == null ? "neutral" : p.what));
        for (Rules.Window w : rules.windows) windows.put(new JSONObject().put("label", w.label).put("start", w.start / 1000.0).put("end", w.end / 1000.0));
        JSONObject names = new JSONObject(), what = new JSONObject();
        for (Map.Entry<String, String> a : apps.entrySet()) names.put(a.getKey(), a.getValue());
        for (String app : rules.apps.keySet()) what.put(app, rules.what(app, now));
        return local.look(held, new JSONObject().put("skew", rules.skew / 1000.0)
            .put("docs", local.docs()).put("sessions", local.sessions()).put("posts", local.posts())
            .put("use", use).put("windows", windows).put("apps", names).put("what", what).put("unruled", new JSONArray(rules.unruled))
            .put("budget", new JSONObject().put("used_s", leisure.used / 1000.0).put("productive_s", leisure.worked / 1000.0)
                .put("daily_s", rules.daily / 1000.0).put("earn_every_s", rules.earnEvery / 1000.0).put("max_earned_s", rules.maxEarned / 1000.0)));
    }

    // -- cada segundo --------------------------------------------------------------------------
    private void tick() {
        hand.removeCallbacks(again);
        long now = System.currentTimeMillis();
        boolean on = getSystemService(PowerManager.class).isInteractive();
        try {
            if (Math.abs(now - lastApps) > RELOAD_APPS) loadApps(now);
            read(now);
            if (on) enforce(now);
            if (!syncing && Math.abs(now - lastSync) > SYNC) sync(now);
            tell(now);
        } catch (RuntimeException e) { // un fallo suelto no puede dejar el móvil sin vigilar
            Log.e(TAG, "Fallo vigilando", e);
        }
        if (on) hand.postDelayed(again, TICK);
    }

    private void loadApps(long now) {
        PackageManager pm = getPackageManager();
        lastApps = now;
        homes.clear();
        for (ResolveInfo r : pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), 0)) homes.add(r.activityInfo.packageName);
        Set<String> free = new HashSet<>(homes);
        free.addAll(List.of(ALWAYS_FREE));
        free.add(getPackageName());
        for (String action : new String[] {AlarmClock.ACTION_SHOW_ALARMS, Intent.ACTION_DIAL, Settings.ACTION_SETTINGS}) {
            for (ResolveInfo r : pm.queryIntentActivities(new Intent(action), 0)) free.add(r.activityInfo.packageName);
        }
        String dialer = getSystemService(TelecomManager.class).getDefaultDialerPackage();
        if (dialer != null) free.add(dialer);
        Map<String, String> found = new TreeMap<>();
        for (ResolveInfo r : pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)) {
            String app = r.activityInfo.packageName;
            if (!free.contains(app)) found.putIfAbsent(app, r.activityInfo.applicationInfo.loadLabel(pm).toString());
        }
        apps.clear();
        apps.putAll(found);
    }

    private void read(long now) {
        if (!Permits.usage(this)) return;
        // Se relee un poco de lo ya leído: hay sucesos que llegan con retraso. Los repetidos no cuentan.
        UsageEvents events = getSystemService(UsageStatsManager.class).queryEvents(Math.min(readFrom, now - 5000), now + 1000);
        if (events == null) return;
        if (topAt > now + 2000) topAt = 0; // han atrasado el reloj
        UsageEvents.Event e = new UsageEvents.Event();
        while (events.hasNextEvent()) {
            events.getNextEvent(e);
            int type = e.getEventType();
            String app = e.getPackageName();
            if (type == Usage.RESUMED && e.getTimeStamp() >= topAt) {
                top = app;
                topAt = e.getTimeStamp();
            }
            boolean whole = type == Usage.SCREEN_OFF || type == Usage.SHUTDOWN || type == Usage.STARTUP;
            if (whole || apps.containsKey(app)) usage.feed(type, app, String.valueOf(e.getClassName()), e.getTimeStamp());
        }
        readFrom = now;
    }

    // -- bloquear ----------------------------------------------------------------------------------
    private void enforce(long now) {
        if (rules == null) return;
        // Ya estás en el inicio: si a esta app se le olvidó decir que se iba, no se te echa otra vez.
        if (!shownFor.isEmpty() && topAt > lastHome && homes.contains(top)) usage.gone(shownFor, topAt);
        List<Usage.Span> spans = usage.spans(now);
        for (String app : usage.front()) {
            Rules.Block block = rules.decide(app, now, spans);
            if (block == null) continue;
            if (Math.abs(now - lastHome) < 2000) return; // Android tarda un poco en quitarla
            lastHome = now;
            Rules.Leisure leisure = rules.leisure(now, spans);
            List<String> phrases = memory.phrases();
            String name = apps.get(app), phrase = phrases.get((int) (Math.random() * phrases.size()));
            Log.i(TAG, "Bloqueada " + app + ": " + block.reason);
            shownFor = app;
            main.post(() -> {
                screen.show(name, block, leisure, phrase);
                goHome();
            });
            return;
        }
        // Con otra app de verdad delante (una llamada, por ejemplo) la pantalla de bloqueo sobra.
        if (!shownFor.isEmpty() && topAt > lastHome && !homes.contains(top) && !top.equals(shownFor)) {
            shownFor = "";
            main.post(screen::hide);
        }
    }

    private void goHome() {
        try {
            startActivity(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (RuntimeException e) { // da igual: la pantalla de bloqueo ya la tapa
            Log.w(TAG, "No se puede volver al inicio", e);
        }
    }

    // -- el ordenador --------------------------------------------------------------------------------
    private void sync(long now) {
        lastSync = now;
        JSONObject body = new JSONObject();
        try {
            JSONArray names = new JSONArray(), used = new JSONArray(), lost = new JSONArray();
            for (Map.Entry<String, String> a : apps.entrySet()) names.put(new JSONArray().put(a.getKey()).put(a.getValue()));
            // Tras días sin el ordenador, solo lo que aún le sirve (DAYS_BACK en focus/phone.py).
            for (Usage.Span s : usage.spans(now)) if (s.end > now - 7 * Rules.DAY) used.put(new JSONArray().put(s.start / 1000.0).put(s.end / 1000.0).put(s.app));
            if (!Permits.usage(this)) lost.put("usage");
            if (!Permits.overlay(this)) lost.put("overlay");
            body.put("now", now / 1000.0).put("name", Build.MODEL).put("apps", names).put("usage", used).put("notes", memory.notesToSend()).put("lost", lost);
            local.ask(body, (now + (rules == null ? 0 : rules.skew)) / 1000.0);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        String sent = local.diary();
        syncing = true;
        net.execute(() -> {
            JSONObject answer = null;
            try {
                answer = Link.sync(body);
            } catch (Exception e) { // sin red, sin Tailscale, ordenador apagado…
                Log.i(TAG, "Sin el ordenador: " + e.getMessage());
            }
            JSONObject got = answer;
            hand.post(() -> synced(now, got, sent));
            Panel panel = Panel.get(this);
            String latest = got == null ? "" : got.optString("panel");
            if (latest.isEmpty() || latest.equals(panel.stamp())) return;
            try {
                panel.save(Link.panel(), latest);
            } catch (IOException e) {
                Log.i(TAG, "El panel nuevo, otra vez será: " + e.getMessage());
            }
        });
    }

    private void synced(long asOf, JSONObject answer, String sent) {
        syncing = false;
        linked = false;
        if (answer != null) {
            try {
                Rules fresh = Memory.parse(answer, asOf);
                // Un ordenador de antes de la 1.5.0 no manda copia: se sigue como entonces.
                if (answer.has("copy") && local.answered(answer, sent) && !local.clean()) lastSync = 0; // has tocado algo mientras
                rules = fresh;
                alone();
                for (String key : new String[] {"copy", "tasks", "said"}) answer.remove(key);
                memory.saveRules(answer.toString(), asOf, usage.sent(asOf));
                answeredAt = System.currentTimeMillis();
                Set<String> kept = new HashSet<>();
                JSONArray notes = answer.getJSONArray("notes");
                for (int i = 0; i < notes.length(); i++) kept.add(notes.getString(i));
                memory.dropNotes(kept);
                linked = true;
            } catch (JSONException e) {
                Log.w(TAG, "No entiendo al ordenador", e);
            }
        }
        Widgets.refresh(this, false); // también sin él: las horas corren igual
        tick();
    }

    // -- decirlo ---------------------------------------------------------------------------------------
    private void tell(long now) {
        if (!Permits.enough(this)) {
            headline = "No puedo bloquear nada";
            detail = "Falta un permiso: toca aquí para darlo.";
        } else if (rules == null) {
            headline = "Esperando al ordenador";
            detail = "La primera vez tiene que estar encendido y Tailscale conectado en los dos.";
        } else {
            long left = rules.leisure(now, usage.spans(now)).left();
            headline = left >= 60_000 ? "Te quedan " + Rules.minutes(left) + " de ocio" : left > 0 ? "Te queda menos de 1 min de ocio" : "Sin ocio";
            Rules.Window w = rules.active(now);
            detail = w != null ? "Bloquea " + w.label + " hasta las " + Rules.clock(w.end - rules.skew) + "."
                : linked ? "Al día con el ordenador." : "Sin el ordenador: sigo con las reglas de las " + Rules.clock(rules.asOf) + ".";
        }
        if (noticed.equals(headline + detail)) return;
        noticed = headline + detail;
        getSystemService(NotificationManager.class).notify(1, notification(headline, detail));
    }

    private Notification notification(String title, String text) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.barra).setColor(0xffe10600)
            .setContentTitle(title).setContentText(text).setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false);
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return b.build();
    }
}
