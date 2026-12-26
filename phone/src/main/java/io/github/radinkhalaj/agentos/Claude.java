package io.github.radinkhalaj.agentos;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.util.List;
import java.util.TreeMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Claude's Messages API. */
final class Claude extends Brain {
    private final boolean fallback;  // another model may answer when this one's safety check declines

    Claude(Account account, Account.Model model) {
        super(account, model);
        fallback = !model.name.equals("haiku");
    }

    @Override String path() { return "/messages"; }

    @Override void head(HttpURLConnection c) { if (fallback) c.setRequestProperty("anthropic-beta", "server-side-fallback-2026-07-01"); }

    @Override JSONObject begin(String prompt, String effort, JSONObject schema, boolean readonly) throws JSONException {
        JSONObject how = new JSONObject().put("effort", effort.isEmpty() ? model.effort : effort);
        if (schema != null) how.put("format", new JSONObject().put("type", "json_schema").put("schema", schema));
        JSONArray tools = tools(readonly);
        for (int i = 0; i < tools.length(); i++) tools.getJSONObject(i).put("eager_input_streaming", true).put("input_schema", tools.getJSONObject(i).remove("parameters"));
        JSONObject ask = new JSONObject().put("model", model.id).put("max_tokens", 64_000).put("stream", true).put("system", SYSTEM)
            .put("cache_control", new JSONObject().put("type", "ephemeral")).put("output_config", how).put("tools", tools)
            .put("messages", new JSONArray().put(message("user", new JSONArray().put(text(prompt)))));
        return fallback ? ask.put("fallbacks", "default") : ask;
    }

    private static JSONObject text(String text) throws JSONException { return new JSONObject().put("type", "text").put("text", text); }

    private static JSONObject message(String role, JSONArray content) throws JSONException { return new JSONObject().put("role", role).put("content", content); }

    @Override void keep(JSONObject ask, Reply r) throws JSONException {
        if (((JSONArray) r.raw).length() > 0) ask.getJSONArray("messages").put(message("assistant", (JSONArray) r.raw));
    }

    @Override void answer(JSONObject ask, List<Call> done, String more) throws JSONException {
        JSONArray results = new JSONArray();
        for (Call c : done) {
            JSONObject result = new JSONObject().put("type", "tool_result").put("tool_use_id", c.id).put("content", c.result);
            results.put(c.wrong ? result.put("is_error", true) : result);
        }
        if (!more.isEmpty()) results.put(text(more));
        ask.getJSONArray("messages").put(message("user", results));
    }

    @Override Reply read(HttpURLConnection c, long until) throws IOException, Failed, JSONException {
        TreeMap<Integer, JSONObject> blocks = new TreeMap<>();
        TreeMap<Integer, StringBuilder> inputs = new TreeMap<>();
        JSONObject usage = new JSONObject(), end = new JSONObject();
        boolean[] whole = new boolean[1];
        events(c, until, e -> {
            int at = e.optInt("index", -1);
            switch (e.getString("type")) {
                case "message_start":
                    merge(usage, e.getJSONObject("message").optJSONObject("usage"));
                    break;
                case "content_block_start":
                    blocks.put(at, e.getJSONObject("content_block"));
                    break;
                case "content_block_delta":
                    JSONObject d = e.getJSONObject("delta"), b = blocks.get(at);
                    switch (d.getString("type")) {
                        case "text_delta": b.put("text", b.optString("text") + d.getString("text")); break;
                        case "thinking_delta": b.put("thinking", b.optString("thinking") + d.getString("thinking")); break;
                        case "signature_delta": b.put("signature", b.optString("signature") + d.getString("signature")); break;
                        case "input_json_delta":
                            if (!inputs.containsKey(at)) inputs.put(at, new StringBuilder());
                            inputs.get(at).append(d.getString("partial_json"));
                            break;
                        default:
                    }
                    break;
                case "message_delta":
                    merge(end, e.optJSONObject("delta"));
                    merge(usage, e.optJSONObject("usage"));
                    break;
                case "message_stop":
                    whole[0] = true;
                    break;
                case "error":
                    throw failure(account, 0, e.toString(), null);
                default:
            }
            return whole[0];
        });
        long in = usage.optLong("input_tokens"), out = usage.optLong("output_tokens"), wrote = usage.optLong("cache_creation_input_tokens"), cached = usage.optLong("cache_read_input_tokens");
        tokens += in + out + wrote + cached;
        cost += model.cost(in + wrote, cached, out) + model.cost(wrote, 0, 0) / 4;  // writing to the cache costs a quarter more
        if (!whole[0]) throw new IOException("the reply broke off");
        Reply r = new Reply();
        JSONArray content = new JSONArray();
        StringBuilder said = new StringBuilder();
        for (int at : blocks.keySet()) {
            JSONObject b = blocks.get(at);
            if (inputs.containsKey(at) && inputs.get(at).length() > 0) b.put("input", input(inputs.get(at).toString()));
            String type = b.getString("type");
            if (type.equals("text")) said.append(b.getString("text"));
            if (type.equals("tool_use")) r.calls.add(new Call(b.getString("id"), b.getString("name"), b.getJSONObject("input")));
            if (!type.equals("text") || !b.getString("text").isEmpty()) content.put(b);
        }
        r.raw = content;
        r.text = said.toString();
        switch (end.optString("stop_reason")) {
            case "tool_use": r.why = Why.TOOLS; break;
            case "max_tokens": r.why = Why.CUT; break;
            case "pause_turn": r.why = Why.PAUSE; break;
            case "schema_enforcement_failed": r.why = Why.FORM; break;
            case "model_context_window_exceeded": throw new Failed("context", "the conversation got too long");
            case "refusal":
                JSONObject about = end.optJSONObject("stop_details");
                throw new Failed("crash", "Claude declined this request" + (about == null || about.isNull("category") ? "" : " (" + about.optString("category") + ")"));
            default:
        }
        return r;
    }
}
