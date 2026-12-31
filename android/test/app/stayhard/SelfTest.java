package app.stayhard;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Objects;

/** Las cuentas de la app, probadas en el ordenador (las lanza build.sh). */
final class SelfTest {
    static final String INSTA = "com.instagram.android", ANKI = "com.ichi2.anki", NOTES = "com.notas";
    static int checks;

    static void eq(Object got, Object want, String what) {
        checks++;
        if (!Objects.equals(got, want)) throw new AssertionError(what + ": salió " + got + ", se esperaba " + want);
    }

    static String show(List<Usage.Span> spans) {
        StringBuilder s = new StringBuilder();
        for (Usage.Span x : spans) s.append(x.app, x.app.lastIndexOf('.') + 1, x.app.length()).append(x.start / 1000).append('-').append(x.end / 1000).append(' ');
        return s.toString().trim();
    }

    static void usage() {
        Usage u = new Usage();
        u.feed(Usage.RESUMED, INSTA, "Inicio", 10_000);
        eq(u.front(), List.of(INSTA), "delante");
        u.feed(Usage.PAUSED, INSTA, "Inicio", 20_000);
        eq(u.front(), List.of(), "quitada");
        u.feed(Usage.RESUMED, INSTA, "Foto", 20_100);
        u.feed(Usage.STOPPED, INSTA, "Inicio", 20_500);
        eq(u.front(), List.of(INSTA), "otra pantalla de la misma app no la corta");
        eq(show(u.spans(30_000)), "android10-30", "un solo rato, aún abierto");
        u.feed(Usage.PAUSED, INSTA, "Foto", 40_000);
        u.feed(Usage.RESUMED, NOTES, "N", 40_050);
        eq(show(u.spans(50_000)), "android10-40 notas40-50", "al cambiar de app");
        u.feed(Usage.PAUSED, INSTA, "Foto", 40_000);
        u.feed(Usage.RESUMED, INSTA, "Inicio", 10_000);
        eq(show(u.spans(50_000)), "android10-40 notas40-50", "leer lo mismo otra vez no cambia nada");
        u.feed(Usage.RESUMED, INSTA, "Inicio", 60_000);
        eq(show(u.spans(61_000)), "android10-40 notas40-61 android60-61", "pantalla partida: cuentan las dos");
        u.feed(Usage.SCREEN_OFF, "android", "", 70_000);
        eq(u.front(), List.of(), "pantalla apagada");
        eq(show(u.spans(99_000)), "android10-40 notas40-70 android60-70", "y no sigue contando");

        Usage same = new Usage();
        same.feed(Usage.RESUMED, INSTA, "Foto", 10_000);
        same.feed(Usage.PAUSED, INSTA, "Foto", 20_000);
        same.feed(Usage.RESUMED, INSTA, "Foto", 20_100);
        same.feed(Usage.STOPPED, INSTA, "Foto", 21_000);
        eq(same.front(), List.of(INSTA), "de una foto a otra: se para la primera, la segunda sigue");
        same.feed(Usage.STOPPED, INSTA, "Foto", 50_000);
        eq(same.front(), List.of(), "la app falla: Android solo dice que se ha parado");
        eq(show(same.spans(99_000)), "android10-50", "hasta que falló");
        same.feed(Usage.RESUMED, INSTA, "Foto", 60_000);
        same.gone(INSTA, 61_000);
        eq(show(same.spans(99_000)), "android10-50 android60-61", "quitada a mano");

        Usage dead = new Usage();
        dead.feed(Usage.RESUMED, INSTA, "Inicio", 10_000);
        dead.feed(Usage.RESUMED, NOTES, "N", 12_000);
        dead.feed(Usage.STARTUP, "android", "", 9_000_000);
        eq(show(dead.spans(9_100_000)), "android10-12", "sin batería: hasta lo último que se supo");
    }

    static void resend() {
        Usage u = new Usage();
        u.feed(Usage.RESUMED, INSTA, "I", 10_000);
        u.feed(Usage.PAUSED, INSTA, "I", 20_000);
        u.feed(Usage.RESUMED, NOTES, "N", 20_010);
        eq(u.sent(50_000), 20_010L, "si se reinicia, relee desde el rato abierto");
        eq(show(u.spans(60_000)), "notas20-60", "lo enviado se olvida; lo abierto conserva su principio");
        u.feed(Usage.PAUSED, NOTES, "N", 70_000);
        eq(u.sent(65_000), 20_010L, "lo cerrado después del envío no se pierde");
        eq(show(u.spans(80_000)), "notas20-70", "sigue pendiente");
        eq(u.sent(90_000), 90_000L, "nada pendiente");
        eq(show(u.spans(95_000)), "", "vacío");
    }

