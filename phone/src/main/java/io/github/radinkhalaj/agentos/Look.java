package io.github.radinkhalaj.agentos;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** The few things our own two screens are made of. */
final class Look {
    private Look() { }

    static int dp(Activity a, int n) { return Math.round(n * a.getResources().getDisplayMetrics().density); }

    static LinearLayout page(Activity a) {
        LinearLayout page = new LinearLayout(a);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(a, 24), dp(a, 32), dp(a, 24), dp(a, 32));
        ScrollView scroll = new ScrollView(a);
        scroll.addView(page);
        a.setContentView(scroll);
        return page;
    }

    static <V extends View> V add(LinearLayout page, V view, int above) {
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        at.topMargin = dp((Activity) page.getContext(), above);
        page.addView(view, at);
        return view;
    }

    static TextView text(Activity a, String text, int size, boolean soft) {
        TextView t = new TextView(a);
        t.setText(text);
        t.setTextSize(size);
        t.setTextColor(a.getColor(soft ? R.color.soft : R.color.ink));
        t.setLineSpacing(0, 1.15f);
        return t;
    }

    static Button button(Activity a, String text, boolean main, Runnable then) {
        Button b = new Button(a);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setMinHeight(dp(a, 48));
        if (main) {
            b.setBackgroundTintList(ColorStateList.valueOf(a.getColor(R.color.go)));
            b.setTextColor(a.getColor(R.color.bg));
        }
        b.setOnClickListener(v -> then.run());
        return b;
    }
}
