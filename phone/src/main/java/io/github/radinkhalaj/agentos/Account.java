package io.github.radinkhalaj.agentos;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** An API key, whose it is, and the models to use with it. */
final class Account {
    /** Who we can have a key from. `kind` is the way their API talks: "claude", "openai" (Responses), or "chat" (Chat Completions, which nearly everyone else has). */
    static final class Provider {
        final String id, title, kind, base, site, hint;

        Provider(String id, String title, String kind, String base, String site, String hint) {
            this.id = id; this.title = title; this.kind = kind; this.base = base; this.site = site; this.hint = hint;
        }
    }

    static final List<Provider> PROVIDERS = Arrays.asList(
        new Provider("anthropic", "Anthropic (Claude)", "claude", "https://api.anthropic.com/v1", "platform.claude.com", "sk-ant-..."),
        new Provider("openai", "OpenAI (GPT)", "openai", "https://api.openai.com/v1", "platform.openai.com", "sk-..."),
        new Provider("google", "Google (Gemini)", "chat", "https://generativelanguage.googleapis.com/v1beta/openai", "aistudio.google.com", ""),
        new Provider("xai", "xAI (Grok)", "chat", "https://api.x.ai/v1", "console.x.ai", "xai-..."),
        new Provider("openrouter", "OpenRouter (many vendors)", "chat", "https://openrouter.ai/api/v1", "openrouter.ai", "sk-or-..."),
        new Provider("deepseek", "DeepSeek", "chat", "https://api.deepseek.com", "platform.deepseek.com", "sk-..."),
        new Provider("mistral", "Mistral", "chat", "https://api.mistral.ai/v1", "console.mistral.ai", ""),
        new Provider("groq", "Groq", "chat", "https://api.groq.com/openai/v1", "console.groq.com", "gsk_..."),
        new Provider("other", "Another service", "chat", "", "", ""));

    /** A model. `name` is what AgentOS calls it, so it stands in for the host's agent of that name. Prices in $ per million tokens; 0 if we don't know. */
    static final class Model {
        final String name, id, title, effort, about;
        final double in, out, cached, moreIn, moreOut;
        final long above;  // with a longer prompt than this, everything costs `more` times as much

        Model(String name, String id, String title, String effort, double in, double out, double cached, long above, double moreIn, double moreOut, String about) {
            this.name = name; this.id = id; this.title = title; this.effort = effort; this.in = in; this.out = out; this.cached = cached;
            this.above = above; this.moreIn = moreIn; this.moreOut = moreOut; this.about = about;
        }

        double cost(long fresh, long cachedTokens, long said) {
            boolean more = above > 0 && fresh + cachedTokens > above;
            return ((fresh * in + cachedTokens * cached) * (more ? moreIn : 1) + said * out * (more ? moreOut : 1)) / 1e6;
        }
    }

    private static final Map<String, List<Model>> KNOWN = new LinkedHashMap<>();
    static {
        KNOWN.put("anthropic", Arrays.asList(
            new Model("opus", "claude-opus-5-6", "Claude Opus 5.6", "high", 4, 20, 0.2, 0, 1, 1, "hard engineering and design"),
            new Model("sonnet", "claude-sonnet-5-6", "Claude Sonnet 5.6", "medium", 2, 10, 0.1, 0, 1, 1, "everyday features, fast"),
            new Model("haiku", "claude-haiku-5-5", "Claude Haiku 5.5", "medium", 0.1, 0.5, 0.01, 100_000, 5, 5, "quick, simple changes; the cheapest"),
            new Model("fable", "claude-fable-5-2", "Claude Fable 5.2", "high", 8, 40, 0.2, 0, 1, 1, "the most demanding work; the most expensive")));
        KNOWN.put("openai", Arrays.asList(
            new Model("astra", "gpt-6.3-astra", "GPT-6.3 Astra", "high", 8, 40, 0.4, 272_000, 2, 1.5, "backend services and hard bug fixes"),
            new Model("gpt-6.2-sol", "gpt-6.2-sol", "GPT-6.2 Sol", "medium", 2, 10, 0.1, 272_000, 2, 1.5, "everyday features"),
            new Model("gpt-6.1-terra", "gpt-6.1-terra", "GPT-6.1 Terra", "medium", 1, 5, 0.05, 272_000, 2, 1.5, "smaller, well-specified changes")));
        KNOWN.put("google", Arrays.asList(
            new Model("neon", "gemini-4-neon", "Gemini 4 Neon", "", 3, 15, 0.15, 0, 1, 1, "frontend work and reading a lot at once")));
        KNOWN.put("xai", Arrays.asList(
            new Model("grok", "grok-4.6", "Grok 4.6", "", 2, 6, 0.5, 200_000, 2, 2, "quick iteration, scripts and backend work")));
    }

    static List<Model> known(String provider) { return KNOWN.containsKey(provider) ? KNOWN.get(provider) : new ArrayList<>(); }

    static Provider provider(String id) {
        for (Provider p : PROVIDERS) if (p.id.equals(id)) return p;
        return PROVIDERS.get(PROVIDERS.size() - 1);
    }

    static Model model(String provider, String id) {
        for (Model m : known(provider)) if (m.id.equals(id)) return m;
        String name = id.replaceAll("[^\\w.-]+", "-");
        return new Model(name.length() > 60 ? name.substring(0, 60) : name, id, id, "", 0, 0, 0, 0, 1, 1, "general coding work");
    }

    final String provider, base, key;
    final List<Model> models = new ArrayList<>();

    Account(String provider, String base, String key, List<String> ids) {
        this.provider = provider;
        this.base = base.isEmpty() ? provider(provider).base : base;
        this.key = key;
        for (String id : ids) models.add(model(provider, id));
    }

    /** Who it is with, in a few words. */
    String title() { return provider.equals("other") ? base.replaceAll("^https?://|/.*", "") : provider(provider).title; }

    /** Someone to work with one of the models. */
    Brain brain(Model m) {
        String kind = provider(provider).kind;
        return kind.equals("claude") ? new Claude(this, m) : kind.equals("openai") ? new Responses(this, m) : new Chat(this, m);
    }

    JSONObject json() throws JSONException {
        JSONArray ids = new JSONArray();
        for (Model m : models) ids.put(m.id);
        return new JSONObject().put("provider", provider).put("base", base).put("key", key).put("models", ids);
    }

    static Account from(JSONObject d) throws JSONException {
        List<String> ids = new ArrayList<>();
        JSONArray all = d.getJSONArray("models");
        for (int i = 0; i < all.length(); i++) ids.add(all.getString(i));
        return new Account(d.getString("provider"), d.getString("base"), d.getString("key"), ids);
    }
}
