package io.github.radinkhalaj.agentos;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputType;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import org.json.JSONObject;

/** The first screen: open a session from its link, or go back to one. */
public final class Main extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state == null) {
            shared(getIntent());
            return;
        }
        String link = new Store(this).back();
        if (!link.isEmpty()) open(link);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        shared(intent);
    }

    private void shared(Intent intent) {
        if (Intent.ACTION_SEND.equals(intent.getAction()) && intent.getStringExtra(Intent.EXTRA_TEXT) != null) open(intent.getStringExtra(Intent.EXTRA_TEXT));
    }

    @Override protected void onResume() {
        super.onResume();
        show();
    }

    private void show() {
        Store store = new Store(this);
        LinearLayout page = Look.page(this);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.icon);
        page.addView(logo, Look.dp(this, 72), Look.dp(this, 72));
        Look.add(page, Look.text(this, "AgentOS", 28, false), 12);
        Look.add(page, Look.text(this, "Take part in a session from your phone. Ask whoever runs it to press Share and send you the link.", 16, true), 4);
        EditText link = Look.add(page, new EditText(this), 20);
        link.setHint("Session link");
        link.setSingleLine(true);
        link.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        Look.add(page, Look.button(this, "Open session", true, () -> open(link.getText().toString())), 8);
        if (!store.sessions().isEmpty()) Look.add(page, Look.text(this, "Your sessions", 18, false), 28);
        for (JSONObject s : store.sessions()) {
            String host = s.optString("host"), it = s.optString("shared");
            android.widget.Button b = Look.add(page, Look.button(this, host.isEmpty() ? it.replaceAll("^https?://|/?#.*", "") : host + "'s session", false, () -> open(it)), 6);
            b.setOnLongClickListener(v -> {
                new AlertDialog.Builder(this).setMessage("Remove this session from the list?").setNegativeButton("Cancel", null)
                    .setPositiveButton("Remove", (d, w) -> { store.forget(it); show(); }).show();
                return true;
            });
        }
        Look.add(page, Look.text(this, "Your own models", 18, false), 28);
        StringBuilder mine = new StringBuilder();
        for (Account a : store.accounts()) for (Account.Model m : a.models) mine.append(mine.length() == 0 ? "" : ", ").append(m.title);
        Look.add(page, Look.text(this, mine.length() == 0 ? "With an API key from OpenAI, Google, Anthropic, xAI or another service, its models work for you from this phone. Without one, the host's agents do what you ask for."
            : "What you ask for is done with " + mine + ".", 16, true), 4);
        Look.add(page, Look.button(this, mine.length() == 0 ? "Add an API key" : "Change API keys or models", false, () -> startActivity(new Intent(this, Keys.class))), 8);
    }

    private void open(String text) {
        try {
            String link = new Host(text).url();
            startActivity(new Intent(this, Session.class).putExtra("link", new Store(this).open(link)));
        } catch (Host.Refused e) {
            new AlertDialog.Builder(this).setMessage(e.getMessage()).setPositiveButton("OK", null).show();
        }
    }
}
