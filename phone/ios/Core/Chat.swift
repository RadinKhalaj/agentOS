import Foundation

/// The Chat Completions API that Google, xAI, OpenRouter, DeepSeek, Mistral, Groq and most others have, each with small differences.
final class Chat: Brain {
    private struct Part { var at: Int?, id: String, name = "", arguments = "", extra: JSON = [:] }

    override var path: String { "/chat/completions" }
    override var optional: [(String, String)] { [("reasoning_effort", "effort"), ("reasoning_effort", "reasoning"), ("reasoning_effort", "thinking"), ("stream_options", "stream_options")] }

    override func begin(_ prompt: String, _ effort: String, _ schema: JSON?, _ readonly: Bool) {
        var all = prompt
        // Not everyone can hold a model to a form while it has tools, so it is asked in words.
        if let schema { all += "\n\nWhen you are done, reply with only one JSON object that matches this JSON Schema, without anything around it:\n" + String(decoding: (try? bytes(schema)) ?? Data(), as: UTF8.self) }
        ask = ["model": model.id, "stream": true, "stream_options": ["include_usage": true], "tools": Brain.tools(readonly).map { ["type": "function", "function": $0] as JSON },
               "messages": [["role": "system", "content": Brain.system], ["role": "user", "content": all]]]
        let how = effort.isEmpty ? model.effort : effort
        if !how.isEmpty { ask["reasoning_effort"] = ["xhigh", "max"].contains(how) ? "high" : how }
    }

    override func keep(_ r: Reply) { add("messages", r.raw) }

    override func answer(_ done: [Call], _ more: String) {
        add("messages", done.map { ["role": "tool", "tool_call_id": $0.id, "content": ($0.wrong ? "Error: " : "") + $0.result] } + (more.isEmpty ? [] : [["role": "user", "content": more]]))
    }

    override func read(_ from: URLSession.AsyncBytes, _ until: Date) async throws -> Reply {
        var said = "", thought = "", details: [JSON] = [], extra: JSON = [:], usage: JSON = [:], parts: [Part] = [], end = ""
        try await events(from, until) { e in
            if let wrong = e["error"], !(wrong is NSNull) { throw failure(e) }
            for (k, v) in e["usage"] as? JSON ?? [:] where !(v is NSNull) { usage[k] = v }
            let choice = (e["choices"] as? [JSON])?.first
            if let why = choice?["finish_reason"] as? String { end = why }
            guard let d = choice?["delta"] as? JSON else { return false }
            said += str(d, "content")
            for p in d["content"] as? [JSON] ?? [] where str(p, "type") == "text" { said += str(p, "text") }  // Mistral's thinking models: only what it says, not what it thinks
            // What some need back to go on: DeepSeek's reasoning, OpenRouter's details, Google's signatures.
            thought += str(d, "reasoning_content")
            for p in d["reasoning_details"] as? [JSON] ?? [] { Chat.join(&details, p) }
            for (k, v) in d["extra_content"] as? JSON ?? [:] { extra[k] = v }
            for p in d["tool_calls"] as? [JSON] ?? [] {
                let f = p["function"] as? JSON, id = str(p, "id"), name = str(f, "name"), at = (p["index"] as? NSNumber)?.intValue
                var i = parts.lastIndex { at != nil ? $0.at == at : $0.id == id }
                if i == nil && at == nil && id.isEmpty && name.isEmpty && !parts.isEmpty { i = parts.count - 1 }
                // Some give every call the same number, and only the id or a second name tells them apart.
                if i == nil || !name.isEmpty && !parts[i!].name.isEmpty && (id.isEmpty || id != parts[i!].id) {
                    parts.append(Part(at: at, id: id))
                    i = parts.count - 1
                }
                if !id.isEmpty { parts[i!].id = id }
                if !name.isEmpty { parts[i!].name = name }
                if let whole = f?["arguments"] as? JSON { parts[i!].arguments = String(decoding: try bytes(whole), as: UTF8.self) } else { parts[i!].arguments += str(f, "arguments") }
                for (k, v) in p["extra_content"] as? JSON ?? [:] { parts[i!].extra[k] = v }
            }
            return false
        }
        // Some don't count thinking as part of the answer, though it is paid for. The total has it.
        let given = number(usage, "prompt_tokens"), out = max(number(usage, "completion_tokens"), number(usage, "total_tokens") - given)
        let cached = max(number(usage["prompt_tokens_details"] as? JSON, "cached_tokens"), number(usage, "prompt_cache_hit_tokens"))
        tokens += given + out
        cost += usage["cost"] != nil ? number(usage, "cost") : model.cost(fresh: given - cached, cached: cached, said: out)
        if end.isEmpty { throw URLError(.networkConnectionLost) }
        if end == "content_filter" { throw Failed("crash", "\(account.title)'s filter stopped this request") }
        if end == "error" { throw Failed("network", "\(account.title) stopped with an error") }
        var r = Reply()
        r.text = said
        if end == "length" {  // half a tool call isn't taken back, so only what it said
            r.why = .cut
            r.raw = [["role": "assistant", "content": said.isEmpty ? "..." : said]]
            return r
        }
        var back: JSON = ["role": "assistant", "content": said]
        if !thought.isEmpty { back["reasoning_content"] = thought }
        if !details.isEmpty { back["reasoning_details"] = details }
        if !extra.isEmpty { back["extra_content"] = extra }
        var made: [JSON] = []
        for p in parts {
            let id = p.id.isEmpty ? "call_" + UUID().uuidString.prefix(12) : p.id, input = Brain.input(p.arguments)
            r.calls.append(Call(id: id, name: p.name, input: input))
            var one: JSON = ["id": id, "type": "function", "function": ["name": p.name, "arguments": input["INVALID_JSON"] != nil || p.arguments.isEmpty ? "{}" : p.arguments]]
            if !p.extra.isEmpty { one["extra_content"] = p.extra }
            made.append(one)
        }
        if !made.isEmpty {
            back["tool_calls"] = made
            r.why = .tools
        }
        r.raw = [back]
        return r
    }

    /// Pieces of the same detail become one again.
    private static func join(_ all: inout [JSON], _ piece: JSON) {
        guard var last = all.last, str(last, "type") == str(piece, "type"), number(last, "index") == number(piece, "index"), !str(piece, "type").hasSuffix("encrypted") else {
            all.append(piece)
            return
        }
        for field in ["text", "summary"] where piece[field] is String { last[field] = str(last, field) + str(piece, field) }
        if piece["signature"] is String { last["signature"] = piece["signature"] }
        all[all.count - 1] = last
    }
}
