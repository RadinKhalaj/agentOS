import Foundation
import Security

struct Saved: Codable, Identifiable, Equatable {
    var shared: String, own = "", host = ""
    var id: String { shared }
    var title: String { host.isEmpty ? shared.replacingOccurrences(of: "^https?://|/?#.*", with: "", options: .regularExpression) : host + "'s session" }
}

/// API keys and session links. Both are secrets, so they are in the keychain, and don't leave this phone with a backup.
@MainActor final class Store: ObservableObject {
    @Published private(set) var accounts: [Account] = []
    @Published private(set) var sessions: [Saved] = []

    init() {
        // The keychain outlives the app. Someone who deleted it doesn't expect their keys to still be there.
        if !UserDefaults.standard.bool(forKey: "started") {
            Store.put("accounts", nil)
            Store.put("sessions", nil)
            UserDefaults.standard.set(true, forKey: "started")
        }
        accounts = Store.get("accounts") ?? []
        sessions = Store.get("sessions") ?? []
    }

    /// False if the phone wouldn't keep it.
    func keep(_ a: Account) -> Bool {
        var all = accounts.filter { $0.id != a.id }
        all.insert(a, at: accounts.firstIndex { $0.id == a.id } ?? all.count)
        accounts = all
        return Store.put("accounts", try? JSONEncoder().encode(all))
    }

    func drop(_ a: Account) {
        accounts.removeAll { $0.id == a.id }
        Store.put("accounts", try? JSONEncoder().encode(accounts))
    }

    private func at(_ link: String) -> Int? { sessions.firstIndex { $0.shared == link || $0.own == link } }

    /// Remembers a session, and gives our own link to it if we were in it before.
    func open(_ link: String) -> String {
        var s = Saved(shared: link)
        if let i = at(link) { s = sessions.remove(at: i) }
        sessions = Array(([s] + sessions).prefix(20))
        write()
        return s.own.isEmpty ? link : s.own
    }

    func know(_ link: String, _ change: (inout Saved) -> Void) {
        guard let i = at(link) else { return }
        change(&sessions[i])
        write()
    }

    func own(_ link: String) -> Bool { sessions.contains { $0.own == link } }

    func forget(_ link: String) {
        sessions.removeAll { $0.shared == link }
        write()
    }

    private func write() { Store.put("sessions", try? JSONEncoder().encode(sessions)) }

    private static func item(_ name: String) -> [CFString: Any] { [kSecClass: kSecClassGenericPassword, kSecAttrService: "agentos", kSecAttrAccount: name] }

    @discardableResult private static func put(_ name: String, _ data: Data?) -> Bool {
        SecItemDelete(item(name) as CFDictionary)
        guard let data else { return true }
        let all = item(name).merging([kSecValueData: data, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { a, _ in a }
        return SecItemAdd(all as CFDictionary, nil) == errSecSuccess
    }

    private static func get<T: Decodable>(_ name: String) -> T? {
        var found: CFTypeRef?
        SecItemCopyMatching(item(name).merging([kSecReturnData: true]) { a, _ in a } as CFDictionary, &found)
        return (found as? Data).flatMap { try? JSONDecoder().decode(T.self, from: $0) }
    }
}
