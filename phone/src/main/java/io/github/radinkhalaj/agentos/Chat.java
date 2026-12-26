package io.github.radinkhalaj.agentos;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** The Chat Completions API that Google, xAI, OpenRouter, DeepSeek, Mistral, Groq and most others have, each with small differences. */
final class Chat extends Brain {
    Chat(Account account, Account.Model model) { super(account, model); }

    @Override String path() { return "/chat/completions"; }

    @Override String[][] optional() { return new String[][] {{"reasoning_effort", "effort"}, {"reasoning_effort", "reasoning"}, {"reasoning_effort", "thinking"}, {"stream_options", "stream_options"}}; }

    @Override JSONObject begin(String prompt, String effort, JSONObject schema, boolean readonly) throws JSONException {
        JSONArray tools = tools(readonly), wrapped = new JSONArray();
        for (int i = 0; i < tools.length(); i++) wrapped.put(new JSONObject().put("type", "function").put("function", tools.getJSONObject(i)));
        // Not everyone can hold a model to a form while it has tools, so it is asked in words.
        String all = schema == null ? prompt : prompt + "\n\nWhen you are done, reply with only one JSON object that matches this JSON Schema, without anything around it:\n" + schema;
        JSONObject ask = new JSONObject().put("model", model.id).put("stream", true).put("stream_options", new JSONObject().put("include_usage", true)).put("tools", wrapped)
            .put("messages", new JSONArray().put(message("system", SYSTEM)).put(message("user", all)));
        String how = effort.isEmpty() ? model.effort : effort;
        if (!how.isEmpty()) ask.put("reasoning_effort", how.equals("xhigh") || how.equals("max") ? "high" : how);
        return ask;
    }

    private static JSONObject message(String role, String text) throws JSONException { return new JSONObject().put("role", role).put("content", text); }

    @Override void keep(JSONObject ask, Reply r) throws JSONException { ask.getJSONArray("messages").put((JSONObject) r.raw); }

    @Override void answer(JSONObject ask, List<Call> done, String more) throws JSONException {
        JSONArray messages = ask.getJSONArray("messages");
        for (Call c : done) messages.put(message("tool", c.wrong ? "Error: " + c.result : c.result).put("tool_call_id", c.id));
        if (!more.isEmpty()) messages.put(message("user", more));
    }

