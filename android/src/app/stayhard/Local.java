package app.stayhard;

import android.content.Context;
import android.util.AtomicFile;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;

/**
 * Lo que hace falta para seguir sin el ordenador, en dos archivos: la última copia que mandó (tus tareas y
 * lo que enseña el panel) y el diario de lo que has cambiado aquí y él todavía no sabe.
 *
 * El diario se escribe en el disco antes de decir que está guardado. De cada tarea se apunta cómo estaba,
 * para que el ordenador distinga lo que cambiaste tú de lo que cambió él (focus/reunite.py).
 *
 * Solo se usa desde el hilo del vigilante (`hand` en WatchService).
 */
final class Local {
    private static final String TAG = "StayHard";
    private final AtomicFile copyFile, diaryFile;
    private JSONObject copy, diary;
    private String copyText = "";
    private long writtenAt; // cuándo se guardó la copia en el disco
    private long version; // cambia con cada copia: el panel no vuelve a pedir la que ya tiene

    Local(Context context) {
        copyFile = new AtomicFile(new File(context.getFilesDir(), "copia.json"));
        diaryFile = new AtomicFile(new File(context.getFilesDir(), "diario.json"));
        copy = read(copyFile);
        copyText = copy.toString();
        version = System.currentTimeMillis();
        diary = read(diaryFile);
        try {
            if (!diary.has("docs")) diary.put("docs", new JSONObject());
            if (!diary.has("sessions")) diary.put("sessions", new JSONObject());
            if (!diary.has("posts")) diary.put("posts", new JSONArray());
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    private static JSONObject read(AtomicFile file) {
        try {
            return new JSONObject(new String(file.readFully(), StandardCharsets.UTF_8));
        } catch (FileNotFoundException e) { // la primera vez
            return new JSONObject();
        } catch (IOException | JSONException e) {
            Log.e(TAG, "No se puede leer " + file.getBaseFile().getName(), e);
            return new JSONObject();
        }
    }

    private static boolean write(AtomicFile file, String text) {
        FileOutputStream out = null;
        try {
            out = file.startWrite();
            out.write(text.getBytes(StandardCharsets.UTF_8));
            file.finishWrite(out);
            return true;
        } catch (IOException e) {
            if (out != null) file.failWrite(out);
            Log.e(TAG, "No se puede guardar " + file.getBaseFile().getName(), e);
            return false;
        }
    }

    /** El diario nuevo, si cabe en el disco: si no, se queda como estaba y se dice. */
    private boolean keep(JSONObject next) {
        if (!write(diaryFile, next.toString())) return false;
        diary = next;
        return true;
    }

    /** ¿Ha mandado ya el ordenador alguna copia? Sin ella, el panel guardado no tendría nada que enseñar. */
    static boolean exists(Context context) {
        return new File(context.getFilesDir(), "copia.json").exists();
    }

    boolean ready() {
        return copy.has("data") && copy.has("copy");
    }

    boolean clean() {
        return diary.optJSONObject("docs").length() == 0 && diary.optJSONObject("sessions").length() == 0 && diary.optJSONArray("posts").length() == 0;
    }

    // -- lo que haces en el panel ------------------------------------------------------------------
    /** [almacén, id, cómo queda (null: borrado), cómo estaba en la copia (null: no estaba)] */
    boolean saveDocs(JSONArray rows) throws JSONException {
        JSONObject next = new JSONObject(diary.toString()), docs = next.getJSONObject("docs");
        for (int i = 0; i < rows.length(); i++) {
            JSONArray row = rows.getJSONArray(i);
            String key = row.getString(0) + "/" + row.getString(1);
            JSONArray before = docs.optJSONArray(key);
            if (before != null) row.put(3, before.get(3)); // ya la habías cambiado: cuenta desde el principio
            docs.put(key, row);
        }
        return keep(next);
    }

    boolean saveSession(JSONObject session) throws JSONException {
        JSONObject next = new JSONObject(diary.toString());
        next.getJSONObject("sessions").put(session.getString("id"), session);
        return keep(next);
    }

    boolean savePost(JSONObject post) throws JSONException {
        JSONObject next = new JSONObject(diary.toString());
        next.getJSONArray("posts").put(post);
        return keep(next);
    }

    JSONArray sessions() {
        return values(diary.optJSONObject("sessions"));
    }

    JSONArray posts() {
        return diary.optJSONArray("posts");
    }

    JSONArray docs() {
        return values(diary.optJSONObject("docs"));
    }

    private static JSONArray values(JSONObject all) {
        JSONArray out = new JSONArray();
        for (Iterator<String> it = all.keys(); it.hasNext(); ) out.put(all.opt(it.next()));
        return out;
    }

    // -- el ordenador ------------------------------------------------------------------------------------
    String diary() {
        return diary.toString();
    }

    /** Lo que se le manda: el diario y de qué copia se parte, para que solo conteste lo que ha cambiado. */
    void ask(JSONObject body, double now) throws JSONException {
        JSONObject held = new JSONObject(), copies = copy.optJSONObject("which");
        if (copies != null) held = copies;
        body.put("diary", new JSONObject().put("now", now).put("docs", docs()).put("sessions", sessions()).put("posts", posts()));
        body.put("have", copy.has("rev") ? copy.get("rev") : JSONObject.NULL).put("copy", held);
    }

    /** Contestó: la copia se pone al día y del diario sale lo que ya tiene. `sent`: el diario que se le mandó. */
    boolean answered(JSONObject answer, String sent) throws JSONException {
        JSONObject next = new JSONObject(copy.toString());
        if (answer.has("tasks")) next.put("rev", answer.getJSONObject("tasks").get("rev")).put("data", answer.getJSONObject("tasks").get("data"));
        if (!next.has("copy")) next.put("copy", new JSONObject()).put("which", new JSONObject());
        JSONObject fresh = answer.getJSONObject("copy");
        for (Iterator<String> it = fresh.keys(); it.hasNext(); ) {
            String path = it.next();
            next.getJSONObject("copy").put(path, fresh.getJSONObject(path).get("answer"));
            next.getJSONObject("which").put(path, fresh.getJSONObject(path).get("which"));
        }
        next.put("asOf", answer.getDouble("now"));
        JSONArray said = next.has("said") ? next.getJSONArray("said") : new JSONArray(), more = answer.getJSONArray("said");
        for (int i = 0; i < more.length(); i++) said.put(more.get(i));
        next.put("said", said);
        // Al disco, si trae tareas o contesta a algo tuyo; si solo son los minutos del día, de vez en cuando.
        if (!answer.has("tasks") && more.length() == 0 && clean() && Math.abs(System.currentTimeMillis() - writtenAt) < 300_000) {
            hold(next, next.toString());
            return true;
        }
        // Primero la copia: si se apagara entre medias, el diario se mandaría otra vez, y eso no cambia nada.
        if (!saveCopy(next)) return false;
        return sent.equals(diary.toString()) ? clean() || keep(new JSONObject("{\"docs\":{},\"sessions\":{},\"posts\":[]}")) : keep(left(new JSONObject(sent)));
    }

    private boolean saveCopy(JSONObject next) {
        String text = next.toString();
        if (!write(copyFile, text)) return false;
        writtenAt = System.currentTimeMillis();
        hold(next, text);
        return true;
    }

    private void hold(JSONObject next, String text) {
        copy = next;
        copyText = text;
        version++;
    }

    /** Lo que has cambiado mientras contestaba, que parte ya de lo que se le mandó. */
    private JSONObject left(JSONObject sent) throws JSONException {
        JSONObject docs = new JSONObject(), sessions = new JSONObject(), all = diary.getJSONObject("docs"), had = sent.getJSONObject("docs");
        for (Iterator<String> it = all.keys(); it.hasNext(); ) {
            String key = it.next();
            JSONArray row = all.getJSONArray(key), was = had.optJSONArray(key);
            if (was != null && was.toString().equals(row.toString())) continue;
            docs.put(key, was == null ? row : new JSONArray().put(row.get(0)).put(row.get(1)).put(row.get(2)).put(was.get(2)));
        }
        all = diary.getJSONObject("sessions");
        for (Iterator<String> it = all.keys(); it.hasNext(); ) {
            String id = it.next();
            if (!all.get(id).toString().equals(String.valueOf(sent.getJSONObject("sessions").opt(id)))) sessions.put(id, all.get(id));
        }
        JSONArray posts = new JSONArray(), mine = posts();
        for (int i = sent.getJSONArray("posts").length(); i < mine.length(); i++) posts.put(mine.get(i)); // solo se añaden al final
        return new JSONObject().put("docs", docs).put("sessions", sessions).put("posts", posts);
    }

    // -- lo que lee el panel --------------------------------------------------------------------------------
    /** La copia (solo si no es la `held` que ya tiene) y lo de ahora. */
    String look(String held, JSONObject live) {
        String stamp = String.valueOf(version);
        return "{\"stamp\":\"" + stamp + "\",\"live\":" + live + (stamp.equals(held) ? "" : ",\"copy\":" + copyText) + "}";
    }

    /** Lo que el ordenador contó al juntar los cambios y aún no has leído. */
    JSONArray said() {
        JSONArray said = copy.optJSONArray("said");
        return said == null ? new JSONArray() : said;
    }

    void read() throws JSONException {
        if (said().length() > 0) saveCopy(new JSONObject(copy.toString()).put("said", new JSONArray()));
    }
}
