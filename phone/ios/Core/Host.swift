import CryptoKit
import Foundation

typealias JSON = [String: Any]

func str(_ d: JSON?, _ key: String) -> String { d?[key] as? String ?? "" }
func number(_ d: JSON?, _ key: String) -> Double { (d?[key] as? NSNumber)?.doubleValue ?? 0 }
func bytes(_ d: JSON) throws -> Data { try JSONSerialization.data(withJSONObject: d, options: [.sortedKeys, .withoutEscapingSlashes]) }  // the same each time, so it can be cached
func parse(_ data: Data) -> Any? { try? JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed]) }

/// The host answered, and the answer is no.
struct Refused: LocalizedError {
    let why: String
    init(_ why: String) { self.why = why }
    var errorDescription: String? { why }
}

/// A connection to the computer that runs the session, from the link they shared. Like `Link` in lend.py.
final class Host: NSObject, URLSessionDelegate, URLSessionTaskDelegate {
    let base: String, token: String, pin: String
    private var session: URLSession!

    init(_ shared: String) throws {
        let link = try NSRegularExpression(pattern: "(https?://[^/#\\s]+)/?#([\\w-]+(?:\\.([0-9a-f]{32}))?)")
        let all = shared as NSString  // it may be shared with some words around it
        guard let m = link.firstMatch(in: shared, range: NSRange(location: 0, length: all.length)) else { throw Refused("That isn't a link from AgentOS's Share button.") }
        base = all.substring(with: m.range(at: 1))
        token = all.substring(with: m.range(at: 2))
        pin = m.range(at: 3).location == NSNotFound ? "" : all.substring(with: m.range(at: 3))
        super.init()
        if !base.hasPrefix("https://") && base.range(of: "^http://(127\\.0\\.0\\.1|localhost):", options: .regularExpression) == nil { throw Refused("That link isn't encrypted.") }
        let how = URLSessionConfiguration.ephemeral
        how.timeoutIntervalForRequest = 60
        if !pin.isEmpty { how.connectionProxyDictionary = [:] }
        session = URLSession(configuration: how, delegate: self, delegateQueue: nil)
    }

    /// A session keeps its delegate until it is told to stop.
    func close() { session.finishTasksAndInvalidate() }

    var url: String { base + "/#" + token }

    /// On the same Wi-Fi the host uses a certificate of its own, which nobody signed, but the link says which one it is.
    static func matches(_ pin: String, _ trust: SecTrust) -> Bool {
        guard let first = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else { return false }
        let hex = SHA256.hash(data: SecCertificateCopyData(first) as Data).map { String(format: "%02x", $0) }.joined()
        return pin.count == 32 && hex.hasPrefix(pin)
    }

    func answer(_ c: URLAuthenticationChallenge) -> (URLSession.AuthChallengeDisposition, URLCredential?) {
        guard !pin.isEmpty, c.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = c.protectionSpace.serverTrust else { return (.performDefaultHandling, nil) }
        return Host.matches(pin, trust) ? (.useCredential, URLCredential(trust: trust)) : (.cancelAuthenticationChallenge, nil)
    }

    func urlSession(_ s: URLSession, didReceive c: URLAuthenticationChallenge, completionHandler done: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let (how, who) = answer(c)
        done(how, who)
    }

    func urlSession(_ s: URLSession, task: URLSessionTask, willPerformHTTPRedirection r: HTTPURLResponse, newRequest: URLRequest, completionHandler done: @escaping (URLRequest?) -> Void) { done(nil) }

    func post(_ path: String, _ body: JSON) async throws -> JSON { try await call(path, body) }

    func get(_ path: String) async throws -> JSON { try await call(path, nil) }

    private func call(_ path: String, _ body: JSON?) async throws -> JSON {
        guard let to = URL(string: base + path) else { throw Refused("That isn't a link from AgentOS's Share button.") }
        var r = URLRequest(url: to)
        r.setValue(token, forHTTPHeaderField: "X-Token")
        r.setValue("agentos", forHTTPHeaderField: "User-Agent")
        if let body {
            r.httpMethod = "POST"
            r.httpBody = try bytes(body)
        }
        let (data, got) = try await session.data(for: r)
        let code = (got as? HTTPURLResponse)?.statusCode ?? 0, d = parse(data) as? JSON
        if code == 200, let d { return d }
        guard [400, 403, 404, 409, 413].contains(code) else { throw URLError(.badServerResponse) }
        let why = str(d, "error")
        throw Refused(why == "bad token" ? "The host ended your access, or the link is old." : why.isEmpty ? "HTTP \(code)" : why)
    }
}
