package app.stayhard;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/** Lo que sobrevive a cerrar la app: las últimas reglas, por dónde iba el envío y las notas sin mandar. */
final class Memory {
    private final SharedPreferences store;

    Memory(Context context) {
        store = context.getSharedPreferences("stayhard", Context.MODE_PRIVATE);
    }

    long since(long now) {
        long since = store.getLong("since", 0);
        return since > 0 && since < now ? since : now;
    }

    void saveSince(long since) {
        store.edit().putLong("since", since).apply();
    }

    void saveRules(String json, long asOf, long since) {
        store.edit().putString("rules", json).putLong("asOf", asOf).putLong("since", since).remove("today").apply();
    }

    /** Las tareas de hoy después de lo que has cambiado sin el ordenador. */
    void saveToday(String json) {
        store.edit().putString("today", json).apply();
    }

    /** Las últimas reglas que mandó el ordenador, o null si nunca ha contestado. */
    Rules rules() {
        try {
            return store.contains("rules") ? parse(new JSONObject(store.getString("rules", "")), store.getLong("asOf", 0)) : null;
        } catch (JSONException e) {
            return null;
        }
    }

    long asOf() {
        return store.getLong("asOf", 0);
    }

    private JSONObject today() throws JSONException {
        if (store.contains("today")) return new JSONObject(store.getString("today", "{}"));
        return new JSONObject(store.getString("rules", "{}")).getJSONObject("today");
    }

    /** Las tareas de hoy y de los próximos días, en su orden; null si el ordenador aún no las ha mandado. */
    List<Agenda.Task> tasks() {
        try {
            List<Agenda.Task> out = new ArrayList<>();
            JSONArray all = today().getJSONArray("tasks");
            for (int i = 0; i < all.length(); i++) {
                JSONObject raw = all.getJSONObject(i);
                Agenda.Task t = new Agenda.Task();
                t.title = raw.getString("title");
                t.project = raw.getString("project");
                t.day = raw.isNull("day") ? null : LocalDate.parse(raw.getString("day"));
                t.only = raw.getBoolean("only");
                t.at = raw.isNull("at") ? null : LocalDateTime.parse(raw.getString("at"));
                t.minutes = raw.getInt("minutes");
                t.guessed = raw.getBoolean("guessed");
                out.add(t);
            }
            return out;
        } catch (JSONException | DateTimeException e) {
            return null;
        }
    }

    /** Cuántas has hecho hoy, que se sepa. */
    int done(LocalDate day) {
        try {
            return today().getString("day").equals(day.toString()) ? today().getInt("done") : 0;
        } catch (JSONException e) {
            return 0;
        }
    }

    List<String> phrases() {
        List<String> out = new ArrayList<>();
        try {
            JSONArray all = new JSONObject(store.getString("rules", "{}")).getJSONArray("phrases");
            for (int i = 0; i < all.length(); i++) out.add(all.getString(i));
        } catch (JSONException e) {
            out.add("Nadie va a venir a salvarte. Ponte a trabajar.");
        }
        return out;
    }

    /** La respuesta del ordenador (`_rules` en focus/phone.py). `asOf`: hasta dónde llegaba lo que se le mandó. */
    static Rules parse(JSONObject json, long asOf) throws JSONException {
        Rules r = new Rules();
        r.asOf = asOf;
        long skew = Math.round(json.getDouble("now") * 1000) - asOf;
        r.skew = Math.abs(skew) > 60_000 ? skew : 0; // menos que eso es lo que tarda en contestar
        JSONObject apps = json.getJSONObject("apps"), forbidden = json.getJSONObject("forbidden"), b = json.getJSONObject("budget");
        for (Iterator<String> it = apps.keys(); it.hasNext(); ) {
            String app = it.next();
            r.apps.put(app, apps.getString(app));
        }
        for (Iterator<String> it = forbidden.keys(); it.hasNext(); ) {
            String app = it.next();
            r.forbidden.put(app, forbidden.getString(app));
        }
        JSONObject profiles = json.optJSONObject("profiles");
        if (profiles != null) {
            for (Iterator<String> it = profiles.keys(); it.hasNext(); ) {
                String name = it.next();
                JSONObject raw = profiles.getJSONObject(name);
                Rules.Profile p = new Rules.Profile();
                strings(raw.getJSONArray("apps"), p.apps);
                strings(raw.getJSONArray("categories"), p.categories);
                p.onlyProductive = raw.getBoolean("only_productive");
                r.profiles.put(name, p);
            }
        }
        JSONArray windows = json.getJSONArray("windows");
        for (int i = 0; i < windows.length(); i++) {
            JSONObject raw = windows.getJSONObject(i);
            Rules.Window w = new Rules.Window();
            w.label = raw.getString("label");
            w.start = ms(raw, "start");
            w.end = ms(raw, "end");
            w.profile = r.profiles.get(raw.optString("profile"));
            strings(raw.optJSONArray("apps"), w.apps);
            r.windows.add(w);
        }
        strings(json.optJSONArray("unruled"), r.unruled);
        r.used = ms(b, "used_s");
        r.productive = ms(b, "productive_s");
        r.daily = ms(b, "daily_s");
        r.earnEvery = ms(b, "earn_every_s");
        r.maxEarned = ms(b, "max_earned_s");
        r.dayEnds = ms(b, "ends");
        r.blockWhenSpent = b.getBoolean("block");
        return r;
    }

