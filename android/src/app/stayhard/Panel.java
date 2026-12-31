package app.stayhard;

import android.content.Context;
import android.util.Log;
import android.webkit.WebResourceResponse;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** El panel entero, guardado aquí para abrirlo haya o no ordenador (focus/panelzip.py). */
final class Panel {
    private static final Map<String, String> TYPES = Map.of("html", "text/html", "css", "text/css", "js", "text/javascript", "svg", "image/svg+xml", "png", "image/png");
    private static Panel one;
    private final File folder;
    private ZipFile zip;
    private String stamp = "";

    private Panel(Context context) {
        folder = context.getFilesDir();
        File[] found = folder.listFiles((dir, name) -> name.startsWith("panel-") && name.endsWith(".zip"));
        if (found != null) for (File file : found) use(file);
    }

    static synchronized Panel get(Context context) {
        if (one == null) one = new Panel(context.getApplicationContext());
        return one;
    }

    synchronized String stamp() {
        return stamp;
    }

    private synchronized boolean use(File file) {
        try {
            ZipFile next = new ZipFile(file);
            if (next.getEntry("index.html") == null) throw new IOException("no trae index.html");
            zip = next; // el anterior se queda abierto por si algo lo está leyendo: lo cierra el sistema
            stamp = file.getName().substring("panel-".length(), file.getName().length() - ".zip".length());
            return true;
        } catch (IOException e) {
            Log.w("StayHard", "Ese panel no vale", e);
            file.delete();
            return false;
        }
    }

    /** El que acaba de bajar. Se escribe aparte y se cambia de golpe. */
    void save(byte[] body, String as) throws IOException {
        if (!as.matches("[0-9a-f]{16}")) throw new IOException("sello raro: " + as);
        File part = new File(folder, "panel.part"), file = new File(folder, "panel-" + as + ".zip");
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write(body);
            out.getFD().sync();
        }
        if (!part.renameTo(file)) throw new IOException("no se puede guardar el panel");
        if (!use(file)) return;
        File[] old = folder.listFiles((dir, name) -> name.startsWith("panel-") && !name.equals(file.getName()));
        if (old != null) for (File f : old) f.delete();
    }

    /** Un archivo del panel, o null si no está aquí y hay que pedírselo al ordenador. */
    synchronized WebResourceResponse open(String path) {
        if (zip == null || !path.startsWith("/panel/")) return null;
        String name = path.equals("/panel/") ? "index.html" : path.substring("/panel/".length());
        ZipEntry entry = zip.getEntry(name);
        String type = TYPES.get(name.substring(name.lastIndexOf('.') + 1));
        if (entry == null || type == null) return null;
        try (InputStream in = zip.getInputStream(entry)) {
            Map<String, String> headers = new HashMap<>(Map.of("Cache-Control", "no-store", "X-Content-Type-Options", "nosniff", "Referrer-Policy", "no-referrer"));
            if (zip.getComment() != null) headers.put("Content-Security-Policy", zip.getComment());
            return new WebResourceResponse(type, type.startsWith("image/png") ? null : "utf-8", 200, "OK", headers, new ByteArrayInputStream(Link.all(in)));
        } catch (IOException e) {
            Log.w("StayHard", "No se puede leer " + name, e);
            return null;
        }
    }
}
