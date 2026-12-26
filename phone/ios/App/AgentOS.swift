import SwiftUI

@main struct AgentOS: App {
    @StateObject private var store = Store()
    @StateObject private var work = Work()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Home().environmentObject(store).environmentObject(work).tint(Look.go)
                .onAppear { work.store = store }
        }
        .onChange(of: phase) { _, now in if now == .background { work.aside() } }
    }
}

enum Look {
    static let bg = both(0xedf1ee, 0x0b1417), go = both(0x0b6b4f, 0x5fd3a8), on = both(0xffffff, 0x0b1417)

    private static func both(_ light: Int, _ dark: Int) -> Color {
        Color(UIColor { t in
            let c = t.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: CGFloat(c >> 16) / 255, green: CGFloat(c >> 8 & 255) / 255, blue: CGFloat(c & 255) / 255, alpha: 1)
        })
    }
}

struct Big: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration c: Configuration) -> some View {
        c.label.font(.body.weight(.semibold)).frame(maxWidth: .infinity, minHeight: 50).foregroundStyle(Look.on)
            .background(Look.go.opacity(!enabled ? 0.4 : c.isPressed ? 0.7 : 1), in: RoundedRectangle(cornerRadius: 12))
    }
}

/// The first screen: open a session from its link.
struct Home: View {
    @EnvironmentObject private var store: Store
    @EnvironmentObject private var work: Work
    @State private var link = ""
    @State private var wrong: String?
    @State private var showing: Showing?
    @State private var keys = false

    struct Showing: Hashable { let link: String }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        Image("Logo").resizable().frame(width: 72, height: 72).clipShape(RoundedRectangle(cornerRadius: 16)).accessibilityHidden(true)
                        Text("AgentOS").font(.largeTitle.bold())
                        Text("Take part in a session from your iPhone. Ask whoever runs it to press Share and send you the link.").foregroundStyle(.secondary)
                    }.padding(.bottom, 12).listRowBackground(Color.clear).listRowInsets(EdgeInsets())
                }
                Section {
                    HStack {
                        TextField("Session link", text: $link).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled().submitLabel(.go).onSubmit { open(link) }
                        PasteButton(payloadType: String.self) { got in
                            let all = got.joined(separator: " ")
                            Task { @MainActor in link = all; open(all) }
                        }.labelStyle(.iconOnly)
                    }
                    Button("Open session") { open(link) }.buttonStyle(Big()).listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
                }
                if !work.current.isEmpty {
                    Section("Now") {
                        Text(work.status)
                        Button("Leave the session", role: .destructive) { work.leave() }
                    }
                }
                if !store.sessions.isEmpty {
                    Section("Your sessions") {
                        ForEach(store.sessions) { s in Button(s.title) { open(s.shared) } }
                            .onDelete { at in at.map { store.sessions[$0].shared }.forEach(store.forget) }
                    }
                }
                Section("Your own models") {
                    Text(store.accounts.isEmpty ? "With an API key from OpenAI, Google, Anthropic, xAI or another service, its models work for you from this phone. Without one, the host's agents do what you ask for."
                        : "What you ask for is done with \(store.accounts.flatMap(\.using).map(\.title).joined(separator: ", ")), while the app is open.").foregroundStyle(.secondary)
                    Button(store.accounts.isEmpty ? "Add an API key" : "Change API keys or models") { keys = true }
                }
            }
            .scrollContentBackground(.hidden).background(Look.bg)
            .navigationDestination(item: $showing) { Session(link: $0.link) }
            .sheet(isPresented: $keys) { Keys() }
            .alert(wrong ?? "", isPresented: Binding { wrong != nil } set: { if !$0 { wrong = nil } }) {}
        }
    }

    private func open(_ text: String) {
        do {
            showing = Showing(link: store.open(try Host(text).url))
            link = ""
        } catch {
            wrong = error.localizedDescription
        }
    }
}
