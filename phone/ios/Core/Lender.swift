import Foundation

/// Does the work the host asks for, with this phone's API keys. The keys themselves never go to the host. Like `Lender` in lend.py.
final class Lender {
    private let host: Host
    private var accounts: [String: Account] = [:]  // by agent
    private var models: [Model] = []
    private let say: (String) -> Void
    private let lock = NSLock()
    private var jobs: [String: Task<Void, Never>] = [:]

    init(_ host: Host, _ all: [Account], _ say: @escaping (String) -> Void) {
        self.host = host
        self.say = say
        for a in all {
            for m in a.using where accounts[m.name] == nil {
                accounts[m.name] = a
                models.append(m)
            }
        }
    }

    var busy: Bool { lock.withLock { !jobs.isEmpty } }

    /// Until its task is cancelled. Throws when the host says no, or our access ended.
    func run() async throws {
        defer { lock.withLock { jobs.values.forEach { $0.cancel() } } }
        let offer: JSON = ["plain": true, "agents": models.map { ["name": $0.name, "cli": "phone", "model": $0.id, "max_parallel": 2, "good_at": $0.about + ". On a phone, so it can't run commands"] as JSON }]
        _ = try await post("/api/lend/offer", offer)
        say(models.count == 1 ? "1 model works for you here" : "\(models.count) models work for you here")
        while true {
            let d = try await post("/api/lend/next", [:])
            if d["job"] == nil {  // the host was away for so long that it forgot us
                _ = try await post("/api/lend/offer", offer)
            } else if let job = d["job"] as? JSON {
                let id = str(job, "id")
                lock.withLock { jobs[id] = Task { await self.work(id, job) } }
            }
        }
    }

    func leave() async { _ = try? await host.post("/api/lend/leave", [:]) }

    /// Keeps trying through a bad connection.
    private func post(_ path: String, _ body: JSON) async throws -> JSON {
        var pause = 1.0
        while true {
            try Task.checkCancellation()
            do {
                return try await host.post(path, body)
            } catch let e as Refused {
                throw e
            } catch {
                try Task.checkCancellation()
                if pause == 1 { say("Reconnecting...") }
                try await Task.sleep(nanoseconds: UInt64(pause * 1e9))
                pause = min(pause * 2, 20)
            }
        }
    }

    private func work(_ id: String, _ job: JSON) async {
        var events: [[String]] = []
        func take() -> [[String]] { lock.withLock { defer { events = [] }; return events } }
        var result: JSON
        if let model = models.first(where: { $0.name == str(job, "agent") }), let brain = accounts[model.name]?.brain(model) {
            say("\(model.title) is working for you")
            let doing = Task { () -> JSON in
                let readonly = (job["readonly"] as? NSNumber)?.boolValue ?? true
                var r: JSON = [:], files: Project?
                do {
                    let all = try Project(job["files"] as? [JSON] ?? [])
                    files = all
                    let until = Date().addingTimeInterval(min(number(job, "timeout"), 6 * 3600))
                    let data = try await brain.work(str(job, "prompt"), effort: str(job, "effort"), schema: job["schema"] as? JSON, files: all, readonly: readonly, until: until) { kind, what in
                        self.lock.withLock { events.append([kind, what]) }
                    }
                    r = ["ok": true, "data": data ?? NSNull()]
                } catch let e as Failed {
                    r = ["ok": false, "kind": e.kind, "error": e.why]
                } catch {
                    r = ["ok": false, "kind": "crash", "error": "the app couldn't handle this: \(error.localizedDescription)"]
                }
                r.merge(["text": brain.text, "cost": brain.cost, "tokens": Int(brain.tokens)]) { a, _ in a }
                if !readonly, let files { r["files"] = files.changes() }  // also when it failed: half the work is better than none
                return r
            }
            // What it is doing, every second. The host says here if it isn't needed any more.
            let telling = Task {
                while !Task.isCancelled {
                    try await Task.sleep(nanoseconds: 1_000_000_000)
                    let d: JSON
                    do { d = try await self.post("/api/lend/report", ["job": id, "events": take()]) } catch { if !Task.isCancelled { doing.cancel() }; return }
                    if (d["cancel"] as? NSNumber)?.boolValue == true {
                        doing.cancel()
                        return
                    }
                }
            }
            result = await withTaskCancellationHandler { await doing.value } onCancel: { doing.cancel() }
            telling.cancel()
            _ = try? await telling.value
            say((result["ok"] as? Bool) == true ? "\(model.title) finished" : "\(model.title) stopped: \(str(result, "error"))")
        } else {
            result = ["ok": false, "kind": "missing", "error": "not one of the agents on offer"]
        }
        _ = try? await post("/api/lend/report", ["job": id, "events": take(), "result": result])
        lock.withLock { jobs[id] = nil }
    }
}
