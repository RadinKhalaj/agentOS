package io.github.radinkhalaj.agentos;

import android.app.Activity;
import android.app.AlertDialog;
import android.annotation.SuppressLint;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONException;

/** Where API keys are entered: first who it is with, then the key and the models. This screen is the app's own, never the host's. */
public final class Keys extends Activity {
    private static final int SHOWN = 30;
    private Store store;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE);
        store = new Store(this);
        if (getIntent().hasExtra("provider")) one(getIntent().getStringExtra("provider"), String.valueOf(getIntent().getStringExtra("base")));
    }

    @Override protected void onResume() {
        super.onResume();
        if (!getIntent().hasExtra("provider")) all();
    }

    private void all() {
        LinearLayout page = Look.page(this);
        Look.add(page, Look.text(this, "Your own models", 28, false), 0);
        Look.add(page, Look.text(this, "What you ask for in a session is then done from this phone, on your account with the services you add. If a teammate or the host doesn't have "
            + "one of these models, theirs is done with it too.\n\nKeys stay on this phone, encrypted. Each is only sent to its own service.\n\nA Claude or ChatGPT subscription "
            + "can't be used here. For that, press Connect my agents in your browser.", 16, true), 8);
        List<Account> mine = store.accounts();
        if (!mine.isEmpty()) Look.add(page, Look.text(this, "In use", 18, false), 24);
        for (Account a : mine) {
            StringBuilder models = new StringBuilder();
            for (Account.Model m : a.models) models.append(models.length() == 0 ? "" : ", ").append(m.title);
            Look.add(page, Look.button(this, a.title() + ": " + models, false, () -> open(a.provider, a.base)), 6);
        }
        Look.add(page, Look.text(this, mine.isEmpty() ? "Add a key from" : "Add another", 18, false), 24);
        for (Account.Provider p : Account.PROVIDERS) {
            boolean have = false;
            for (Account a : mine) have |= a.provider.equals(p.id) && !p.id.equals("other");
            if (!have) Look.add(page, Look.button(this, p.title, false, () -> open(p.id, "")), 6);
        }
    }

    private void open(String provider, String base) { startActivity(new Intent(this, Keys.class).putExtra("provider", provider).putExtra("base", base)); }

    private EditText field(LinearLayout page, String hint, int type, int above) {
        EditText e = Look.add(page, new EditText(this), above);
        e.setHint(hint);
        e.setSingleLine(true);
        e.setInputType(InputType.TYPE_CLASS_TEXT | type);
        e.setImportantForAutofill(android.view.View.IMPORTANT_FOR_AUTOFILL_NO);
        return e;
    }

    private void one(String provider, String base) {
        Account.Provider p = Account.provider(provider);
        Account found = null;
        for (Account a : store.accounts()) if (a.provider.equals(provider) && a.base.equals(base)) found = a;
        Account have = found;
        boolean other = p.id.equals("other");
        LinearLayout page = Look.page(this);
        Look.add(page, Look.text(this, have == null ? p.title : have.title(), 28, false), 0);
        Look.add(page, Look.text(this, other ? "Any service with an API like OpenAI's works (Chat Completions, with tools). Its documentation gives the address, which often ends in /v1."
            : "You can make a key at " + p.site + ". It is only sent to " + p.base.replaceAll("^https://|/.*", "") + ".", 16, true), 8);
        EditText address = other && have == null ? field(page, "Address (https://...)", InputType.TYPE_TEXT_VARIATION_URI, 20) : null;
        EditText key = field(page, have != null ? "Saved. Enter another one to replace it" : p.hint.isEmpty() ? "API key" : "API key (" + p.hint + ")", InputType.TYPE_TEXT_VARIATION_PASSWORD, 20);
        LinearLayout models = new LinearLayout(this);
        models.setOrientation(LinearLayout.VERTICAL);
        Button[] next = new Button[1];
        next[0] = Look.add(page, Look.button(this, "Continue", true, () -> {
            String typed = key.getText().toString().trim(), at = address != null ? address.getText().toString().trim().replaceAll("/+$|/chat/completions/?$", "") : have != null ? have.base : p.base;
            if (typed.isEmpty() && have == null) {
                say("Enter your API key first.");
                return;
            }
            if (!at.matches("https://[^/\\s]+\\S*")) {  // the key must not go over the network in the open
                say("The address has to start with https://");
                return;
            }
            Account a;
            try {
                a = new Account(p.id, at, typed.isEmpty() ? have.key : typed, new ArrayList<>());
            } catch (IllegalArgumentException e) {
                say("That isn't an address.");
                return;
            }
            models.removeAllViews();
            next[0].setEnabled(false);
            next[0].setText("Checking the key...");
            new Thread(() -> {
                List<String> ids = null;
                String wrong = "";
                try {
                    ids = Brain.models(a);
                } catch (Brain.Failed e) {
                    wrong = e.kind.equals("auth") ? "That key doesn't work. Check that you copied all of it.\n\n" + e.getMessage() : e.getMessage();
                } catch (IOException | JSONException | IllegalArgumentException e) {
                    wrong = "The key couldn't be checked. Look at the " + (other ? "address and the " : "") + "internet connection and try again.";
                }
                List<String> all = ids;
                String why = wrong;
                runOnUiThread(() -> {
                    next[0].setEnabled(true);
                    next[0].setText("Continue");
                    if (all == null) say(why); else choose(models, a, all, have);
                });
            }).start();
        }), 12);
        Look.add(page, models, 0);
        if (have != null) {
            Look.add(page, Look.button(this, "Remove this key from the phone", false, () -> {
                store.drop(have);
                Work.again(this);
                finish();
            }), 6);
            next[0].performClick();
        }
    }

    /** The models of a key that works. */
    private void choose(LinearLayout into, Account a, List<String> all, Account before) {
        Set<String> on = new LinkedHashSet<>();
        if (before != null) for (Account.Model m : before.models) on.add(m.id);
        if (on.isEmpty() && !all.isEmpty() && !Account.known(a.provider).isEmpty() && Account.model(a.provider, all.get(0)) == Account.known(a.provider).get(0)) on.add(all.get(0));
        Look.add(into, Look.text(this, "Models to use", 18, false), 24);
        LinearLayout list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        if (all.size() > 8 || all.isEmpty()) {
            EditText find = field(into, all.isEmpty() ? "Name of the model" : "Search " + all.size() + " models", InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS, 4);
            find.addTextChangedListener(new TextWatcher() {
                @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) { }
                @Override public void onTextChanged(CharSequence s, int a, int b, int c) { }
                @Override public void afterTextChanged(Editable s) { show(list, a.provider, all, on, s.toString().trim()); }
            });
        }
        Look.add(into, list, 0);
        show(list, a.provider, all, on, "");
        Look.add(into, Look.button(this, "Save", true, () -> {
            if (on.isEmpty()) {
                say("Choose at least one model.");
                return;
            }
            store.keep(new Account(a.provider, a.base, a.key, new ArrayList<>(on)));
            done();
        }), 16);
    }

    private void show(LinearLayout list, String provider, List<String> all, Set<String> on, String find) {
        list.removeAllViews();
        Set<String> some = new LinkedHashSet<>(on);
        int more = 0;
        for (String id : all) {
            if (!id.toLowerCase().contains(find.toLowerCase()) && !Account.model(provider, id).title.toLowerCase().contains(find.toLowerCase())) continue;
            if (some.size() < SHOWN + on.size()) some.add(id); else more++;
        }
        if (all.isEmpty() && !find.isEmpty()) some.add(find);  // the service doesn't say what it has
        for (String id : some) {
            Account.Model m = Account.model(provider, id);
            CheckBox b = Look.add(list, new CheckBox(this), 4);
            b.setText(m.title.equals(m.id) ? m.id : m.title + ": " + m.about);
            b.setTextSize(16);
            b.setMinHeight(Look.dp(this, 48));
            b.setChecked(on.contains(id));
            b.setOnCheckedChangeListener((v, checked) -> { if (checked) on.add(id); else on.remove(id); });
        }
        if (more > 0) Look.add(list, Look.text(this, "And " + more + " more. Search to find them.", 14, true), 8);
    }

    @SuppressLint("BatteryLife")  // it works for people while the screen is off, which is what this is for
    private void done() {
        Work.again(this);
        if (!getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())) {
            // Otherwise Android cuts the connection a while after the screen goes off, in the middle of a task.
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
        }
        finish();
    }

    private void say(String text) {
        if (!isFinishing()) new AlertDialog.Builder(this).setMessage(text).setPositiveButton("OK", null).show();
    }
}
