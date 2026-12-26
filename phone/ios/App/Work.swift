import SwiftUI

/// Our place in a session: whether we are connected, and the work done here with our own keys. iOS stops both shortly after
/// another app is opened, so the host is ready for us to go quiet at any time, and we pick up again when the app is back.
@MainActor final class Work: ObservableObject {
    @Published private(set) var status = ""
    @Published private(set) var current = ""  // our own link to the session
    @Published private(set) var over = ""  // why we are out
    weak var store: Store?
    private var watching: Task<Void, Never>?, working: Task<Void, Never>?, lender: Lender?
    private var extra = UIBackgroundTaskIdentifier.invalid

    /// A shared link only lets us in. Work starts once the page has joined and we have a link of our own.
    func start(_ link: String) {
        guard let store, store.own(link), link != current, let host = try? Host(link) else { return }
        stop()
        current = link
        over = ""
        status = "Connecting..."
        watching = Task { await self.watch(host) }
        guard !store.accounts.isEmpty, let mine = try? Host(link) else { return }
        UIApplication.shared.isIdleTimerDisabled = true  // with the screen off, nothing here goes on
        let l = Lender(mine, store.accounts) { text in Task { @MainActor in if self.current == link { self.status = text } } }
        lender = l
        working = Task.detached {
            do {
                try await l.run()
            } catch let e as Refused {
                await MainActor.run { if self.current == link { self.status = "Connected. The host's agents work for you: \(e.why)" } }
            } catch {}  // it is over
            await l.leave()
            mine.close()
        }
    }

    /// The keys or the models changed.
    func again() {
        let link = current
        stop()
        start(link)
    }

    func leave() { stop() }

    /// Another session is opened.
    func fresh() { over = "" }

    private func stop() {
        watching?.cancel()
        working?.cancel()
        lender = nil
        current = ""
        status = ""
        UIApplication.shared.isIdleTimerDisabled = false
    }

    /// Someone opened another app. iOS gives us about half a minute more.
    func aside() {
        guard lender?.busy == true, extra == .invalid else { return }
        extra = UIApplication.shared.beginBackgroundTask { self.rest() }
        Task {
            while self.lender?.busy == true { try? await Task.sleep(nanoseconds: 1_000_000_000) }
            self.rest()
        }
    }

    private func rest() {
        if extra != .invalid { UIApplication.shared.endBackgroundTask(extra) }
        extra = .invalid
    }

    private func watch(_ host: Host) async {
        defer { host.close() }
        var known = false
        while !Task.isCancelled {
            do {
                let d = try await host.get("/api/state?since=1000000000"), who = str(d, "host")
                if Task.isCancelled { return }
                if !known || lender == nil {
                    if !known { store?.know(host.url) { $0.host = who } }
                    if lender == nil || status == "Connecting..." { status = "Connected to \(who)'s session" }
                }
                known = true
            } catch let e as Refused {
                if Task.isCancelled { return }
                store?.know(host.url) { $0.own = "" }
                stop()
                over = "You are out of the session. " + e.why
                return
            } catch {
                if !Task.isCancelled && lender == nil { status = "Reconnecting..." }
            }
            try? await Task.sleep(nanoseconds: 5_000_000_000)
        }
    }
}