    static Rules rules() {
        Rules r = new Rules();
        r.apps.put(INSTA, "distracting");
        r.apps.put(ANKI, "productive");
        r.apps.put(NOTES, "neutral");
        r.asOf = 1_000_000;
        r.dayEnds = 50_000_000;
        r.daily = 5 * 60_000;
        r.used = 4 * 60_000;
        r.earnEvery = 10 * 60_000;
        r.maxEarned = 2 * 60_000;
        r.blockWhenSpent = true;
        return r;
    }

    static List<Usage.Span> span(String app, long start, long end) {
        return List.of(new Usage.Span(app, start, end));
    }

    static void leisure() {
        Rules r = rules();
        long t = r.asOf;
        eq(r.decide(INSTA, t, List.of()), null, "queda un minuto");
        eq(r.leisure(t + 30_000, span(INSTA, t - 500_000, t + 30_000)).left(), 30_000L, "lo de antes ya lo contó el ordenador");
        eq(r.decide(INSTA, t + 60_000, span(INSTA, t, t + 60_000)).kicker, "OCIO AGOTADO", "se acaba aunque no haya conexión");
        eq(r.decide(NOTES, t + 60_000, span(INSTA, t, t + 60_000)), null, "lo neutral no gasta ocio");
        eq(r.leisure(t + 1_300_000, span(ANKI, t, t + 1_300_000)).left(), 180_000L, "trabajar en el móvil también da ocio");
        eq(r.leisure(t + 9_000_000, span(ANKI, t, t + 9_000_000)).left(), 180_000L, "con su tope");
        eq(r.leisure(r.dayEnds + 1000, span(INSTA, r.dayEnds - 60_000, r.dayEnds + 1000)).used, 1000L, "a medianoche, de cero");
        eq(r.leisure(r.dayEnds + Rules.DAY + 1000, span(INSTA, r.dayEnds, r.dayEnds + Rules.DAY + 1000)).used, 1000L, "y a la siguiente");
        r.daily = r.used = 0;
        eq(r.decide(INSTA, t, List.of()).reason, "aún no tienes minutos de ocio hoy: cada 10 min productivos te dan 1", "0 de 0");
        r.blockWhenSpent = false;
        eq(r.decide(INSTA, t, List.of()), null, "si el ordenador no bloquea al agotarse, el móvil tampoco");
    }

