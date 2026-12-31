package app.stayhard;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.List;
import java.util.Locale;

/**
 * Las tareas de hoy puestas en hora, para los widgets. La lista y su orden son del ordenador
 * (focus/agenda.py); aquí solo se decide qué toca hoy y a qué hora, así que también vale sin él.
 *
 * La que tiene aviso hoy va a su hora. Las demás llenan los huecos en el orden del plan, como si
 * empezaras ahora: es la misma cuenta que la tira del panel (`blocks` en plan.js), y se dice con «~».
 */
final class Agenda {
    private static final int GAP = 5, STEP = 5; // minutos entre una y otra, y a cuánto se redondean

    static final class Task {
        String title = "", project = "";
        LocalDate day; // null: un compromiso sin fecha, siempre de hoy
        boolean only; // solo de ese día: si pasa, no se arrastra
        LocalDateTime at; // la hora que le pusiste, o null
        int minutes;
        boolean guessed;
    }

    static final class Row {
        Task task;
        String hour; // «Ahora», «17:00», «~18:45» o «No cabe»
        boolean fixed, late;
    }

    static List<Row> rows(List<Task> all, LocalDateTime now) {
        LocalDate today = now.toLocalDate();
        LocalDateTime midnight = today.plusDays(1).atStartOfDay();
        List<Task> fixed = new ArrayList<>();
        Deque<Task> loose = new ArrayDeque<>();
        for (Task t : all) {
            if (t.day != null && (t.day.isAfter(today) || t.only && t.day.isBefore(today))) continue;
            if (t.at != null && t.at.toLocalDate().equals(today)) fixed.add(t);
            else loose.add(t);
        }
        fixed.sort(Comparator.comparing(t -> t.at));
        Deque<Task> timed = new ArrayDeque<>(fixed);
        List<Row> out = new ArrayList<>();
        LocalDateTime free = now; // desde cuándo tienes hueco
        while (!timed.isEmpty() || !loose.isEmpty()) {
            Row r = new Row();
            r.fixed = !timed.isEmpty() && (loose.isEmpty() || timed.peek().at.isBefore(free.plusMinutes(loose.peek().minutes)));
            r.task = r.fixed ? timed.poll() : loose.poll();
            LocalDateTime start = r.fixed && r.task.at.isAfter(free) ? r.task.at : free;
            r.late = r.task.day != null && r.task.day.isBefore(today) || r.fixed && r.task.at.isBefore(now.truncatedTo(ChronoUnit.MINUTES));
            if (r.fixed) r.hour = clock(r.task.at.toLocalTime());
            else if (start.equals(now)) r.hour = "Ahora";
            else r.hour = round(start).isBefore(midnight) ? "~" + clock(round(start).toLocalTime()) : "No cabe";
            free = start.plusMinutes(r.task.minutes + GAP);
            out.add(r);
        }
        return out;
    }

    /** «2 tareas · ~1 h 20 min»; con «~» si alguna no tiene duración y cuenta media hora. */
    static String summary(List<Row> rows) {
        long minutes = 0;
        boolean guessed = false;
        for (Row r : rows) {
            minutes += r.task.minutes;
            guessed |= r.task.guessed;
        }
        return (rows.size() == 1 ? "1 tarea" : rows.size() + " tareas") + " · " + (guessed ? "~" : "") + Rules.minutes(minutes * 60_000);
    }

    /** «~30 min · atrasada · Puente»: si no cabe entero, lo que se corta es el proyecto. */
    static String detail(Row r) {
        return (r.task.guessed ? "~" : "") + Rules.minutes(r.task.minutes * 60_000L) + (r.late ? " · atrasada" : "") + (r.task.project.isEmpty() ? "" : " · " + r.task.project);
    }

    /** Hacia arriba, de cinco en cinco: una hora calculada al minuto promete más de lo que sabe. */
    private static LocalDateTime round(LocalDateTime at) {
        LocalDateTime minute = at.truncatedTo(ChronoUnit.MINUTES);
        if (minute.isBefore(at)) minute = minute.plusMinutes(1);
        return minute.plusMinutes((STEP - minute.getMinute() % STEP) % STEP);
    }

    private static String clock(LocalTime t) {
        return String.format(Locale.ROOT, "%d:%02d", t.getHour(), t.getMinute());
    }
}
