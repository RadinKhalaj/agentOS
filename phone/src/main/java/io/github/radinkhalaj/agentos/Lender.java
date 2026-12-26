package io.github.radinkhalaj.agentos;

import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Does the work the host asks for, with this phone's API keys. The keys themselves never go to the host. Like `Lender` in lend.py. */
final class Lender {
    interface Say { void say(String text); }

    private final Host host;
    private final Map<String, Account> accounts = new LinkedHashMap<>();  // by agent
    private final Map<String, Account.Model> models = new LinkedHashMap<>();
    private final Say say;
    private final Map<String, Brain> jobs = new ConcurrentHashMap<>();
    private volatile boolean stopped;

    Lender(Host host, List<Account> all, Say say) {
        this.host = host; this.say = say;
        for (Account a : all) {
            for (Account.Model m : a.models) {
                if (models.putIfAbsent(m.name, m) == null) accounts.put(m.name, a);
            }
        }
    }

    void stop() {
        stopped = true;
        for (Brain b : jobs.values()) b.stop();
    }

    /** Until stopped. Throws when the host says no, or our access ended. */
    void run() throws Host.Refused, InterruptedException {
        JSONArray agents = new JSONArray();
        JSONObject offer = new JSONObject();
        try {
            for (Account.Model m : models.values()) {
                agents.put(new JSONObject().put("name", m.name).put("cli", "phone").put("model", m.id).put("max_parallel", 2)
                    .put("good_at", m.about + ". On a phone, so it can't run commands"));
            }
            offer.put("agents", agents).put("plain", true);
            post("/api/lend/offer", offer);
            say.say(accounts.size() == 1 ? "1 model works for you here" : accounts.size() + " models work for you here");
            while (!stopped) {
                JSONObject d = post("/api/lend/next", new JSONObject());
                if (d == null) break;
                if (!d.has("job")) {  // the host was away for so long that it forgot us
                    post("/api/lend/offer", offer);
                } else if (!d.isNull("job")) {
                    JSONObject job = d.getJSONObject("job");
                    new Thread(() -> work(job), "job").start();
                }
            }
        } catch (JSONException e) {
            throw new Host.Refused("The host's version of AgentOS doesn't fit this app. Update both.");
        } finally {
            stop();
        }
    }

    void leave() {
        try {
            host.post("/api/lend/leave", new JSONObject());
        } catch (IOException | Host.Refused e) {
            // it notices by itself after a while
        }
    }

    /** Keeps trying through a bad connection. Null once stopped. */
    private JSONObject post(String path, JSONObject body) throws Host.Refused, InterruptedException {
        for (int pause = 1; !stopped; pause = Math.min(pause * 2, 20)) {
            try {
                return host.post(path, body);
            } catch (IOException e) {
                if (pause == 1) say.say("Reconnecting...");
                Thread.sleep(pause * 1000L);
            }
        }
        return null;
    }

    private void work(JSONObject job) {
        String id = job.optString("id");
        List<Object[]> events = new ArrayList<>();
        JSONObject result = new JSONObject();
        Thread teller = null;
        try {
            Account.Model model = models.get(job.optString("agent"));
            if (model == null) {
                result.put("ok", false).put("kind", "missing").put("error", "not one of the agents on offer");
            } else {
                Brain brain = accounts.get(model.name).brain(model);
                jobs.put(id, brain);
                if (stopped) brain.stop();
                teller = new Thread(() -> tell(id, brain, events), "teller");
                teller.start();
                say.say(model.title + " is working for you");
                boolean readonly = job.getBoolean("readonly");
                Project files = new Project(job.getJSONArray("files"));
                try {
                    long until = System.currentTimeMillis() + (long) (Math.min(job.getDouble("timeout"), 6 * 3600) * 1000);
                    JSONObject data = brain.work(job.getString("prompt"), job.isNull("effort") ? "" : job.optString("effort"), job.optJSONObject("schema"), files, readonly, until,
                        (kind, text) -> { synchronized (events) { events.add(new Object[] {kind, text}); } });
                    result.put("ok", true).put("data", data == null ? JSONObject.NULL : data);
                } catch (Brain.Failed e) {
                    result.put("ok", false).put("kind", e.kind).put("error", e.getMessage());
                }
                result.put("text", brain.text).put("cost", brain.cost).put("tokens", brain.tokens);
                if (!readonly) result.put("files", files.changes());  // also when it failed: half the work is better than none
                say.say(result.getBoolean("ok") ? model.title + " finished" : model.title + " stopped: " + result.getString("error"));
            }
        } catch (Exception e) {
            result = new JSONObject();
            try {
                result.put("ok", false).put("kind", "crash").put("error", "the app couldn't handle this: " + e);
            } catch (JSONException impossible) {
                throw new IllegalStateException(impossible);
            }
        }
        jobs.remove(id);
        try {
            if (teller != null) {
                teller.interrupt();
                teller.join();
            }
            post("/api/lend/report", new JSONObject().put("job", id).put("events", take(events)).put("result", result));
        } catch (JSONException | Host.Refused | InterruptedException e) {
            // the main loop hears the same
        }
    }

    private static JSONArray take(List<Object[]> events) throws JSONException {
        JSONArray out = new JSONArray();
        synchronized (events) {
            for (Object[] e : events) out.put(new JSONArray().put(e[0]).put(e[1]));
            events.clear();
        }
        return out;
    }

    /** What it is doing, every second. The host says here if it isn't needed any more. */
    private void tell(String id, Brain brain, List<Object[]> events) {
        try {
            while (jobs.containsKey(id)) {
                Thread.sleep(1000);
                JSONObject d = post("/api/lend/report", new JSONObject().put("job", id).put("events", take(events)));
                if (d != null && d.optBoolean("cancel")) {
                    brain.stop();
                    return;
                }
            }
        } catch (InterruptedException e) {
            // it is done
        } catch (JSONException | Host.Refused e) {
            brain.stop();
        }
    }
}
