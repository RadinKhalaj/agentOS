package io.github.radinkhalaj.agentos;

import android.app.Activity;
import android.app.AlertDialog;
import android.annotation.SuppressLint;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.Map;
import org.json.JSONException;

/** Where the API key is entered. This screen is the app's own, never the host's. */
public final class Keys extends Activity {
    private final Map<String, CheckBox> boxes = new LinkedHashMap<>();

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE);
        Store store = new Store(this);
        boolean have = !store.apiKey().isEmpty();
        LinearLayout page = Look.page(this);
        Look.add(page, Look.text(this, "Your own Claude", 28, false), 0);
        Look.add(page, Look.text(this, "What you ask for in a session is then done by Claude from this phone, and your Claude Console account pays for it. If a teammate or the host "
            + "has no Claude of their own, theirs is done with it too.\n\nThe key stays on this phone, encrypted. It is only sent to api.anthropic.com. You can make one at "
            + "platform.claude.com. A Claude subscription can't be used here. For that, press Connect my Claude in your browser.", 16, true), 8);
        EditText key = Look.add(page, new EditText(this), 20);
        key.setHint(have ? "Saved. Enter another one to replace it" : "API key (sk-ant-...)");
        key.setSingleLine(true);
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setImportantForAutofill(android.view.View.IMPORTANT_FOR_AUTOFILL_NO);
        Look.add(page, Look.text(this, "Models to use", 18, false), 24);
        for (Claude.Model m : Claude.MODELS) {
            CheckBox b = Look.add(page, new CheckBox(this), 4);
            b.setText(m.title + ": " + m.about);
            b.setTextSize(16);
            b.setMinHeight(Look.dp(this, 48));
            b.setChecked(store.models().contains(m));
            boxes.put(m.name, b);
        }
        Button[] save = new Button[1];
        save[0] = Look.add(page, Look.button(this, "Save", true, () -> {
            StringBuilder on = new StringBuilder();
            for (Map.Entry<String, CheckBox> b : boxes.entrySet()) if (b.getValue().isChecked()) on.append(on.length() == 0 ? "" : ",").append(b.getKey());
            if (on.length() == 0) {
                say("Choose at least one model.");
                return;
            }
            String typed = key.getText().toString().trim();
            if (typed.isEmpty() && !have) {
                say("Enter your API key first.");
                return;
            }
            if (typed.isEmpty()) {
                done(store, on.toString(), "");
                return;
            }
            save[0].setEnabled(false);
            save[0].setText("Checking the key...");
            new Thread(() -> {
                String wrong = "";
                try {
                    Claude.check(Claude.API, typed);
                } catch (Claude.Failed e) {
                    wrong = e.kind.equals("auth") ? "That key doesn't work. Check that you copied all of it." : e.getMessage();
                } catch (IOException | JSONException | IllegalArgumentException e) {
                    wrong = "The key couldn't be checked. Look at the internet connection and try again.";
                }
                String why = wrong;
                runOnUiThread(() -> {
                    if (why.isEmpty()) {
                        done(store, on.toString(), typed);
                    } else {
                        save[0].setEnabled(true);
                        save[0].setText("Save");
                        say(why);
                    }
                });
            }).start();
        }), 20);
        if (have) {
            Look.add(page, Look.button(this, "Remove the key from this phone", false, () -> {
                store.apiKey("");
                Work.again(this);
                finish();
            }), 6);
        }
    }

    @SuppressLint("BatteryLife")  // it works for people while the screen is off, which is what this is for
    private void done(Store store, String models, String key) {
        store.models(models);
        if (!key.isEmpty()) store.apiKey(key);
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
