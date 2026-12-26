import Foundation

/// Runs the iPhone app's worker without a phone, like PhoneLender.java: link, provider, API address, key, models. With only "check", asks every real service what it says to a wrong key.
@main struct PhoneLender {
    static func main() async {
        setbuf(stdout, nil)
        Brain.slow = 0.01
        let args = Array(CommandLine.arguments.dropFirst())
        if args.first == "check" {
            for p in Provider.all where !p.base.isEmpty {
                do { print(p.id, "took it:", try await Brain.models(Account(p.id, key: "sk-wrong"))) } catch let e as Failed { print("\(p.id) \(e.kind): \(e.why)") } catch { print(p.id, error) }
            }
            return
        }
        do {
            let account = Account(args[1], base: args[2], key: args[3], models: args[4].components(separatedBy: ","))
            print("MODELS " + (try await Brain.models(account)).joined(separator: ","))
            try await Lender(Host(args[0]), [account]) { print($0) }.run()
        } catch let e as Refused {
            print("REFUSED " + e.why)
        } catch let e as Failed {
            print("REFUSED " + e.why)
        } catch {
            print("IO \(error)")
        }
    }
}