    @Override Reply read(HttpURLConnection c, long until) throws IOException, Failed, JSONException {
        StringBuilder said = new StringBuilder(), thought = new StringBuilder();
        List<JSONObject> calls = new ArrayList<>();
        JSONArray details = new JSONArray();
        JSONObject extra = new JSONObject(), usage = new JSONObject();
        String[] end = {""};
        events(c, until, e -> {
            if (e.has("error") && !e.isNull("error")) throw failure(account, 0, e.toString(), null);
            merge(usage, e.optJSONObject("usage"));
            JSONArray choices = e.optJSONArray("choices");
            JSONObject choice = choices == null || choices.length() == 0 ? null : choices.getJSONObject(0), d = choice == null ? null : choice.optJSONObject("delta");
            if (choice != null && !choice.isNull("finish_reason")) end[0] = choice.optString("finish_reason");
            if (d == null) return false;
            Object content = d.opt("content");
            if (content instanceof String) said.append(content);
            for (int i = 0; content instanceof JSONArray && i < ((JSONArray) content).length(); i++) {  // Mistral's thinking models: only what it says, not what it thinks
                JSONObject part = ((JSONArray) content).getJSONObject(i);
                if (part.optString("type").equals("text")) said.append(part.optString("text"));
            }
            // What some need back to go on: DeepSeek's reasoning, OpenRouter's details, Google's signatures.
            if (!d.isNull("reasoning_content")) thought.append(d.optString("reasoning_content"));
            JSONArray more = d.optJSONArray("reasoning_details");
            for (int i = 0; more != null && i < more.length(); i++) join(details, more.getJSONObject(i));
            merge(extra, d.optJSONObject("extra_content"));
            JSONArray parts = d.optJSONArray("tool_calls");
            for (int i = 0; parts != null && i < parts.length(); i++) {
                JSONObject part = parts.getJSONObject(i), f = part.optJSONObject("function"), call = null;
                String id = part.isNull("id") ? "" : part.optString("id"), name = f == null || f.isNull("name") ? "" : f.optString("name");
                int at = part.optInt("index", -1);
                for (JSONObject known : calls) if (at >= 0 ? known.getInt("at") == at : known.getString("id").equals(id)) call = known;
                if (call == null && at < 0 && id.isEmpty() && name.isEmpty() && !calls.isEmpty()) call = calls.get(calls.size() - 1);
                // Some give every call the same number, and only the id or a second name tells them apart.
                if (call == null || !name.isEmpty() && !call.getString("name").isEmpty() && (id.isEmpty() || !id.equals(call.getString("id")))) {
                    call = new JSONObject().put("at", at).put("id", id).put("name", "").put("arguments", "").put("extra", new JSONObject());
                    calls.add(call);
                }
                if (!id.isEmpty()) call.put("id", id);
                if (!name.isEmpty()) call.put("name", name);
                if (f != null && !f.isNull("arguments")) call.put("arguments", call.getString("arguments") + f.get("arguments"));
                merge(call.getJSONObject("extra"), part.optJSONObject("extra_content"));
            }
            return false;
        });
        // Some don't count thinking as part of the answer, though it is paid for. The total has it.
        JSONObject about = usage.optJSONObject("prompt_tokens_details");
        long in = usage.optLong("prompt_tokens"), out = Math.max(usage.optLong("completion_tokens"), usage.optLong("total_tokens") - in);
        long cached = about == null || about.isNull("cached_tokens") ? usage.optLong("prompt_cache_hit_tokens") : about.optLong("cached_tokens");
        tokens += in + out;
        cost += usage.has("cost") ? usage.optDouble("cost", 0) : model.cost(in - cached, cached, out);
        if (end[0].isEmpty()) throw new IOException("the reply broke off");
        if (end[0].equals("content_filter")) throw new Failed("crash", account.title() + "'s filter stopped this request");
        if (end[0].equals("error")) throw new Failed("network", account.title() + " stopped with an error");
        Reply r = new Reply();
        r.text = said.toString();
        if (end[0].equals("length")) {  // half a tool call isn't taken back, so only what it said
            r.why = Why.CUT;
            r.raw = message("assistant", r.text.isEmpty() ? "..." : r.text);
            return r;
        }
        JSONObject back = message("assistant", r.text);
        if (thought.length() > 0) back.put("reasoning_content", thought.toString());
        if (details.length() > 0) back.put("reasoning_details", details);
        if (extra.length() > 0) back.put("extra_content", extra);
        JSONArray made = new JSONArray();
        for (JSONObject call : calls) {
            String id = call.getString("id").isEmpty() ? "call_" + System.nanoTime() + "_" + made.length() : call.getString("id");
            JSONObject given = input(call.getString("arguments"));
            r.calls.add(new Call(id, call.getString("name"), given));
            JSONObject one = new JSONObject().put("id", id).put("type", "function")
                .put("function", new JSONObject().put("name", call.getString("name")).put("arguments", given.has("INVALID_JSON") || call.getString("arguments").isEmpty() ? "{}" : call.getString("arguments")));
            if (call.getJSONObject("extra").length() > 0) one.put("extra_content", call.getJSONObject("extra"));
            made.put(one);
        }
        if (made.length() > 0) {
            back.put("tool_calls", made);
            r.why = Why.TOOLS;
        }
        r.raw = back;
        return r;
    }

    /** Pieces of the same detail become one again. */
    private static void join(JSONArray all, JSONObject piece) throws JSONException {
        JSONObject last = all.length() == 0 ? null : all.getJSONObject(all.length() - 1);
        if (last == null || !last.optString("type").equals(piece.optString("type")) || last.optInt("index", -1) != piece.optInt("index", -1) || piece.optString("type").endsWith("encrypted")) {
            all.put(piece);
            return;
        }
        for (String field : new String[] {"text", "summary"}) if (!piece.isNull(field)) last.put(field, (last.isNull(field) ? "" : last.optString(field)) + piece.optString(field));
        if (!piece.isNull("signature")) last.put("signature", piece.get("signature"));
    }
}
