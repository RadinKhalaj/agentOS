import Foundation

/// Something the model can put right, so it is told.
struct Wrong: Error {
    let why: String
    init(_ why: String) { self.why = why }
}

/// The project's files for one task, held in memory. Nothing is run and nothing touches the phone's own files.
/// Text is handled as NSString: Swift's own takes a Windows line end for one character, and different spellings of a letter for the same.
final class Project {
    private static let page = 100_000  // characters read at once
    private var files: [String: Data] = [:]
    private var tooBig: Set<String> = []  // only their names were sent
    private let before: [String: Data]
    private var gone: Set<String> = []

    init(_ sent: [JSON]) throws {
        for f in sent {
            guard let path = f["path"] as? String else { throw Failed("crash", "a file without a name") }
            if let data = f["data"] as? String {
                guard let raw = Data(base64Encoded: data) else { throw Failed("crash", "a file that can't be read") }
                files[path] = raw
            } else {
                tooBig.insert(path)
            }
        }
        before = files
    }

    private var paths: [String] { (Array(files.keys) + tooBig).sorted() }

    func list(_ under: String) -> String {
        let at = under.replacingOccurrences(of: "^(\\./)+|^\\.$|/+$", with: "", options: .regularExpression)
        var out = "", shown = 0
        for path in paths where at.isEmpty || path == at || path.hasPrefix(at + "/") {
            shown += 1
            if shown > 2000 { return out + "... and more. List a directory instead." }
            out += path + (files[path].map { " (\($0.count) bytes)" } ?? " (too big to open here)") + "\n"
        }
        return shown == 0 ? "No files there." : out
    }

    func search(_ what: String) throws -> String {
        if what.isEmpty { throw Wrong("Say what to look for.") }
        var out = "", found = 0
        for path in paths {
            guard let all = try? content(path), all.range(of: what, options: [.caseInsensitive, .literal]).location != NSNotFound else { continue }
            for (i, line) in all.components(separatedBy: "\n").enumerated() where (line as NSString).range(of: what, options: [.caseInsensitive, .literal]).location != NSNotFound {
                found += 1
                if found > 200 { return out + "... and more. Search for something more specific." }
                out += "\(path):\(i + 1): \(line.count > 300 ? line.prefix(300) + "..." : line)\n"
            }
        }
        return found == 0 ? "Not found." : out
    }

    func read(_ path: String, _ from: Int) throws -> String {
        let all = try content(path)
        if from < 0 || from > all.length { throw Wrong("The file has \(all.length) characters.") }
        if all.length == 0 { return "(the file is empty)" }
        let to = min(all.length, from + Project.page)
        return all.substring(with: NSRange(location: from, length: to - from)) + (to < all.length ? "\n[Goes on. Read again with from=\(to)]" : "")
    }

    func write(_ path: String, _ text: String) throws {
        for part in path.components(separatedBy: "/") where ["", ".", "..", ".git"].contains(part.lowercased()) { throw Wrong("Give a path inside the project, like src/app.py.") }
        if path.contains("\\") || path.contains("\0") { throw Wrong("Separate directories with /.") }
        for other in paths where other.hasPrefix(path + "/") || path.hasPrefix(other + "/") { throw Wrong("\(other) is in the way.") }
        files[path] = Data(text.utf8)
        tooBig.remove(path)
        gone.remove(path)
    }

    func edit(_ path: String, _ old: String, _ with: String, _ all: Bool) throws {
        let text = try content(path), at = old.isEmpty ? NSRange(location: NSNotFound, length: 0) : text.range(of: old, options: .literal)
        if at.location == NSNotFound { throw Wrong("That text isn't in the file. Read it again and copy the text exactly.") }
        let rest = NSRange(location: at.location + 1, length: text.length - at.location - 1)
        if !all && text.range(of: old, options: .literal, range: rest).location != NSNotFound { throw Wrong("That text is in the file more than once. Include more around it, or set all.") }
        try write(path, text.replacingOccurrences(of: old, with: with, options: .literal, range: all ? NSRange(location: 0, length: text.length) : at))
    }

    func delete(_ path: String) throws {
        guard files[path] != nil || tooBig.contains(path) else { throw Wrong("There is no \(path).") }
        files[path] = nil
        if tooBig.remove(path) != nil || before[path] != nil { gone.insert(path) }
    }

    private func content(_ path: String) throws -> NSString {
        if tooBig.contains(path) { throw Wrong("\(path) is too big to open here.") }
        guard let data = files[path] else { throw Wrong("There is no \(path).") }
        let s = String(decoding: data, as: UTF8.self)
        if Data(s.utf8) != data { throw Wrong("\(path) isn't text.") }
        return s as NSString
    }

    /// What is different now, the way the host wants it.
    func changes() -> [JSON] {
        files.filter { before[$0.key] != $0.value }.map { ["path": $0.key, "data": $0.value.base64EncodedString()] } + gone.map { ["path": $0] }
    }
}