    private static void strings(JSONArray from, Set<String> to) throws JSONException {
        for (int i = 0; from != null && i < from.length(); i++) to.add(from.getString(i));
    }

    /** Lo que has hecho aquí y el ordenador aún no sabe: tu sesión, en vez de la que él conocía, y tus etiquetas. */
    static void alone(Rules r, Local local) throws JSONException {
        r.labels.clear();
        JSONArray posts = local.posts(), sessions = local.sessions();
        for (int i = 0; i < posts.length(); i++) {
            JSONObject post = posts.getJSONObject(i), apps = post.getJSONObject("apps");
            for (Iterator<String> it = apps.keys(); it.hasNext(); ) {
                String app = it.next();
                r.labels.add(new Rules.Label(ms(post, "at") - r.skew, app, apps.getString(app)));
            }
        }
        if (sessions.length() == 0) return;
        r.windows.removeIf(w -> w.label.startsWith(Rules.SESSION));
        for (int i = 0; i < sessions.length(); i++) {
            JSONObject raw = sessions.getJSONObject(i).optJSONObject("window");
            if (raw == null) continue;
            Rules.Window w = new Rules.Window();
            w.label = raw.getString("label");
            w.start = ms(raw, "start");
            w.end = ms(raw, "end");
            w.profile = r.profiles.get(raw.getString("profile"));
            r.windows.add(0, w);
        }
    }

    private static long ms(JSONObject json, String key) throws JSONException {
        return Math.round(json.getDouble(key) * 1000);
    }

    /** Las primeras que esperan: de cien en cien, que es lo que admite de una vez el ordenador. */
    JSONArray notesToSend() {
        JSONArray all = notes(), out = new JSONArray();
        for (int i = 0; i < all.length() && i < 100; i++) out.put(all.opt(i));
        return out;
    }

    // -- notas apuntadas, hasta que el ordenador diga que las tiene ---------------------------
    synchronized JSONArray notes() {
        try {
            return new JSONArray(store.getString("notes", "[]"));
        } catch (JSONException e) {
            return new JSONArray();
        }
    }

    /** Guardada en el móvil antes de volver (commit): si luego se apaga, no se pierde. */
    synchronized boolean addNote(String text) {
        try {
            JSONArray notes = notes();
            notes.put(new JSONObject().put("id", "movil-" + UUID.randomUUID()).put("text", text).put("at", System.currentTimeMillis() / 1000.0));
            return store.edit().putString("notes", notes.toString()).commit();
        } catch (JSONException e) {
            return false;
        }
    }

    synchronized void dropNotes(Set<String> ids) {
        if (ids.isEmpty()) return;
        JSONArray left = new JSONArray(), notes = notes();
        for (int i = 0; i < notes.length(); i++) if (!ids.contains(notes.optJSONObject(i).optString("id"))) left.put(notes.opt(i));
        store.edit().putString("notes", left.toString()).apply();
    }

    boolean flag(String name) {
        return store.getBoolean(name, false);
    }

    void setFlag(String name) {
        store.edit().putBoolean(name, true).apply();
    }
}
