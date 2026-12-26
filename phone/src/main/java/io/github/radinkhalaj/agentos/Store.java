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

/** What the app remembers. The API keys and the session links are encrypted with a key that never leaves the phone's secure hardware. */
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

    synchronized List<Account> accounts() {
        List<Account> out = new ArrayList<>();
        try {
            JSONArray all = new JSONArray(get("accounts"));
            for (int i = 0; i < all.length(); i++) out.add(Account.from(all.getJSONObject(i)));
        } catch (JSONException e) {
            // none yet
        }
        return out;
    }

    private void accounts(List<Account> all) {
        JSONArray out = new JSONArray();
        try {
            for (Account a : all) out.put(a.json());
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        put("accounts", out.length() == 0 ? "" : out.toString());
    }

    /** One account for each provider, and for other services one for each address. */
    synchronized void keep(Account a) {
        List<Account> all = accounts();
        int at = 0;
        while (at < all.size() && !(all.get(at).provider.equals(a.provider) && (!a.provider.equals("other") || all.get(at).base.equals(a.base)))) at++;
        if (at < all.size()) all.set(at, a); else all.add(a);
        accounts(all);
    }

    synchronized void drop(Account a) {
        List<Account> all = accounts();
        all.removeIf(o -> o.provider.equals(a.provider) && o.base.equals(a.base));
        accounts(all);
    }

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

    /** The session whose page is open. "" once they leave the page themselves. */
    synchronized void inside(String link) { put("inside", link); }

    /** The session to go back into after Android ended the app, which it does with every app that was using a service it restarts.
        Not over and over, in case the page is what ends it. */
    synchronized String back() {
        long now = System.currentTimeMillis(), last = prefs.getLong("back", 0);
        String link = get("inside");
        if (link.isEmpty() || now >= last && now - last < 10_000) return "";
        prefs.edit().putLong("back", now).apply();
        return link;
    }

    synchronized void forget(String link) {
        List<JSONObject> all = sessions();
        all.removeIf(s -> is(s, link));
        sessions(all);
    }
}
