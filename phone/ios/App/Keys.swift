import SwiftUI

/// Where API keys are entered: first who it is with, then the key and the models. This screen is the app's own, never the host's.
struct Keys: View {
    @EnvironmentObject private var store: Store
    @Environment(\.dismiss) private var dismiss
    @State private var path: [Account] = []

    var body: some View {
        NavigationStack(path: $path) {
            Form {
                Section {
                    Text("What you ask for in a session is then done from this phone, on your account with the services you add. If a teammate or the host doesn't have one of these models, theirs is done with it too.\n\nKeys stay on this phone, encrypted. Each is only sent to its own service.\n\nYour models only work while the app is open: iOS stops it when you switch to another app or lock the phone. The host's agents then take over.\n\nA Claude or ChatGPT subscription can't be used here. For that, open the session in your browser and press Connect my agents.").foregroundStyle(.secondary)
                }
                if !store.accounts.isEmpty {
                    Section("In use") {
                        ForEach(store.accounts) { a in NavigationLink("\(a.title): \(a.using.map(\.title).joined(separator: ", "))", value: a) }
                    }
                }
                Section(store.accounts.isEmpty ? "Add a key from" : "Add another") {
                    ForEach(Provider.all.filter { p in p.id == "other" || !store.accounts.contains { $0.provider == p.id } }) { p in NavigationLink(p.title, value: Account(p.id, key: "")) }
                }
            }
            .scrollContentBackground(.hidden).background(Look.bg)
            .navigationTitle("Your own models")
            .navigationDestination(for: Account.self) { a in Key(a.key.isEmpty ? nil : a, Provider.named(a.provider)) { path = [] } }
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}

private struct Key: View {
    let have: Account?, provider: Provider, done: () -> Void
    @EnvironmentObject private var store: Store
    @EnvironmentObject private var work: Work
    @State private var address = ""
    @State private var key = ""
    @State private var find = ""
    @State private var checking = false
    @State private var wrong: String?
    @State private var works: Account?  // once it was checked
    @State private var all: [String] = []
    @State private var on: [String] = []

    init(_ have: Account?, _ provider: Provider, done: @escaping () -> Void) {
        self.have = have
        self.provider = provider
        self.done = done
    }

    private var other: Bool { provider.id == "other" }

    /// The chosen ones, then the ones that fit the search.
    private var shown: (ids: [String], more: Int) {
        let word = find.trimmingCharacters(in: .whitespaces)
        if all.isEmpty { return (on + (word.isEmpty || on.contains(word) ? [] : [word]), 0) }  // the service doesn't say what it has
        let fit = all.filter { !on.contains($0) && (word.isEmpty || $0.localizedCaseInsensitiveContains(word) || Model.of(provider.id, $0).title.localizedCaseInsensitiveContains(word)) }
        return (on + fit.prefix(30), max(0, fit.count - 30))
    }

    var body: some View {
        Form {
            Section {
                if other && have == nil { TextField("Address (https://...)", text: $address).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled() }
                SecureField(have != nil ? "Saved. Enter another one to replace it" : provider.hint.isEmpty ? "API key" : "API key (\(provider.hint))", text: $key)
                    .textContentType(.oneTimeCode)  // otherwise iOS offers to keep it as a password
                Button(checking ? "Checking the key..." : "Continue") { check() }.disabled(checking)
            } footer: {
                Text(other ? "Any service with an API like OpenAI's works (Chat Completions, with tools). Its documentation gives the address, which often ends in /v1."
                    : "You can make a key at \(provider.site). It is only sent to \(provider.base.replacingOccurrences(of: "^https://|/.*", with: "", options: .regularExpression)).")
            }
            if let works {
                Section("Models to use") {
                    if all.count > 8 || all.isEmpty { TextField(all.isEmpty ? "Name of the model" : "Search \(all.count) models", text: $find).textInputAutocapitalization(.never).autocorrectionDisabled() }
                    ForEach(shown.ids, id: \.self) { id in
                        let m = Model.of(provider.id, id)
                        Button { if let i = on.firstIndex(of: id) { on.remove(at: i) } else { on.append(id) } } label: {
                            Label { Text(m.title == m.id ? m.id : "\(m.title): \(m.about)").foregroundStyle(Color.primary) } icon: { Image(systemName: on.contains(id) ? "checkmark.circle.fill" : "circle") }
                        }.accessibilityAddTraits(on.contains(id) ? .isSelected : [])
                    }
                    if shown.more > 0 { Text("And \(shown.more) more. Search to find them.").foregroundStyle(.secondary) }
                }
                Button("Save") { save(works) }.buttonStyle(Big()).listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            }
            if let have {
                Button("Remove this key from the phone", role: .destructive) {
                    store.drop(have)
                    work.again()
                    done()
                }
            }
        }
        .scrollContentBackground(.hidden).background(Look.bg)
        .navigationTitle(have?.title ?? provider.title).navigationBarTitleDisplayMode(.inline)
        .alert(wrong ?? "", isPresented: Binding { wrong != nil } set: { if !$0 { wrong = nil } }) {}
        .task { if have != nil { check() } }
    }

    private func check() {
        let typed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        let at = have?.base ?? (other ? address.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "/+$|/chat/completions/?$", with: "", options: .regularExpression) : provider.base)
        if typed.isEmpty && have == nil { return wrong = "Enter your API key first." }
        // The key must not go over the network in the open.
        if at.range(of: "^(https://[^/\\s]+|http://localhost(:\\d+)?)(/\\S*)?$", options: .regularExpression) == nil { return wrong = "The address has to start with https://" }
        let a = Account(provider.id, base: at, key: typed.isEmpty ? have!.key : typed)
        checking = true
        works = nil
        Task {
            defer { checking = false }
            do {
                all = try await Brain.models(a)
                on = have?.models ?? all.filter { $0 == Model.known[provider.id]?.first?.id }
                works = a
            } catch let e as Failed {
                wrong = e.kind == "auth" ? "That key doesn't work. Check that you copied all of it.\n\n\(e.why)" : e.why
            } catch {
                wrong = "The key couldn't be checked. Look at the \(other ? "address and the " : "")internet connection and try again."
            }
        }
    }

    private func save(_ a: Account) {
        if on.isEmpty { return wrong = "Choose at least one model." }
        if !store.keep(Account(a.provider, base: a.base, key: a.key, models: on)) { return wrong = "The phone wouldn't store the key. It works until you close the app." }
        work.again()
        done()
    }
}
