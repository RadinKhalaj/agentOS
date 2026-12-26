import Foundation

/// OpenAI's Responses API. Its newer models only use tools there. Nothing is kept on their side, so the whole conversation goes along each time.
final class Responses: Brain {
    override var path: String { "/responses" }
    override var optional: [(String, String)] { [("reasoning", "effort"), ("include", "encrypted"), ("reasoning", "reasoning")] }

    override func begin(_ prompt: String, _ effort: String, _ schema: JSON?, _ readonly: Bool) {
        ask = ["model": model.id, "stream": true, "store": false, "instructions": Brain.system, "include": ["reasoning.encrypted_content"],
               "tools": Brain.tools(readonly).map { $0.merging(["type": "function", "strict": false]) { a, _ in a } }, "input": [["role": "user", "content": prompt]]]
        let how = effort.isEmpty ? model.effort : effort
        if !how.isEmpty { ask["reasoning"] = ["effort": how] }
        if let schema { ask["text"] = ["format": ["type": "json_schema", "name": "answer", "strict": false, "schema": schema] as JSON] }
    }

    override func keep(_ r: Reply) {
        // Half a reply isn't taken back, so only what it said.
        add("input", r.why != .cut ? r.raw : r.text.isEmpty ? [] : [["role": "assistant", "content": r.text]])
    }

    override func answer(_ done: [Call], _ more: String) {
        add("input", done.map { ["type": "function_call_output", "call_id": $0.id, "output": ($0.wrong ? "Error: " : "") + $0.result] } + (more.isEmpty ? [] : [["role": "user", "content": more]]))
    }

    override func read(_ from: URLSession.AsyncBytes, _ until: Date) async throws -> Reply {
        var end: JSON?
        try await events(from, until) { e in
            switch str(e, "type") {
            case "response.completed", "response.incomplete", "response.failed":
                end = e["response"] as? JSON
                return true
            case "error": throw failure(e["error"] == nil ? ["error": e] : e)
            default: return false
            }
        }
        guard let end else { throw URLError(.networkConnectionLost) }
        let usage = end["usage"] as? JSON, cached = number(usage?["input_tokens_details"] as? JSON, "cached_tokens")
        tokens += number(usage, "input_tokens") + number(usage, "output_tokens")
        cost += model.cost(fresh: number(usage, "input_tokens") - cached, cached: cached, said: number(usage, "output_tokens"))
        if str(end, "status") == "failed" { throw failure(end) }
        var r = Reply()
        r.raw = end["output"] as? [JSON] ?? []
        for item in r.raw {
            if str(item, "type") == "function_call" { r.calls.append(Call(id: str(item, "call_id"), name: str(item, "name"), input: Brain.input(str(item, "arguments")))) }
            guard str(item, "type") == "message" else { continue }
            for part in item["content"] as? [JSON] ?? [] {
                if str(part, "type") == "refusal" { throw Failed("crash", "the model declined this request: " + str(part, "refusal")) }
                r.text += str(part, "text")
            }
        }
        if !r.calls.isEmpty { r.why = .tools }
        if str(end, "status") == "incomplete" {
            if str(end["incomplete_details"] as? JSON, "reason") == "content_filter" { throw Failed("crash", "OpenAI's filter stopped this request") }
            r.why = .cut
            r.calls = []
        }
        return r
    }
}
