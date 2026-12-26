import SwiftUI
import WebKit

/// The session's page. It comes from the host's computer, so it gets nothing from us: no script can call into the app, and API
/// keys are only entered and used outside it.
struct Session: View {
    let link: String
    @EnvironmentObject private var store: Store
    @EnvironmentObject private var work: Work
    @State private var keys = false
    @State private var wrong: String?
    @State private var tries = 0

    var body: some View {
        VStack(spacing: 0) {
            if !work.over.isEmpty { Text(work.over).font(.callout).padding(10).frame(maxWidth: .infinity).background(Look.go.opacity(0.15)) }
            if let wrong {
                VStack(alignment: .leading, spacing: 16) {
                    Text("No connection").font(.title2.bold())
                    Text(wrong).foregroundStyle(.secondary)
                    Button("Try again") { self.wrong = nil; tries += 1 }.buttonStyle(Big())
                    Spacer()
                }.padding(24)
            } else {
                Page(link: link, store: store, work: work, keys: $keys, wrong: $wrong).id(tries).ignoresSafeArea(.container, edges: .bottom)
            }
        }
        .background(Look.bg)
        .onAppear { work.fresh() }
        .navigationTitle(work.status).navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $keys) { Keys() }
    }
}

private struct Page: UIViewRepresentable {
    let link: String, store: Store, work: Work
    @Binding var keys: Bool
    @Binding var wrong: String?

    func makeCoordinator() -> Guide { Guide(self) }

    func makeUIView(context: Context) -> WKWebView {
        let how = WKWebViewConfiguration()
        how.applicationNameForUserAgent = "AgentOSPhone"
        let web = WKWebView(frame: .zero, configuration: how)
        web.isOpaque = false
        web.backgroundColor = UIColor(Look.bg)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        context.coordinator.go(web)
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}
}

@MainActor private final class Guide: NSObject, WKNavigationDelegate, WKUIDelegate {
    private let page: Page
    private var host: Host?
    private var address: NSKeyValueObservation?

    init(_ page: Page) { self.page = page }

    func go(_ web: WKWebView) {
        guard let h = try? Host(page.link), let url = URL(string: h.url) else { return }
        host = h
        address = web.observe(\.url) { [weak self] web, _ in Task { @MainActor in self?.moved(web.url) } }
        web.load(URLRequest(url: url))
        page.work.start(h.url)
    }

    /// After joining, the page's address has our own key for this session instead of the shared one.
    private func moved(_ url: URL?) {
        guard let host, let url, let now = try? Host(url.absoluteString), now.base == host.base, now.token != host.token else { return }
        page.store.know(host.url) { $0.own = now.url }
        self.host = now
        page.work.start(now.url)
    }

    private func ours(_ u: URL) -> Bool { host.map { u.absoluteString == $0.base || u.absoluteString.hasPrefix($0.base + "/") } ?? false }

    func webView(_ web: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = a.request.url, !ours(u) else { return decisionHandler(.allow) }
        decisionHandler(.cancel)
        if u.scheme == "agentos" && u.host == "keys" { page.keys = true } else { outside(a) }
    }

    /// Links that open a new window.
    func webView(_ web: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        outside(a)
        return nil
    }

    private func outside(_ a: WKNavigationAction) {
        if a.navigationType == .linkActivated, let u = a.request.url, u.scheme == "https" || u.scheme == "http" { UIApplication.shared.open(u) }
    }

    /// On the same Wi-Fi the host uses a certificate of its own. The link says which.
    func webView(_ web: WKWebView, didReceive c: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard let host else { return completionHandler(.performDefaultHandling, nil) }
        let (how, who) = host.answer(c)
        if how == .cancelAuthenticationChallenge {
            page.wrong = "This isn't the computer the link is for. Someone on the network may be listening in, or the session was shared again. Ask for a new link."
        }
        completionHandler(how, who)
    }

    func webView(_ web: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        if (e as NSError).code == NSURLErrorCancelled || page.wrong != nil { return }
        page.wrong = host?.pin.isEmpty ?? true ? "The host can't be reached. Their session may have ended."
            : "The host can't be reached. This link only works on the same Wi-Fi as the host, while their session is open. AgentOS also has to be allowed under Settings, Privacy & Security, Local Network."
    }

    /// iOS drops the page of an app that was away for long.
    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        if let host, let url = URL(string: host.url) { web.load(URLRequest(url: url)) }
    }

    // The page's own questions, which a web view doesn't show by itself.
    func webView(_ web: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) { ask(web, m, false) { _ in completionHandler() } }

    func webView(_ web: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) { ask(web, m, true, completionHandler) }

    private func ask(_ web: WKWebView, _ what: String, _ choice: Bool, _ done: @escaping (Bool) -> Void) {
        guard var on = web.window?.rootViewController else { return done(false) }
        while let next = on.presentedViewController { on = next }
        let a = UIAlertController(title: nil, message: what, preferredStyle: .alert)
        if choice { a.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in done(false) }) }
        a.addAction(UIAlertAction(title: "OK", style: .default) { _ in done(true) })
        on.present(a, animated: true)
    }
}
