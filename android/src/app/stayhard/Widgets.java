package app.stayhard;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.view.View;
import android.widget.RemoteViews;

import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.List;

/**
 * Los widgets de la pantalla de inicio: la lista de hoy y solo lo siguiente. No preguntan nada:
 * enseñan lo último que mandó el ordenador, puesto en hora por Agenda.
 */
public abstract class Widgets extends AppWidgetProvider {
    public static final class Today extends Widgets {}

    public static final class Next extends Widgets {}

    static final String OPEN = "app.stayhard.HOY";
    private static final long OLD = 10 * 60_000; // con la lista más vieja que esto, se dice
    private static String shown = "";

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        refresh(context, true);
    }

    /** Los pone al día. Sin `always`, solo si se vería algo distinto: esto pasa cada 20 segundos. */
    static synchronized void refresh(Context c, boolean always) {
        AppWidgetManager manager = AppWidgetManager.getInstance(c);
        int[] today = manager.getAppWidgetIds(new ComponentName(c, Today.class));
        int[] next = manager.getAppWidgetIds(new ComponentName(c, Next.class));
        if (today.length + next.length == 0) return;
        Memory memory = new Memory(c);
        LocalDateTime now = LocalDateTime.now();
        List<Agenda.Task> tasks = memory.tasks();
        List<Agenda.Row> rows = Agenda.rows(tasks == null ? List.of() : tasks, now);
        int done = memory.done(now.toLocalDate());
        String old = tasks == null ? "" : age(memory.asOf(), now);
        String title = tasks == null ? "Aún no tengo tus tareas" : done > 0 ? "Todo hecho" : "Nada para hoy";
        String detail = tasks == null ? "Toca aquí con el ordenador encendido."
            : done > 0 ? (done == 1 ? "1 tarea hecha hoy." : done + " tareas hechas hoy.") : "Toca para elegir qué vas a terminar.";

        StringBuilder look = new StringBuilder(old + title + detail);
        for (Agenda.Row r : rows) look.append('\n').append(r.hour).append(r.task.title).append(Agenda.detail(r));
        if (!always && shown.equals(look.toString())) return;
        shown = look.toString();

        if (today.length > 0) {
            RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_hoy);
            v.setTextViewText(R.id.resumen, rows.isEmpty() ? "" : Agenda.summary(rows));
            v.setTextViewText(R.id.aviso, "Sin el ordenador: lista " + old);
            v.setViewVisibility(R.id.aviso, old.isEmpty() ? View.GONE : View.VISIBLE);
            v.setTextViewText(R.id.vacio_titulo, title);
            v.setTextViewText(R.id.vacio_detalle, detail);
            v.setEmptyView(R.id.lista, R.id.vacio);
            list(v, c);
            v.setOnClickPendingIntent(android.R.id.background, open(c, PendingIntent.FLAG_IMMUTABLE));
            // Cada fila rellena esta plantilla, y Android pide que se pueda cambiar. Es para nuestra propia pantalla.
            v.setPendingIntentTemplate(R.id.lista, open(c, Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0));
            manager.updateAppWidget(today, v);
            changed(manager, today);
        }
        if (next.length > 0) {
            RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_siguiente);
            if (rows.isEmpty()) {
                v.setTextViewText(R.id.hora, "Hoy");
                v.setTextColor(R.id.hora, Look.TEXT);
                v.setTextViewText(R.id.titulo, title);
                v.setTextViewText(R.id.resumen, old.isEmpty() ? "" : "lista " + old);
            } else {
                hour(v, rows.get(0));
                v.setTextViewText(R.id.titulo, rows.get(0).task.title);
                v.setTextViewText(R.id.resumen, old.isEmpty() ? Agenda.summary(rows) : "lista " + old);
            }
            v.setOnClickPendingIntent(android.R.id.background, open(c, PendingIntent.FLAG_IMMUTABLE));
            manager.updateAppWidget(next, v);
        }
    }

    /** «de las 13:01», «del 28/12 a las 22:10» o nada si está fresca. */
    private static String age(long asOf, LocalDateTime now) {
        if (Math.abs(System.currentTimeMillis() - asOf) < OLD) return "";
        LocalDate day = LocalDateTime.ofInstant(Instant.ofEpochMilli(asOf), ZoneId.systemDefault()).toLocalDate();
        return (day.equals(now.toLocalDate()) ? "de las " : "del " + day.getDayOfMonth() + "/" + day.getMonthValue() + " a las ") + Rules.clock(asOf);
    }

    /** El rojo es solo para «Ahora»; en gris, las horas calculadas. */
    static void hour(RemoteViews v, Agenda.Row r) {
        v.setTextViewText(R.id.hora, r.hour);
        v.setTextColor(R.id.hora, r.hour.equals("Ahora") ? Look.RED : r.fixed ? Look.TEXT : Look.DIM);
        v.setContentDescription(R.id.hora, r.hour.startsWith("~") ? "hacia las " + r.hour.substring(1) : r.hour);
    }

    private static PendingIntent open(Context c, int flags) {
        Intent to = new Intent(c, MainActivity.class).setAction(OPEN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        return PendingIntent.getActivity(c, flags == PendingIntent.FLAG_IMMUTABLE ? 1 : 2, to, flags | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    @SuppressWarnings("deprecation") // lo nuevo para listas empieza en Android 12
    private static void list(RemoteViews v, Context c) {
        v.setRemoteAdapter(R.id.lista, new Intent(c, WidgetRows.class));
    }

    @SuppressWarnings("deprecation")
    private static void changed(AppWidgetManager manager, int[] ids) {
        manager.notifyAppWidgetViewDataChanged(ids, R.id.lista);
    }
}
