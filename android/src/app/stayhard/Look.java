package app.stayhard;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.SpannableString;
import android.text.style.ForegroundColorSpan;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Los colores y las piezas de STAY HARD, iguales que en el panel y en la página de bloqueo. */
final class Look {
    static final int BACK = 0xff070708, PANEL = 0xff111113, TEXT = 0xfff4f4f4, DIM = 0xff9a9aa1, RED = 0xffe10600, DEEP = 0xff3a0a08;

    private Look() {}

    static int dp(Context c, float n) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n, c.getResources().getDisplayMetrics()));
    }

    static LinearLayout column(Context c) {
        LinearLayout box = new LinearLayout(c);
        box.setOrientation(LinearLayout.VERTICAL);
        return box;
    }

    static TextView text(Context c, CharSequence what, float sp, int color, boolean strong) {
        TextView t = new TextView(c);
        t.setText(what);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.12f);
        if (strong) t.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        return t;
    }

    static TextView brand(Context c, float sp) {
        SpannableString words = new SpannableString("STAY HARD");
        words.setSpan(new ForegroundColorSpan(RED), 5, 9, 0);
        TextView t = text(c, words, sp, TEXT, true);
        t.setTypeface(Typeface.create("sans-serif-black", Typeface.NORMAL));
        t.setLineSpacing(0, 0.95f);
        return t;
    }

    static Button button(Context c, String what, boolean strong, Runnable press) {
        Button b = new Button(c);
        b.setText(what);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTextColor(strong ? Color.WHITE : TEXT);
        b.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        b.setMinHeight(dp(c, 52));
        b.setStateListAnimator(null);
        GradientDrawable back = new GradientDrawable();
        back.setColor(strong ? RED : PANEL);
        back.setStroke(dp(c, 2), RED);
        b.setBackground(back);
        b.setPadding(dp(c, 18), 0, dp(c, 18), 0);
        b.setOnClickListener(v -> press.run());
        return b;
    }

    static void add(LinearLayout box, View child, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(box.getContext(), top);
        box.addView(child, p);
    }

    /** Una frase con su raya roja a la izquierda. */
    static View quote(Context c, String phrase) {
        LinearLayout row = new LinearLayout(c);
        View line = new View(c);
        line.setBackgroundColor(RED);
        row.addView(line, new LinearLayout.LayoutParams(dp(c, 4), ViewGroup.LayoutParams.MATCH_PARENT));
        TextView t = text(c, phrase.toUpperCase(java.util.Locale.ROOT), 18, TEXT, true);
        t.setPadding(dp(c, 14), dp(c, 6), 0, dp(c, 6));
        t.setGravity(Gravity.CENTER_VERTICAL);
        row.addView(t);
        return row;
    }
}
