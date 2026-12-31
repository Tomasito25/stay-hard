package app.stayhard;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * De los sucesos de Android («esta pantalla pasa delante», «se quita») a ratos por app.
 *
 * Sin nada de Android dentro, para poder probarlo en el ordenador. Volver a leer los mismos
 * sucesos da exactamente los mismos ratos: así un envío repetido no cuenta dos veces.
 */
final class Usage {
    // Los números de android.app.usage.UsageEvents.Event
    static final int RESUMED = 1, PAUSED = 2, SCREEN_OFF = 16, STOPPED = 23, DESTROYED = 24, SHUTDOWN = 26, STARTUP = 27;
    /** Pasar de una pantalla a otra de la misma app la quita un instante: no la corta. */
    static final long BLINK = 2000;
    /** Lo que tarda como mucho Android en parar del todo una pantalla tapada por otra. */
    static final long SETTLE = 10_000;

    static final class Span {
        final String app;
        final long start;
        long end;

        Span(String app, long start, long end) {
            this.app = app;
            this.start = start;
            this.end = end;
        }
    }

    private static final class Open {
        final long start;
        final Set<String> screens = new HashSet<>();
        final Map<String, Long> paused = new HashMap<>();
        long left = -1; // cuándo se quitó su última pantalla

        Open(long start) {
            this.start = start;
        }
    }

    private final Map<String, Open> open = new LinkedHashMap<>();
    private final Map<String, Long> seen = new HashMap<>();
    private final List<Span> done = new ArrayList<>();
    private long last;

    /** Un suceso. Si ya se había leído, no hace nada. */
    void feed(int type, String app, String screen, long at) {
        if (seen.put(type + "|" + app + "|" + screen + "|" + at, at) != null) return;
        if (type == SCREEN_OFF || type == SHUTDOWN || type == STARTUP) {
            // Un encendido sin apagado antes es que se quedó sin batería: vale lo último que se supo.
            closeAll(type == STARTUP ? last : at);
        } else if (type == RESUMED) {
            Open o = open.get(app);
            if (o != null && o.left >= 0 && at - o.left > BLINK) {
                close(app, o, o.left);
                o = null;
            }
            if (o == null) open.put(app, o = new Open(at));
            o.left = -1;
            o.screens.add(screen);
        } else if (type == PAUSED) {
            Open o = open.get(app);
            if (o != null) {
                o.paused.put(screen, at);
                leave(o, screen, at);
            }
        } else if (type == STOPPED || type == DESTROYED) {
            // Si la app falla, llega esto sin PAUSED antes. Pero también llega, un poco después de su PAUSED,
            // cuando una pantalla se tapa con otra igual (de foto en foto): esa otra sigue delante.
            Open o = open.get(app);
            Long before = o == null ? null : o.paused.remove(screen);
            if (o != null && (before == null || at - before > SETTLE)) leave(o, screen, at);
        }
        last = Math.max(last, at);
        seen.values().removeIf(t -> t < last - 60_000);
    }

    private static void leave(Open o, String screen, long at) {
        if (o.screens.remove(screen) && o.screens.isEmpty()) o.left = at;
    }

    /** Ya no está delante, aunque Android no lo haya dicho. */
    void gone(String app, long at) {
        Open o = open.get(app);
        if (o != null) close(app, o, o.left >= 0 ? o.left : at);
    }

    private void close(String app, Open o, long at) {
        open.remove(app);
        if (at > o.start) done.add(new Span(app, o.start, at));
    }

    private void closeAll(long at) {
        for (Map.Entry<String, Open> e : new ArrayList<>(open.entrySet())) {
            Open o = e.getValue();
            close(e.getKey(), o, o.left >= 0 ? o.left : at);
        }
    }

    /** Las apps que están ahora delante (dos, si la pantalla está partida). */
    List<String> front() {
        List<String> out = new ArrayList<>();
        for (Map.Entry<String, Open> e : open.entrySet()) if (e.getValue().left < 0) out.add(e.getKey());
        return out;
    }

    /** Todos los ratos conocidos hasta `now`, también los que siguen abiertos. */
    List<Span> spans(long now) {
        List<Span> out = new ArrayList<>(done);
        for (Map.Entry<String, Open> e : open.entrySet()) {
            Open o = e.getValue();
            long end = o.left >= 0 ? o.left : now;
            if (end > o.start) out.add(new Span(e.getKey(), o.start, end));
        }
        return out;
    }

    /** El ordenador ya tiene todo hasta `at`: se olvida lo cerrado antes. Devuelve desde dónde releer si esto se reinicia. */
    long sent(long at) {
        for (Iterator<Map.Entry<String, Open>> it = open.entrySet().iterator(); it.hasNext(); ) {
            Open o = it.next().getValue();
            if (o.left >= 0 && at - o.left > BLINK) it.remove();
        }
        done.removeIf(s -> s.end <= at);
        long since = at;
        for (Open o : open.values()) since = Math.min(since, o.start);
        for (Span s : done) since = Math.min(since, s.start);
        return since;
    }
}
