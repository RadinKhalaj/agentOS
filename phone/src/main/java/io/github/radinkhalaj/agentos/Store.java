package io.github.radinkhalaj.agentos;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.List;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** What the app remembers. The API key and the session links are encrypted with a key that never leaves the phone's secure hardware. */
final class Store {
    private static final String NAME = "agentos";
    private final SharedPreferences prefs;

    Store(Context c) { prefs = c.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE); }

    private static SecretKey secret() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.getKey(NAME, null) instanceof SecretKey) return (SecretKey) ks.getKey(NAME, null);
        KeyGenerator make = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        make.init(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
        return make.generateKey();
    }

    private synchronized void put(String name, String value) {
        if (value.isEmpty()) {
            prefs.edit().remove(name).apply();
            return;
        }
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.ENCRYPT_MODE, secret());
            byte[] data = c.doFinal(value.getBytes(StandardCharsets.UTF_8));
            prefs.edit().putString(name, Base64.encodeToString(c.getIV(), Base64.NO_WRAP) + ":" + Base64.encodeToString(data, Base64.NO_WRAP)).apply();
        } catch (Exception e) {
            throw new IllegalStateException("this phone can't store secrets safely", e);
        }
    }

    private synchronized String get(String name) {
        String[] kept = prefs.getString(name, "").split(":");
        if (kept.length != 2) return "";
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, secret(), new GCMParameterSpec(128, Base64.decode(kept[0], Base64.NO_WRAP)));
            return new String(c.doFinal(Base64.decode(kept[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
        } catch (GeneralSecurityException | IllegalArgumentException e) {
            return "";  // the phone's keys were reset, so it has to be entered again
        } catch (Exception e) {
            return "";
        }
    }

    String apiKey() { return get("key"); }

    void apiKey(String key) { put("key", key); }

    List<Claude.Model> models() {
        String on = "," + prefs.getString("models", "opus") + ",";
        List<Claude.Model> out = new ArrayList<>();
        for (Claude.Model m : Claude.MODELS) if (on.contains("," + m.name + ",")) out.add(m);
        return out;
    }

    void models(String names) { prefs.edit().putString("models", names).apply(); }

    /** The latest sessions: the link that was shared, our own link once we have joined, and who hosts it. */
    synchronized List<JSONObject> sessions() {
        List<JSONObject> out = new ArrayList<>();
        try {
            JSONArray all = new JSONArray(get("sessions"));
            for (int i = 0; i < all.length(); i++) out.add(all.getJSONObject(i));
        } catch (JSONException e) {
            // none yet
        }
        return out;
    }

    private void sessions(List<JSONObject> all) {
        put("sessions", new JSONArray(all.subList(0, Math.min(8, all.size()))).toString());
    }

    private static boolean is(JSONObject s, String link) { return link.equals(s.optString("shared")) || link.equals(s.optString("own")); }

    /** The link to open for this one. Someone who has been in the session before goes back in as themselves. */
    synchronized String open(String link) {
        List<JSONObject> all = sessions();
        JSONObject it = new JSONObject();
        for (JSONObject s : all) if (is(s, link)) it = s;
        all.remove(it);
        all.add(0, it);
        try {
            if (it.length() == 0) it.put("shared", link).put("host", "");
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        sessions(all);
        return it.optString("own").isEmpty() ? link : it.optString("own");
    }

    /** We joined, or learned who the host is. */
    synchronized void know(String link, String field, String value) {
        List<JSONObject> all = sessions();
        try {
            for (JSONObject s : all) if (is(s, link)) s.put(field, value);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        sessions(all);
    }

    synchronized void forget(String link) {
        List<JSONObject> all = sessions();
        all.removeIf(s -> is(s, link));
        sessions(all);
    }
}
