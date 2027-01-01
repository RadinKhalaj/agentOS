// The browser's side of real_phone.py.
import { createRequire } from "node:module"
import { createInterface } from "node:readline"
import assert from "node:assert/strict"

const [engine, app, link, shots] = process.argv.slice(2), { [engine]: browser, devices } = createRequire(import.meta.url)("playwright")
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]()
const ask = async what => { console.log("ASK " + what); return JSON.parse((await lines.next()).value) }
const ok = what => console.log("ok: " + what)

const like = devices[engine === "webkit" ? "iPhone 15" : "Pixel 7"]
if (engine === "chromium") like.deviceScaleFactor = 1  // in pictures of a denser screen it draws pages inside pages too small
const running = await browser.launch(engine === "chromium" ? { channel: "chromium" } : {}), phone = await running.newContext({ ...like, serviceWorkers: engine === "webkit" ? "block" : "allow" })  // with one, WebKit goes past our stand-in below
phone.setDefaultTimeout(15_000)
const page = await phone.newPage(), KEY = "sk-secret-of-mine"
const seen = [], wrong = []
page.on("pageerror", e => wrong.push(String(e)))
page.on("console", m => { if (/Content Security Policy|Uncaught/.test(m.text()) && !/^Refused to apply a stylesheet/.test(m.text())) wrong.push(m.text()) })  // Playwright's own stylesheet, for screenshots
phone.on("request", r => seen.push([r.url(), JSON.stringify(r.headers()) + (r.postData() || "")]))
const shot = n => page.screenshot({ path: `${shots}/${engine}-${n}.png` })
const press = text => page.getByRole("button", { name: text }).first().click()
const see = text => page.getByText(text).first().waitFor()

// A stand-in for OpenAI, at its real address.
await phone.route("https://api.openai.com/**", r => {
  const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "authorization,content-type" }
  if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers: cors })
  const good = r.request().headers().authorization === "Bearer " + KEY
  return r.fulfill({ status: good ? 200 : 401, headers: cors, json: good ? { data: [{ id: "gpt-6.3-astra", created: 2 }, { id: "gpt-6.2-sol", created: 1 }] } : { error: { message: "Incorrect API key" } } })
})

