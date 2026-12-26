package io.github.radinkhalaj.agentos;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.IBinder;
import android.os.PowerManager;
import java.io.IOException;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Keeps us in the session while the phone does something else: does our work with our API keys, and says when we are needed. */
public final class Work extends Service {
    private static final String LEAVE = "leave", AGAIN = "again";
    private static volatile String current = "";  // the session we are in

    /** One stay in a session. Everything that belongs to it stops with it. */
    private final class Stay {
        final Host host;
        volatile boolean over;
        volatile Lender lender;
        Thread watching, working;

        Stay(Host host) { this.host = host; }

        void begin() {
            Store store = new Store(Work.this);
            List<Account> accounts = store.accounts();
            watching = new Thread(this::watch, "watch");
            watching.start();
            if (accounts.isEmpty()) return;
            Lender l = lender = new Lender(host, accounts, text -> { if (!over) status(text); });
            working = new Thread(() -> {
                try {
                    l.run();
                } catch (Host.Refused e) {
                    if (!over) status("Connected. The host's agents work for you: " + e.getMessage());
                } catch (InterruptedException e) {
                    // it is over
                }
            }, "lend");
            working.start();
        }

        void end() {
            over = true;
            if (watching == null) return;  // we hadn't joined yet
            watching.interrupt();
            Lender l = lender;
            if (l == null) return;
            working.interrupt();
            new Thread(() -> { l.stop(); l.leave(); }).start();
        }

        /** Tells us what matters, unless we are looking at the page already. */
        void watch() {
            String was = null;
            int said = 0;
            boolean lost = false;
            while (!over) {
                try {
                    JSONObject d = host.get("/api/state?since=1000000000"), s = d.getJSONObject("state");
                    String who = d.optString("host"), now = s.optString("status");
                    JSONArray chat = s.optJSONArray("chat");
                    int n = chat == null ? 0 : chat.length();
                    if (was == null) {
                        new Store(Work.this).know(host.url(), "host", who);
                        if (lender == null) status("Connected to " + who + "'s session");
                    } else if (!Session.visible) {
                        if (!now.equals(was) && now.equals("approval")) tell("The plan is ready", "Look at it and approve it, or ask for changes.");
                        else if (!now.equals(was) && now.equals("done")) tell("The project is finished", s.optString("result"));
                        else if (!now.equals(was) && now.equals("partial")) tell("The run is over, but not everything worked", s.optString("result"));
                        else if (n > said && n > 0 && chat.getJSONObject(n - 1).optString("who").equals("orchestrator")) tell("Orchestrator", chat.getJSONObject(n - 1).optString("text"));
                    }
                    if (lost && lender == null) status("Connected to " + who + "'s session");
                    lost = false;
                    was = now;
                    said = n;
                } catch (Host.Refused e) {
                    if (over) return;
                    new Store(Work.this).know(host.url(), "own", "");
                    tell("You are out of the session", e.getMessage());
                    leave();
                    return;
                } catch (IOException e) {
                    if (!lost && !over && lender == null) status("Reconnecting...");
                    lost = true;
                } catch (org.json.JSONException e) {
                    // no run yet
                }
                try {
                    Thread.sleep(lost ? 15_000 : 5_000);
                } catch (InterruptedException e) {
                    return;
                }
            }
        }
    }

    private Stay stay;
    private PowerManager.WakeLock awake;

    static void start(Context c, String link) { c.startForegroundService(new Intent(c, Work.class).putExtra("link", link)); }

    /** The keys or the models changed. */
    static void again(Context c) {
        if (!current.isEmpty()) c.startForegroundService(new Intent(c, Work.class).setAction(AGAIN));
    }

    @Override public void onCreate() {
        super.onCreate();
        NotificationManager all = getSystemService(NotificationManager.class);
        all.createNotificationChannel(new NotificationChannel("work", "Connection to the session", NotificationManager.IMPORTANCE_LOW));
        all.createNotificationChannel(new NotificationChannel("news", "When you are needed", NotificationManager.IMPORTANCE_HIGH));
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "agentos:work");
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        startForeground(1, ongoing("Connecting..."), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        String action = String.valueOf(intent.getAction());
        String link = AGAIN.equals(action) ? current : intent.getStringExtra("link");
        if (LEAVE.equals(action) || link == null || link.isEmpty()) {
            leave();
            return START_NOT_STICKY;
        }
        if (stay != null && !stay.over && link.equals(current) && !AGAIN.equals(action)) {  // the page was only opened again
            status("Connected");
            return START_NOT_STICKY;
        }
        if (stay != null) stay.end();
        current = link;
        try {
            Host host = new Host(link);
            stay = new Stay(host);
            // A shared link only lets us in. Work starts once the page has joined and we have an address of our own.
            boolean own = false;
            for (JSONObject s : new Store(this).sessions()) own |= link.equals(s.optString("own"));
            if (!own) {
                stay.over = true;
                status("Joining...");
                return START_NOT_STICKY;
            }
            if (!awake.isHeld()) awake.acquire(12 * 3600_000L);
            stay.begin();
        } catch (Host.Refused e) {
            leave();
        }
        return START_NOT_STICKY;
    }

    private void leave() {
        current = "";
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override public void onDestroy() {
        if (stay != null && !stay.over) stay.end();
        if (awake.isHeld()) awake.release();
        current = "";
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    private PendingIntent page() {
        return PendingIntent.getActivity(this, 0, new Intent(this, Session.class).putExtra("link", current).setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification ongoing(String text) {
        PendingIntent leave = PendingIntent.getService(this, 1, new Intent(this, Work.class).setAction(LEAVE), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "work").setSmallIcon(R.drawable.small).setContentTitle("AgentOS").setContentText(text).setOngoing(true)
            .setContentIntent(page()).addAction(new Notification.Action.Builder(null, "Leave the session", leave).build()).build();
    }

    private void status(String text) { getSystemService(NotificationManager.class).notify(1, ongoing(text)); }

    private void tell(String title, String text) {
        getSystemService(NotificationManager.class).notify(2, new Notification.Builder(this, "news").setSmallIcon(R.drawable.small).setContentTitle(title).setContentText(text)
            .setStyle(new Notification.BigTextStyle().bigText(text)).setAutoCancel(true).setContentIntent(page()).build());
    }
}
