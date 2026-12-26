package io.github.radinkhalaj.agentos;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONException;
import org.json.JSONObject;

/** A connection to the computer that runs the session, from the link they shared. Like `Link` in lend.py. */
final class Host {
    /** The host answered, and the answer is no. */
    static final class Refused extends Exception {
        Refused(String why) { super(why); }
    }

    private static final Pattern LINK = Pattern.compile("(https?://[^/#\\s]+)/?#([\\w-]+(?:\\.([0-9a-f]{32}))?)");
    private static final Pattern LOCAL = Pattern.compile("http://(127\\.0\\.0\\.1|localhost):.*");

    final String base, token, pin;
    private final SSLSocketFactory pinned;

    Host(String text) throws Refused {
        Matcher m = LINK.matcher(text);  // it may be shared with some words around it
        if (!m.find()) throw new Refused("That isn't a link from AgentOS's Share button.");
        base = m.group(1);
        token = m.group(2);
        pin = m.group(3) == null ? "" : m.group(3);
        if (!base.startsWith("https://") && !LOCAL.matcher(base).matches()) throw new Refused("That link isn't encrypted.");
        pinned = pin.isEmpty() ? null : trustOnly(pin);
    }

    String url() { return base + "/#" + token; }

    static boolean matches(String pin, byte[] certificate) {
        try {
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(certificate)) hex.append(String.format("%02x", b));
            return pin.length() == 32 && hex.toString().startsWith(pin);
        } catch (GeneralSecurityException e) {
            return false;
        }
    }

    /** The host's own certificate isn't signed by anyone, but the link says which one it is. */
    private static SSLSocketFactory trustOnly(String pin) {
        TrustManager only = new X509TrustManager() {
            @Override public void checkClientTrusted(X509Certificate[] chain, String type) throws CertificateException {
                throw new CertificateException("not used");
            }
            @Override public void checkServerTrusted(X509Certificate[] chain, String type) throws CertificateException {
                if (chain.length == 0 || !matches(pin, chain[0].getEncoded())) {
                    throw new CertificateException("this isn't the computer the link is for");
                }
            }
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        };
        try {
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(null, new TrustManager[] {only}, null);
            return context.getSocketFactory();
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    JSONObject post(String path, JSONObject body) throws IOException, Refused { return call(path, body); }

    JSONObject get(String path) throws IOException, Refused { return call(path, null); }

    private JSONObject call(String path, JSONObject body) throws IOException, Refused {
        URL url = new URL(base + path);
        HttpURLConnection c = (HttpURLConnection) (pinned == null ? url.openConnection() : url.openConnection(Proxy.NO_PROXY));
        if (pinned != null) {
            ((HttpsURLConnection) c).setSSLSocketFactory(pinned);
            ((HttpsURLConnection) c).setHostnameVerifier((name, session) -> true);  // the certificate itself was checked
        }
        try {
            c.setConnectTimeout(15_000);
            c.setReadTimeout(60_000);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("X-Token", token);
            c.setRequestProperty("User-Agent", "agentos");
            if (body != null) {
                byte[] data = body.toString().getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(data.length);
                c.getOutputStream().write(data);
            }
            int code = c.getResponseCode();
            String text = read(code < 400 ? c.getInputStream() : c.getErrorStream());
            if (code == 200) return new JSONObject(text);
            if (code != 400 && code != 403 && code != 404 && code != 409 && code != 413) throw new IOException("HTTP " + code);
            String why;
            try {
                why = new JSONObject(text).getString("error");
            } catch (JSONException e) {
                why = "HTTP " + code;
            }
            throw new Refused(why.equals("bad token") ? "The host ended your access, or the link is old." : why);
        } catch (JSONException e) {
            throw new IOException("that wasn't an answer from AgentOS", e);
        } finally {
            c.disconnect();
        }
    }

    static String read(InputStream in) throws IOException {
        if (in == null) return "";
        try (InputStream from = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] part = new byte[16_384];
            for (int n; (n = from.read(part)) > 0; ) out.write(part, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }
}
