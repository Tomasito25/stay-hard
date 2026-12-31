package app.stayhard;

import android.content.Context;
import android.graphics.PixelFormat;
import android.os.Build;
import android.util.Log;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;

/** La pantalla que tapa la app bloqueada: qué, por qué y cuánto ocio llevas. Se usa solo desde el hilo principal. */
final class BlockScreen {
    private final Context context;
    private final WindowManager windows;
    private View shown;

    BlockScreen(Context context) {
        this.context = context;
        windows = context.getSystemService(WindowManager.class);
    }

    void show(String app, Rules.Block block, Rules.Leisure leisure, String phrase) {
        if (shown != null && (app + block.reason).equals(shown.getTag())) return; // ya la tapa: que no parpadee
        hide();
        View view = build(app, block, leisure, phrase);
        view.setTag(app + block.reason);
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.OPAQUE);
        p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        if (Build.VERSION.SDK_INT >= 30) p.setFitInsetsTypes(0); // también bajo los botones de abajo
        p.gravity = Gravity.TOP | Gravity.START;
        p.setTitle("Stay Hard: bloqueada");
        try {
            windows.addView(view, p);
            shown = view;
        } catch (RuntimeException e) { // sin permiso para ponerse encima
            Log.w("StayHard", "No se puede tapar la app", e);
        }
    }

    void hide() {
        if (shown == null) return;
        windows.removeView(shown);
        shown = null;
    }

    private View build(String app, Rules.Block block, Rules.Leisure leisure, String phrase) {
        LinearLayout box = Look.column(context);
        int side = Look.dp(context, 28);
        box.setPadding(side, Look.dp(context, 72), side, Look.dp(context, 72));
        View kicker = Look.text(context, block.kicker, 14, Look.RED, true);
        ((android.widget.TextView) kicker).setLetterSpacing(0.14f);
        Look.add(box, kicker, 0);
        Look.add(box, Look.brand(context, 58), 6);
        Look.add(box, Look.text(context, app, 24, Look.TEXT, true), 22);
        Look.add(box, Look.text(context, Character.toUpperCase(block.reason.charAt(0)) + block.reason.substring(1) + ".", 18, Look.TEXT, false), 4);
        if (block.leisure && leisure.total > 0) {
            View bar = new View(context);
            bar.setBackgroundColor(Look.RED);
            Look.add(box, bar, 18);
            bar.getLayoutParams().height = Look.dp(context, 10);
            Look.add(box, Look.text(context, Rules.minutes(leisure.used) + " gastados de " + Rules.minutes(leisure.total) + ". Trabaja y ganarás minutos.", 15, Look.DIM, false), 6);
        }
        Look.add(box, Look.quote(context, phrase), 30);
        Look.add(box, Look.button(context, "Vuelvo a lo mío", true, this::hide), 34);

        ScrollView scroll = new ScrollView(context);
        scroll.setFillViewport(true);
        box.setGravity(Gravity.CENTER_VERTICAL);
        scroll.addView(box);
        FrameLayout all = new FrameLayout(context) {
            @Override
            public boolean dispatchKeyEvent(KeyEvent event) {
                if (event.getKeyCode() != KeyEvent.KEYCODE_BACK) return super.dispatchKeyEvent(event);
                if (event.getAction() == KeyEvent.ACTION_UP) hide();
                return true;
            }
        };
        all.setBackgroundColor(Look.BACK);
        all.addView(scroll, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        return all;
    }
}
