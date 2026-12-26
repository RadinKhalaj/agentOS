import Foundation

/// Claude's Messages API.
final class Claude: Brain {
    private var fallback: Bool { model.name != "haiku" }  // another model may answer when this one's safety check declines

    override var path: String { "/messages" }
    override var headers: [String: String] { fallback ? ["anthropic-beta": "server-side-fallback-2026-07-01"] : [:] }

    private func said(_ text: String) -> JSON { ["type": "text", "text": text] }

    override func begin(_ prompt: String, _ effort: String, _ schema: JSON?, _ readonly: Bool) {
        var how: JSON = ["effort": effort.isEmpty ? model.effort : effort]
        if let schema { how["format"] = ["type": "json_schema", "schema": schema] as JSON }
        let tools: [JSON] = Brain.tools(readonly).map {
            var t = $0
            t["input_schema"] = t.removeValue(forKey: "parameters")
            t["eager_input_streaming"] = true
            return t
        }
        ask = ["model": model.id, "max_tokens": 64_000, "stream": true, "system": Brain.system, "cache_control": ["type": "ephemeral"], "output_config": how, "tools": tools,
               "messages": [["role": "user", "content": [said(prompt)]] as JSON]]
        if fallback { ask["fallbacks"] = "default" }
    }

    override func keep(_ r: Reply) { if !r.raw.isEmpty { add("messages", [["role": "assistant", "content": r.raw]]) } }

    override func answer(_ done: [Call], _ more: String) {
        let results: [JSON] = done.map {
            var d: JSON = ["type": "tool_result", "tool_use_id": $0.id, "content": $0.result]
            if $0.wrong { d["is_error"] = true }
            return d
        }
        add("messages", [["role": "user", "content": results + (more.isEmpty ? [] : [said(more)])]])
    }

    override func read(_ from: URLSession.AsyncBytes, _ until: Date) async throws -> Reply {
        var blocks: [Int: JSON] = [:], inputs: [Int: String] = [:], usage: JSON = [:], end: JSON = [:], whole = false
        func merge(_ into: inout JSON, _ more: Any?) { for (k, v) in more as? JSON ?? [:] where !(v is NSNull) { into[k] = v } }
        try await events(from, until) { e in
            let at = Int(number(e, "index"))
            switch str(e, "type") {
            case "message_start": merge(&usage, (e["message"] as? JSON)?["usage"])
            case "content_block_start": blocks[at] = e["content_block"] as? JSON
            case "content_block_delta":
                let d = e["delta"] as? JSON
                for (type, field) in [("text_delta", "text"), ("thinking_delta", "thinking"), ("signature_delta", "signature")] where str(d, "type") == type {
                    let all = str(blocks[at], field) + str(d, field)
                    blocks[at]?[field] = all
                }
                if str(d, "type") == "input_json_delta" { inputs[at, default: ""] += str(d, "partial_json") }
            case "message_delta":
                merge(&end, e["delta"])
                merge(&usage, e["usage"])
            case "message_stop": whole = true
            case "error": throw failure(e)
            default: break
            }
            return whole
        }
        let wrote = number(usage, "cache_creation_input_tokens"), fresh = number(usage, "input_tokens") + wrote, cached = number(usage, "cache_read_input_tokens"), out = number(usage, "output_tokens")
        tokens += fresh + cached + out
        cost += model.cost(fresh: fresh, cached: cached, said: out) + model.cost(fresh: wrote, cached: 0, said: 0) / 4  // writing to the cache costs a quarter more
        if !whole { throw URLError(.networkConnectionLost) }
        var r = Reply()
        for at in blocks.keys.sorted() {
            guard var b = blocks[at] else { continue }
            if let raw = inputs[at], !raw.isEmpty { b["input"] = Brain.input(raw) }
            let type = str(b, "type")
            if type == "text" { r.text += str(b, "text") }
            if type == "tool_use" { r.calls.append(Call(id: str(b, "id"), name: str(b, "name"), input: b["input"] as? JSON ?? [:])) }
            if type != "text" || !str(b, "text").isEmpty { r.raw.append(b) }
        }
        switch str(end, "stop_reason") {
        case "tool_use": r.why = .tools
        case "max_tokens": r.why = .cut
        case "pause_turn": r.why = .pause
        case "schema_enforcement_failed": r.why = .form
        case "model_context_window_exceeded": throw Failed("context", "the conversation got too long")
        case "refusal":
            let about = str(end["stop_details"] as? JSON, "category")
            throw Failed("crash", "Claude declined this request" + (about.isEmpty ? "" : " (\(about))"))
        default: break
        }
        return r
    }
}
