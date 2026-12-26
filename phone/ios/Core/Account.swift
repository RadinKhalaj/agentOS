import Foundation

/// Who we can have a key from. `kind` is the way their API talks: "claude", "openai" (Responses), or "chat" (Chat Completions, which nearly everyone else has).
struct Provider: Identifiable {
    let id: String, title: String, kind: String, base: String, site: String, hint: String

    static let all = [
        Provider(id: "anthropic", title: "Anthropic (Claude)", kind: "claude", base: "https://api.anthropic.com/v1", site: "platform.claude.com", hint: "sk-ant-..."),
        Provider(id: "openai", title: "OpenAI (GPT)", kind: "openai", base: "https://api.openai.com/v1", site: "platform.openai.com", hint: "sk-..."),
        Provider(id: "google", title: "Google (Gemini)", kind: "chat", base: "https://generativelanguage.googleapis.com/v1beta/openai", site: "aistudio.google.com", hint: ""),
        Provider(id: "xai", title: "xAI (Grok)", kind: "chat", base: "https://api.x.ai/v1", site: "console.x.ai", hint: "xai-..."),
        Provider(id: "openrouter", title: "OpenRouter (many vendors)", kind: "chat", base: "https://openrouter.ai/api/v1", site: "openrouter.ai", hint: "sk-or-..."),
        Provider(id: "deepseek", title: "DeepSeek", kind: "chat", base: "https://api.deepseek.com", site: "platform.deepseek.com", hint: "sk-..."),
        Provider(id: "mistral", title: "Mistral", kind: "chat", base: "https://api.mistral.ai/v1", site: "console.mistral.ai", hint: ""),
        Provider(id: "groq", title: "Groq", kind: "chat", base: "https://api.groq.com/openai/v1", site: "console.groq.com", hint: "gsk_..."),
        Provider(id: "other", title: "Another service", kind: "chat", base: "", site: "", hint: "")]

    static func named(_ id: String) -> Provider { all.first { $0.id == id } ?? all[all.count - 1] }
}

/// A model. `name` is what AgentOS calls it, so it stands in for the host's agent of that name. Prices in $ per million tokens; 0 if we don't know.
struct Model: Identifiable {
    let name: String, id: String, title: String, effort: String
    let input: Double, output: Double, cached: Double
    let above: Double, moreIn: Double, moreOut: Double  // with a longer prompt than `above`, everything costs `more` times as much
    let about: String

    func cost(fresh: Double, cached old: Double, said: Double) -> Double {
        let more = above > 0 && fresh + old > above
        return ((fresh * input + old * cached) * (more ? moreIn : 1) + said * output * (more ? moreOut : 1)) / 1e6
    }

    static let known: [String: [Model]] = [
        "anthropic": [
            Model(name: "opus", id: "claude-opus-5-6", title: "Claude Opus 5.6", effort: "high", input: 4, output: 20, cached: 0.2, above: 0, moreIn: 1, moreOut: 1, about: "hard engineering and design"),
            Model(name: "sonnet", id: "claude-sonnet-5-6", title: "Claude Sonnet 5.6", effort: "medium", input: 2, output: 10, cached: 0.1, above: 0, moreIn: 1, moreOut: 1, about: "everyday features, fast"),
            Model(name: "haiku", id: "claude-haiku-5-5", title: "Claude Haiku 5.5", effort: "medium", input: 0.1, output: 0.5, cached: 0.01, above: 100_000, moreIn: 5, moreOut: 5, about: "quick, simple changes; the cheapest"),
            Model(name: "fable", id: "claude-fable-5-2", title: "Claude Fable 5.2", effort: "high", input: 8, output: 40, cached: 0.2, above: 0, moreIn: 1, moreOut: 1, about: "the most demanding work; the most expensive")],
        "openai": [
            Model(name: "astra", id: "gpt-6.3-astra", title: "GPT-6.3 Astra", effort: "high", input: 8, output: 40, cached: 0.4, above: 272_000, moreIn: 2, moreOut: 1.5, about: "backend services and hard bug fixes"),
            Model(name: "gpt-6.2-sol", id: "gpt-6.2-sol", title: "GPT-6.2 Sol", effort: "medium", input: 2, output: 10, cached: 0.1, above: 272_000, moreIn: 2, moreOut: 1.5, about: "everyday features"),
            Model(name: "gpt-6.1-terra", id: "gpt-6.1-terra", title: "GPT-6.1 Terra", effort: "medium", input: 1, output: 5, cached: 0.05, above: 272_000, moreIn: 2, moreOut: 1.5, about: "smaller, well-specified changes")],
        "google": [
            Model(name: "neon", id: "gemini-4-neon", title: "Gemini 4 Neon", effort: "", input: 3, output: 15, cached: 0.15, above: 0, moreIn: 1, moreOut: 1, about: "frontend work and reading a lot at once")],
        "xai": [
            Model(name: "grok", id: "grok-4.6", title: "Grok 4.6", effort: "", input: 2, output: 6, cached: 0.5, above: 200_000, moreIn: 2, moreOut: 2, about: "quick iteration, scripts and backend work")]]

    static func of(_ provider: String, _ id: String) -> Model {
        if let m = known[provider]?.first(where: { $0.id == id }) { return m }
        let name = id.replacingOccurrences(of: "[^A-Za-z0-9_.-]+", with: "-", options: .regularExpression)
        return Model(name: String(name.prefix(60)), id: id, title: id, effort: "", input: 0, output: 0, cached: 0, above: 0, moreIn: 1, moreOut: 1, about: "general coding work")
    }
}

/// An API key, whose it is, and the models to use with it.
struct Account: Codable, Identifiable, Equatable {
    var provider: String, base: String, key: String, models: [String]

    init(_ provider: String, base: String = "", key: String, models: [String] = []) {
        self.provider = provider
        self.base = base.isEmpty ? Provider.named(provider).base : base
        self.key = key
        self.models = models
    }

    var id: String { provider + " " + base }

    /// Who it is with, in a few words.
    var title: String { provider == "other" ? base.replacingOccurrences(of: "^https?://|/.*", with: "", options: .regularExpression) : Provider.named(provider).title }

    var using: [Model] { models.map { Model.of(provider, $0) } }

    /// Someone to work with one of the models.
    func brain(_ m: Model) -> Brain {
        switch Provider.named(provider).kind {
        case "claude": return Claude(self, m)
        case "openai": return Responses(self, m)
        default: return Chat(self, m)
        }
    }
}