try {
  await page.goto(app)
  await see("Your own models")
  await shot("1-start")
  await page.getByLabel("Session link").fill("hello")
  await press("Open session")
  await see("isn't a link from AgentOS")
  ok("a wrong link is refused")

  await press("Add an API key")
  await shot("2-services")
  await press("OpenAI (GPT)")
  await page.getByLabel("API key").fill("sk-typo")
  await press("Continue")
  await see("That key doesn't work")
  await page.getByLabel("API key").fill(KEY)
  await press("Continue")
  assert(await page.getByLabel("GPT-6.3 Astra").isChecked())
  await shot("3-key")
  await press("Save")
  await see("In use")
  ok("a key is checked and kept")
  await press("Back")
  await see("is done with GPT-6.3 Astra")

  await page.getByLabel("Session link").fill("Join us: " + link)
  await press("Open session")
  await see("Join the session")
  assert.equal(await ask("guests"), 0)  // not before they said yes
  await page.getByLabel("Your name").fill("Bo")
  await shot("4-join")
  await press("Join")
  assert.equal(await ask("joined"), "Bo")
  assert.deepEqual(await ask("lends"), ["astra"])
  ok("joined, and our model is offered")
  const inside = page.frameLocator("iframe")
  await inside.getByRole("button", { name: "Use my API keys" }).or(inside.getByRole("button", { name: "Your agents are in" })).waitFor()
  await see("1 model works for you here")
  const size = await inside.locator("body").evaluate(() => [innerWidth, innerHeight, document.documentElement.scrollWidth]), all = page.viewportSize()
  assert(size[0] === all.width && size[1] > all.height - 60 && size[2] <= size[0], "the session doesn't fill the screen: " + size)
  await shot("5-session")
  await inside.locator("#text").fill("Make it blue")
  await inside.locator("#send").click()
  assert.deepEqual(await ask("heard"), ["message", "Make it blue", "Bo"])
  ok("wrote to the orchestrator")
  const choosing = page.waitForEvent("filechooser")
  await inside.getByRole("button", { name: "Attach files" }).click()
  await (await choosing).setFiles({ name: "our idea.txt", mimeType: "text/plain", buffer: Buffer.from("a duck") })
  await inside.locator("#clips").getByText("1 KB").waitFor()
  await shot("5-attached")
  await inside.locator("#send").click()
  const [kind, said, who] = await ask("heard")
  assert(kind === "message" && who === "Bo" && said.startsWith("Look at the attached files.") && said.endsWith("- .agentos/files/our idea.txt"), said)
  assert.deepEqual(await ask("file"), [["our idea.txt", "a duck"]])
  await inside.locator("#clips > span").waitFor({ state: "detached" })
  ok("sent a file")
  await inside.locator("#mineown").click()
  await see("In use")
  await press("Back")
  await see("1 model works for you here")
  ok("the session's page opens the keys")

  await page.reload()
  await see("1 model works for you here")
  assert.equal(await ask("guests"), 1)
  ok("still in after a reload, as the same person")

  let lost = 0
  await page.route(new URL("/", link).href, r => lost++ < 2 ? r.abort() : r.continue())
  await page.reload()
  await inside.getByRole("button", { name: "Your agents are in" }).waitFor({ timeout: 40_000 })
  assert.equal(lost, 3)
  await page.waitForTimeout(8000)
  assert.equal(lost, 3)  // and then it stays
  await page.unroute(new URL("/", link).href)
  ok("the session's page comes again after it got lost on the way")

  // What is kept can't be read as it is.
  const kept = await page.evaluate(async () => {
    const db = await new Promise(d => { const r = indexedDB.open("agentos"); r.onsuccess = () => d(r.result) }), s = db.transaction("kept").objectStore("kept")
    const all = await new Promise(d => { const r = s.getAll(); r.onsuccess = () => d(r.result) })
    return all.map(x => x.data ? new TextDecoder("latin1").decode(x.data) : String(x.extractable)).join("|") + JSON.stringify(localStorage)
  })
  assert(!kept.includes(KEY) && kept.includes("false"), "the key is readable")

  if (engine === "chromium") {  // push services can't be reached in a test, so the browser's part is played here
    await phone.grantPermissions(["notifications"], { origin: new URL(app).origin })
    await page.evaluate(() => {
      const had = {}
      PushManager.prototype.getSubscription = async () => null
      PushManager.prototype.subscribe = async how => (had.key = how.applicationServerKey.length, { endpoint: "https://fcm.googleapis.com/fcm/send/abc" + had.key })
    })
    await press("Keys"); await press("OpenAI (GPT)"); await page.getByText("Models to use").waitFor(); await press("Save"); await press("Back")
    assert.equal(await ask("address"), "https://fcm.googleapis.com/fcm/send/abc65")
    const cdp = await phone.newCDPSession(page), other = await phone.newPage()
    await other.goto("about:blank")
    await other.bringToFront()
    const [worker] = phone.serviceWorkers(), said = () => worker.evaluate(async () => (await registration.getNotifications()).map(n => [n.title, n.body]))
    await worker.evaluate(() => { WindowClient.prototype.__defineGetter__("visibilityState", () => "hidden") })  // headless pages are always "visible"
    await inside.locator("body").evaluate(() => Object.defineProperty(document, "hidden", { get: () => true }))
    await new Promise(d => setTimeout(d, 6500))  // looked at a moment ago
    assert.deepEqual(await ask("plan"), ["woken", "Bo", "The plan is ready"])
    await worker.evaluate(() => dispatchEvent(new PushEvent("push")))
    for (let i = 0; i < 50 && !(await said()).length; i++) await new Promise(d => setTimeout(d, 100))
    assert.deepEqual(await said(), [["The plan is ready", "Look at it and approve it, or ask for changes."]])
    await other.close()
    await cdp.detach()
    ok("a notification says that the plan is ready")
  }

  await press("Back")
  await see("Ana's session")
  await ask("lends nothing")
  if (engine === "chromium") assert.equal(await ask("no address"), true)
  await shot("6-back")
  ok("left the session")
  await press("Ana's session")
  await see("1 model works for you here")
  assert.equal(await ask("guests"), 1)
  await ask("remove")
  await see("You are out of the session")
  ok("put out by the host")

  if (engine === "chromium") {  // Playwright can't go offline with a service worker in WebKit
    await page.goto("about:blank")
    await page.goto(app + "#" + encodeURIComponent(link))
    await see("Join the session")
    assert(!page.url().includes("%23") && !page.url().includes("#"), "the link stays in the address")
    await page.evaluate(() => navigator.serviceWorker.ready)
    await phone.setOffline(true)
    await page.reload()
    await see("Join the session")
    ok("opens without a connection")
  }
  for (const [url, all] of seen) assert(!all.includes(KEY) && !url.includes(KEY) || url.startsWith("https://api.openai.com/"), "the key went to " + url)
  assert.deepEqual(wrong, [])
  ok("the key only went to its own service")
} catch (e) {
  await shot("failed")
  console.log((await page.locator("body").innerText()).slice(0, 1500), wrong, String(e.stack).slice(0, 1500))
  console.log("FAILED")
  process.exit(1)
}
await running.close()
process.exit(0)
