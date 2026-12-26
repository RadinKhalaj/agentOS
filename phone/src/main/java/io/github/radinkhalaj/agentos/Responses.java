package io.github.radinkhalaj.agentos;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** OpenAI's Responses API. Its newer models only use tools there. Nothing is kept on their side, so the whole conversation goes along each time. */
final class Responses extends Brain {
    Responses(Account account, Account.Model model) { super(account, model); }

    @Override String path() { return "/responses"; }

    @Override String[][] optional() { return new String[][] {{"reasoning", "effort"}, {"include", "encrypted"}, {"reasoning", "reasoning"}}; }

    @Override JSONObject begin(String prompt, String effort, JSONObject schema, boolean readonly) throws JSONException {
        JSONArray tools = tools(readonly);
        for (int i = 0; i < tools.length(); i++) tools.getJSONObject(i).put("type", "function").put("strict", false);
        JSONObject ask = new JSONObject().put("model", model.id).put("stream", true).put("store", false).put("instructions", SYSTEM).put("tools", tools)
            .put("include", new JSONArray().put("reasoning.encrypted_content")).put("input", new JSONArray().put(message("user", prompt)));
        String how = effort.isEmpty() ? model.effort : effort;
        if (!how.isEmpty()) ask.put("reasoning", new JSONObject().put("effort", how));
        if (schema != null) ask.put("text", new JSONObject().put("format", new JSONObject().put("type", "json_schema").put("name", "answer").put("strict", false).put("schema", schema)));
        return ask;
    }

    private static JSONObject message(String role, String text) throws JSONException { return new JSONObject().put("role", role).put("content", text); }

    @Override void keep(JSONObject ask, Reply r) throws JSONException {
        JSONArray input = ask.getJSONArray("input"), output = (JSONArray) r.raw;
        if (r.why == Why.CUT) {  // half a reply isn't taken back, so only what it said
            if (!r.text.isEmpty()) input.put(message("assistant", r.text));
            return;
        }
        for (int i = 0; i < output.length(); i++) input.put(output.get(i));
    }

    @Override void answer(JSONObject ask, List<Call> done, String more) throws JSONException {
        JSONArray input = ask.getJSONArray("input");
        for (Call c : done) input.put(new JSONObject().put("type", "function_call_output").put("call_id", c.id).put("output", c.wrong ? "Error: " + c.result : c.result));
        if (!more.isEmpty()) input.put(message("user", more));
    }

    @Override Reply read(HttpURLConnection c, long until) throws IOException, Failed, JSONException {
        JSONObject[] end = new JSONObject[1];
        events(c, until, e -> {
            switch (e.getString("type")) {
                case "response.completed": case "response.incomplete": case "response.failed":
                    end[0] = e.getJSONObject("response");
                    return true;
                case "error":
                    throw failure(account, 0, e.has("error") ? e.toString() : new JSONObject().put("error", e).toString(), null);
                default:
                    return false;
            }
        });
        if (end[0] == null) throw new IOException("the reply broke off");
        JSONObject usage = end[0].optJSONObject("usage");
        if (usage != null) {
            JSONObject about = usage.optJSONObject("input_tokens_details");
            long in = usage.optLong("input_tokens"), out = usage.optLong("output_tokens"), cached = about == null ? 0 : about.optLong("cached_tokens");
            tokens += in + out;
            cost += model.cost(in - cached, cached, out);
        }
        if (end[0].optString("status").equals("failed")) throw failure(account, 0, end[0].toString(), null);
        Reply r = new Reply();
        JSONArray output = end[0].getJSONArray("output");
        r.raw = output;
        StringBuilder said = new StringBuilder();
        for (int i = 0; i < output.length(); i++) {
            JSONObject item = output.getJSONObject(i);
            if (item.optString("type").equals("function_call")) r.calls.add(new Call(item.getString("call_id"), item.getString("name"), input(item.optString("arguments"))));
            JSONArray content = item.optString("type").equals("message") ? item.optJSONArray("content") : null;
            for (int k = 0; content != null && k < content.length(); k++) {
                JSONObject part = content.getJSONObject(k);
                if (part.optString("type").equals("refusal")) throw new Failed("crash", "the model declined this request: " + part.optString("refusal"));
                said.append(part.optString("text"));
            }
        }
        r.text = said.toString();
        if (!r.calls.isEmpty()) r.why = Why.TOOLS;
        if (end[0].optString("status").equals("incomplete")) {
            JSONObject about = end[0].optJSONObject("incomplete_details");
            if (about != null && about.optString("reason").equals("content_filter")) throw new Failed("crash", "OpenAI's filter stopped this request");
            r.why = Why.CUT;
            r.calls.clear();
        }
        return r;
    }
}
