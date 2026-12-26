import XCTest

/// Uses the app like a person would. tests/real_iphone.py runs the session it joins.
final class Walk: XCTestCase {
    private let app = XCUIApplication(), env = ProcessInfo.processInfo.environment

    private func shot(_ name: String) { try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: env["SHOTS"]!).appendingPathComponent(name + ".png")) }

    @discardableResult private func see(_ text: String, _ seconds: Double = 60) -> XCUIElement {
        let e = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@ OR title CONTAINS %@", text, text)).firstMatch
        XCTAssert(e.waitForExistence(timeout: seconds), "it doesn't say \(text)")
        return e
    }

    private func write(_ text: String, _ field: XCUIElement) {
        XCTAssert(field.waitForExistence(timeout: 60))
        for _ in 0..<5 {  // a simulator that has just started can miss a tap, and typing without focus fails the test
            field.tap()
            let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "hasKeyboardFocus == true"), object: field)
            if XCTWaiter().wait(for: [ready], timeout: 6) == .completed { break }
        }
        field.typeText(text)
    }

    private func press(_ name: String) {
        let b = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", name)).firstMatch
        for _ in 0..<8 {
            if b.waitForExistence(timeout: 5) && b.isHittable { return b.tap() }
            app.swipeUp()  // what is further down isn't there yet
        }
        XCTFail("there is no \(name)")
    }

    override func setUp() { continueAfterFailure = false }

    override func tearDown() {
        if testRun?.totalFailureCount != 0 {
            shot("failed")
            print(app.debugDescription)
        }
    }

    func testAll() {
        // iOS asks whether the app may use the local network
        addUIInterruptionMonitor(withDescription: "allow") { a in
            for name in ["Allow", "OK"] where a.buttons[name].exists { a.buttons[name].tap(); return true }
            return false
        }
        app.launch()
        shot("1-start")
        write("Join us: \(env["LINK"]!)\n", app.textFields["Session link"])
        write("Bo", app.webViews.textFields.firstMatch)
        shot("2-join")
        app.typeText("\n")
        see("Connected to Ana's session")
        shot("3-session")

        // Keys are entered in the app, not on the host's page. A wrong one is turned down by the real services.
        press("Use my API keys")
        see("OpenRouter")
        shot("4-services")
        for service in ["Anthropic", "OpenAI", "Google"] {
            press(service)
            write("sk-wrong", app.secureTextFields.firstMatch)
            press("Continue")
            see("That key doesn't work")
            if service == "OpenAI" { shot("5-wrong") }
            app.alerts.buttons["OK"].tap()
            app.navigationBars.buttons.firstMatch.tap()
        }

        // One that works, with a stand-in on this computer.
        press("Another service")
        write(env["SERVICE"]!, app.textFields.firstMatch)
        write("sk-good", app.secureTextFields.firstMatch)
        press("Continue")
        press("some-model")
        shot("6-models")
        press("Save")
        app.buttons["Done"].tap()
        see("1 model works for you here")
        shot("7-lending")

        // Back in as the same person, from the list, with the key.
        app.terminate()
        app.launch()
        press("Ana's session")
        see("1 model works for you here")
        write("bye", app.webViews.textViews.firstMatch)  // that makes the host end our access
        press("Send")
        see("You are out of the session")
        shot("8-out")
    }
}
