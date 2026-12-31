package app.stayhard;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Lo último que dijo el ordenador, y qué se bloquea con ello.
 *
 * Decide igual que el vigilante del ordenador (`_block_for` en focus/daemon.py), también sin
 * conexión: suma a lo que el ordenador sabía el uso de después. Las horas, en milisegundos.
 */
final class Rules {
    static final long DAY = 86_400_000L;
    static final String SESSION = "tu sesión";

    static final class Window {
        String label = "";
        long start, end;
        final Set<String> apps = new HashSet<>(); // con un ordenador de antes de la 1.5.0
        Profile profile;
    }

    /** Qué bloquea un horario o una sesión, para saberlo también de las que empiezas aquí. */
    static final class Profile {
        final Set<String> apps = new HashSet<>(), categories = new HashSet<>();
        boolean onlyProductive;
    }

    /** Una app que has clasificado aquí y el ordenador aún no sabe. Vale desde ese momento. */
    static final class Label {
        final long at;
        final String app, what;

        Label(long at, String app, String what) {
            this.at = at;
            this.app = app;
            this.what = what;
        }
    }

    /** Un rato en una app, con lo que contaba entonces. */
    static final class Piece {
        final long start, end;
        final String app, what;

        Piece(long start, long end, String app, String what) {
            this.start = start;
            this.end = end;
            this.app = app;
            this.what = what;
        }
    }

    static final class Block {
        final String kicker, reason;
        final boolean leisure; // por el ocio: se enseña cuánto llevas

        Block(String kicker, String reason, boolean leisure) {
            this.kicker = kicker;
            this.reason = reason;
            this.leisure = leisure;
        }
    }

    /** Cómo va el ocio de hoy en un momento dado. */
    static final class Leisure {
        long used, total, worked;

        long left() {
            return Math.max(0, total - used);
        }
    }

    final Map<String, String> apps = new HashMap<>(); // paquete → productive | neutral | distracting | blocked
    final Map<String, String> forbidden = new HashMap<>(); // paquete → por qué está prohibido
    final List<Window> windows = new ArrayList<>();
    final Map<String, Profile> profiles = new HashMap<>();
    final Set<String> unruled = new HashSet<>(); // las que aún no has clasificado
    final List<Label> labels = new ArrayList<>(); // lo que has hecho aquí sin él, en orden
    long asOf; // hasta qué momento (reloj del móvil) llegaba lo que sabía el ordenador
    long skew; // cuánto va adelantado el reloj del ordenador, si el del móvil no va en hora
    long used, productive, daily, earnEvery, maxEarned, dayEnds;
    boolean blockWhenSpent;

    /** Qué es una app en un momento dado. */
    String what(String app, long at) {
        String out = apps.get(app);
        for (Label l : labels) if (l.at <= at && l.app.equals(app)) out = l.what;
        return out;
    }

    /** Lo usado desde lo último que sabe el ordenador (o desde `from`, si es después), con su categoría. */
    List<Piece> pieces(long from, long now, List<Usage.Span> spans) {
        List<Piece> out = new ArrayList<>();
        for (Usage.Span s : spans) {
            long start = Math.max(s.start, Math.max(from, asOf)), end = Math.min(s.end, now);
            for (Label l : labels) {
                if (!l.app.equals(s.app) || l.at <= start || l.at >= end) continue;
                out.add(new Piece(start, l.at, s.app, what(s.app, start)));
                start = l.at;
            }
            if (end > start) out.add(new Piece(start, end, s.app, what(s.app, start)));
        }
        return out;
    }

    private boolean blocks(Window w, String app, String what) {
        if (w.profile == null) return w.apps.contains(app);
        return w.profile.apps.contains(app) || w.profile.categories.contains(what) || w.profile.onlyProductive && !"productive".equals(what);
    }

    Leisure leisure(long now, List<Usage.Span> spans) {
        long pc = now + skew, from = asOf;
        long distracting = used, worked = productive;
        if (dayEnds > 0 && pc >= dayEnds) { // otro día: se empieza de cero
            distracting = worked = 0;
            from = Math.max(from, now - (pc - dayEnds) % DAY);
        }
        for (Piece p : pieces(from, now, spans)) {
            if ("distracting".equals(p.what)) distracting += p.end - p.start;
            else if ("productive".equals(p.what)) worked += p.end - p.start;
        }
        Leisure out = new Leisure();
        out.used = distracting;
        out.worked = worked;
        out.total = daily + (earnEvery > 0 ? Math.min(maxEarned, worked / earnEvery * 60_000) : 0);
        return out;
    }

    /** ¿Hay que bloquear esta app ahora? null si no. */
    Block decide(String app, long now, List<Usage.Span> spans) {
        String why = forbidden.get(app), what = what(app, now);
        if (why == null && "blocked".equals(what)) why = "está en tu lista prohibida";
        if (why != null) return new Block("PROHIBIDO", why, false);
        long pc = now + skew;
        for (Window w : windows) {
            if (w.start <= pc && pc < w.end && blocks(w, app, what)) {
                boolean session = w.label.startsWith(SESSION);
                return new Block(session ? "SESIÓN DE FOCUS EN MARCHA" : "HORARIO EN MARCHA", "lo bloquea " + w.label + " hasta las " + clock(w.end - skew), false);
            }
        }
        if (!blockWhenSpent || !"distracting".equals(what)) return null;
        Leisure l = leisure(now, spans);
        if (l.used < l.total) return null;
        if (l.total > 0) return new Block("OCIO AGOTADO", "has gastado tus " + minutes(l.total) + " de distracción de hoy", true);
        return new Block("OCIO AGOTADO", earnEvery > 0
            ? "aún no tienes minutos de ocio hoy: cada " + minutes(earnEvery) + " productivos te dan 1"
            : "hoy no tienes minutos de ocio", true);
    }

    /** El horario o la sesión que bloquea ahora, o null. */
    Window active(long now) {
        for (Window w : windows) if (w.start <= now + skew && now + skew < w.end) return w;
        return null;
    }

    static String minutes(long ms) {
        long m = ms / 60_000;
        return m < 60 ? m + " min" : m / 60 + " h" + (m % 60 > 0 ? " " + m % 60 + " min" : "");
    }

    static String clock(long at) {
        java.util.Calendar c = java.util.Calendar.getInstance();
        c.setTimeInMillis(at);
        return String.format(java.util.Locale.ROOT, "%d:%02d", c.get(java.util.Calendar.HOUR_OF_DAY), c.get(java.util.Calendar.MINUTE));
    }
}
