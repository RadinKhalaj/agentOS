package io.github.radinkhalaj.agentos;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.ViewGroup;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import java.security.cert.CertificateEncodingException;
import java.security.cert.X509Certificate;

/**
 * The session's page. It comes from the host's computer, so it gets nothing from us: no script can call into the app, and the
 * API key is only entered and used outside it.
 */
public final class Session extends Activity {
    private WebView web;
    private Host host;
    private boolean gone;  // the page's process, and with it `web`
    private static long lastGone = -60_000;
    static volatile boolean visible;

    @SuppressLint("SetJavaScriptEnabled")
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.bg));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setUserAgentString(web.getSettings().getUserAgentString() + " AgentOSPhone");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new Page());
        setContentView(web, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        go(getIntent());
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String link = intent.getStringExtra("link");
        if (link != null && (host == null || !link.equals(host.url()))) go(intent);
    }

    private void go(Intent intent) {
        try {
            host = new Host(String.valueOf(intent.getStringExtra("link")));
        } catch (Host.Refused e) {
            finish();
            return;
        }
        web.loadUrl("about:blank");  // otherwise only the part after # changes, and the page stays
        web.loadUrl(host.url());
        Work.start(this, host.url());
        new Store(this).inside(host.url());
    }

    @Override protected void onPause() {
        if (isFinishing()) new Store(this).inside("");  // they went back
        super.onPause();
    }

    @Override protected void onStart() { super.onStart(); visible = true; }

    @Override protected void onStop() { visible = false; super.onStop(); }

    @Override protected void onDestroy() { web.destroy(); super.onDestroy(); }

    private final class Page extends WebViewClient {
        private boolean ours(Uri u) { return host.base.equals(u.getScheme() + "://" + u.getEncodedAuthority()); }

        @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest r) {
            Uri u = r.getUrl();
            if (ours(u)) return false;
            if (r.hasGesture() && "agentos".equals(u.getScheme()) && "keys".equals(u.getHost())) {
                startActivity(new Intent(Session.this, Keys.class));
            } else if (r.hasGesture() && ("https".equals(u.getScheme()) || "http".equals(u.getScheme()))) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (ActivityNotFoundException e) {
                    // no browser
                }
            }
            return true;
        }

        /** After joining, the page's address has our own key for this session instead of the shared one. */
        @Override public void doUpdateVisitedHistory(WebView view, String url, boolean reload) {
            try {
                Host now = new Host(url);
                if (!now.base.equals(host.base) || now.token.equals(host.token)) return;
                new Store(Session.this).know(host.url(), "own", now.url());
                new Store(Session.this).inside(now.url());
                host = now;
                Work.start(Session.this, now.url());
            } catch (Host.Refused e) {
                // about:blank
            }
        }

        /** On the same Wi-Fi the host uses a certificate of its own. The link says which. */
        @SuppressLint("WebViewClientOnReceivedSslError")
        @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            X509Certificate c = error.getCertificate().getX509Certificate();
            try {
                if (c != null && ours(Uri.parse(error.getUrl())) && Host.matches(host.pin, c.getEncoded())) {
                    handler.proceed();
                    return;
                }
            } catch (CertificateEncodingException e) {
                // not a match
            }
            handler.cancel();
            sorry("This isn't the computer the link is for. Someone on the network may be listening in, or the session was shared again. Ask for a new link.");
        }

        /** Android ends the page's process when memory runs low, and the whole app with it if nobody minds. So start the page again. */
        @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            long now = SystemClock.elapsedRealtime();
            boolean again = now - lastGone < 30_000;
            lastGone = now;
            gone = true;
            setIntent(getIntent().putExtra("link", host.url()));
            if (again) sorry("This phone keeps closing the page, probably because it's short of memory. Closing other apps may help.");
            else recreate();
            return true;
        }

        @Override public void onReceivedError(WebView view, WebResourceRequest r, WebResourceError error) {
            if (r.isForMainFrame() && ours(r.getUrl())) {
                sorry(host.pin.isEmpty() ? "The host can't be reached. Their session may have ended."
                    : "The host can't be reached. This link only works on the same Wi-Fi as the host, while their session is open.");
            }
        }
    }

    private void sorry(String why) {
        if (isFinishing()) return;
        LinearLayout page = Look.page(this);
        Look.add(page, Look.text(this, "No connection", 24, false), 24);
        Look.add(page, Look.text(this, why, 16, true), 8);
        Look.add(page, Look.button(this, "Try again", true, () -> {
            if (gone) {
                recreate();
                return;
            }
            setContentView(web);
            web.loadUrl("about:blank");
            web.loadUrl(host.url());
        }), 20);
        Look.add(page, Look.button(this, "Back", false, this::finish), 6);
    }
}
