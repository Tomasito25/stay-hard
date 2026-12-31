package app.stayhard;

import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;
import android.widget.RemoteViewsService;

import java.time.LocalDateTime;
import java.util.List;

/** Las filas del widget «Tareas de hoy»: Android las va pidiendo según se desliza la lista. */
public final class WidgetRows extends RemoteViewsService {
    @Override
    public RemoteViewsFactory onGetViewFactory(Intent intent) {
        return new Rows(getApplicationContext());
    }

    private static final class Rows implements RemoteViewsFactory {
        private final Context context;
        private volatile List<Agenda.Row> rows = List.of();

        Rows(Context context) {
            this.context = context;
        }

        @Override
        public void onDataSetChanged() {
            List<Agenda.Task> tasks = new Memory(context).tasks();
            rows = tasks == null ? List.of() : Agenda.rows(tasks, LocalDateTime.now());
        }

        @Override
        public RemoteViews getViewAt(int position) {
            RemoteViews v = new RemoteViews(context.getPackageName(), R.layout.widget_fila);
            List<Agenda.Row> now = rows;
            if (position >= now.size()) return v; // ha cambiado mientras se pintaba
            Agenda.Row r = now.get(position);
            Widgets.hour(v, r);
            v.setTextViewText(R.id.titulo, r.task.title);
            v.setTextViewText(R.id.detalle, Agenda.detail(r));
            v.setOnClickFillInIntent(R.id.fila, new Intent());
            return v;
        }

        @Override
        public int getCount() {
            return rows.size();
        }

        @Override
        public RemoteViews getLoadingView() {
            return new RemoteViews(context.getPackageName(), R.layout.widget_fila); // en blanco, no «Cargando…»
        }

        @Override
        public int getViewTypeCount() {
            return 1;
        }

        @Override
        public long getItemId(int position) {
            return position;
        }

        @Override
        public boolean hasStableIds() {
            return false;
        }

        @Override
        public void onCreate() {}

        @Override
        public void onDestroy() {}
    }
}