    static void windows() {
        Rules r = rules();
        Rules.Window w = new Rules.Window();
        w.label = "tu sesión «Tema 4»";
        w.start = 2_000_000;
        w.end = 3_000_000;
        w.apps.add(INSTA);
        r.windows.add(w);
        eq(r.decide(INSTA, 1_999_999, List.of()), null, "aún no");
        eq(r.decide(INSTA, 2_000_000, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "en marcha");
        eq(r.decide(ANKI, 2_000_000, List.of()), null, "lo que no está en su lista, no");
        eq(r.decide(INSTA, 3_000_000, List.of()), null, "acaba sola, también sin conexión");
        r.skew = 1_000_000;
        eq(r.decide(INSTA, 1_000_000, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "con la hora del ordenador");
        r.forbidden.put(NOTES, "está en tu lista prohibida");
        eq(r.decide(NOTES, 0, List.of()).reason, "está en tu lista prohibida", "lo prohibido, siempre");
        eq(r.decide("com.nueva", 2_000_000, List.of()), null, "una app recién instalada empieza neutral");
        eq(Rules.minutes(75 * 60_000), "1 h 15 min", "minutos");
    }

    /** Lo que empiezas y clasificas aquí mientras no hay ordenador. */
    static void alone() {
        Rules r = rules();
        long t = r.asOf;
        Rules.Window w = new Rules.Window();
        w.label = "tu sesión «Papel»";
        w.start = t;
        w.end = t + 600_000;
        w.profile = new Rules.Profile();
        w.profile.categories.add("distracting");
        w.profile.apps.add(ANKI);
        r.windows.add(w);
        eq(r.decide(INSTA, t, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "por su categoría");
        eq(r.decide(ANKI, t, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "por ser esa app");
        eq(r.decide(NOTES, t, List.of()), null, "lo neutral, no");
        r.labels.add(new Rules.Label(t + 1000, NOTES, "distracting"));
        eq(r.decide(NOTES, t, List.of()), null, "aún no la habías clasificado");
        eq(r.decide(NOTES, t + 1000, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "desde que la clasificas, sí");
        w.profile.onlyProductive = true;
        eq(r.decide("com.nueva", t, List.of()).kicker, "SESIÓN DE FOCUS EN MARCHA", "solo lo productivo");
        long before = r.leisure(t, List.of()).used;
        eq(r.leisure(t + 3000, span(NOTES, t, t + 3000)).used - before, 2000L, "gasta ocio desde que es distracción");
        List<Rules.Piece> pieces = r.pieces(0, t + 3000, span(NOTES, t - 5000, t + 3000));
        eq(pieces.size() + " " + pieces.get(0).what + " " + pieces.get(1).what, "2 neutral distracting", "el rato se parte en dos");
        eq(pieces.get(0).start, t, "lo de antes de la copia ya lo tiene el ordenador");
        r.labels.add(new Rules.Label(t + 2000, NOTES, "blocked"));
        eq(r.decide(NOTES, t + 2000, List.of()).kicker, "PROHIBIDO", "prohibida al momento");
    }

    static Agenda.Task task(String title, int day, String at, int minutes) {
        Agenda.Task t = new Agenda.Task();
        t.title = title;
        t.day = day == 99 ? null : LocalDate.of(2026, 12, 29).plusDays(day);
        t.at = at == null ? null : LocalDateTime.parse(at);
        t.minutes = minutes;
        return t;
    }

    static String agenda(String now, Agenda.Task... tasks) {
        StringBuilder s = new StringBuilder();
        for (Agenda.Row r : Agenda.rows(List.of(tasks), LocalDateTime.parse(now))) s.append(r.hour).append(' ').append(r.task.title).append(r.late ? "!" : "").append(", ");
        return s.toString();
    }

    static void agenda() {
        Agenda.Task a = task("a", 0, null, 30), b = task("b", 0, null, 45), c = task("c", 0, null, 30);
        eq(agenda("2026-12-29T18:02:10", a, b, c), "Ahora a, ~18:40 b, ~19:30 c, ", "seguidas, con un hueco y de cinco en cinco");
        Agenda.Task call = task("llamar", 0, "2026-12-29T19:00", 10);
        eq(agenda("2026-12-29T18:00", a, b, call), "Ahora a, 19:00 llamar, ~19:15 b, ", "la que tiene hora va a su hora; b no cabe antes");
        eq(agenda("2026-12-29T18:00", call), "19:00 llamar, ", "sola, sigue siendo a su hora");
        eq(agenda("2026-12-29T19:30", a, call), "19:00 llamar!, ~19:45 a, ", "se le pasó la hora: va primero y lo dice");
        eq(agenda("2026-12-29T19:00:40", call), "19:00 llamar, ", "en su minuto aún no va tarde");
        eq(agenda("2026-12-29T23:20", a, b, c), "Ahora a, ~23:55 b, No cabe c, ", "a medianoche se acaba el día");
        Agenda.Task old = task("vieja", -3, null, 30), next = task("mañana", 1, "2026-12-30T09:00", 30), promise = task("promesa", 99, null, 30), only = task("aviso", 0, "2026-12-29T08:00", 30);
        only.only = true;
        eq(agenda("2026-12-29T10:00", old, promise, next, only), "8:00 aviso!, ~10:35 vieja!, ~11:10 promesa, ", "lo de mañana no sale");
        eq(agenda("2026-12-30T08:00", old, promise, next, only), "Ahora vieja!, 9:00 mañana, ~9:35 promesa, ", "y al día siguiente, sin ordenador, sí; el aviso de ayer, no");
        b.guessed = true;
        eq(Agenda.summary(Agenda.rows(List.of(a, b), LocalDateTime.parse("2026-12-29T18:00"))), "2 tareas · ~1 h 15 min", "resumen");
        a.project = "Puente";
        eq(Agenda.detail(Agenda.rows(List.of(a), LocalDateTime.parse("2026-12-30T18:00")).get(0)), "30 min · atrasada · Puente", "detalle");
        eq(Agenda.rows(List.of(), LocalDateTime.parse("2026-12-30T18:00")).size(), 0, "nada");
    }

    public static void main(String[] args) {
        agenda();
        usage();
        resend();
        leisure();
        windows();
        alone();
        System.out.println("OK: " + checks + " comprobaciones");
    }
}
