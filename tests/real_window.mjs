// The browser's side of real_window.py.
import { createRequire } from "node:module"
import { writeFileSync } from "node:fs"
import assert from "node:assert/strict"

const [engine, url, known, shots] = process.argv.slice(2), { [engine]: browser, devices } = createRequire(import.meta.url)("playwright")
const ok = what => console.log("ok: " + what), wrong = []
const running = await browser.launch()
const open = async like => {
  const page = await (await running.newContext(like)).newPage()
  page.setDefaultTimeout(60_000)
  page.on("pageerror", e => wrong.push(String(e)))
  return page
}
const pc = await open({ viewport: { width: 1366, height: 768 } }), phone = await open(devices["iPhone 15"])
const shot = (page, n) => page.screenshot({ path: `${shots}/${engine}-window-${n}.png` })
/** Wait until `f` finds nothing to complain about. */
const good = async (page, what, f, ...given) => {
  for (let i = 0, says; ; i++) {
    if (!(says = await page.evaluate(f, ...given))) return ok(what)
    if (i > 40) { await shot(page, "wrong"); assert.fail(`${what}: ${says}`) }
    await page.waitForTimeout(150)
  }
}

/** What the time shows everywhere, all read at the same moment. */
const times = () => {
  const strip = document.querySelector("#asks .left"), a = S.asks.find(a => a.member); if (!a) return null
  const secs = t => { const m = /(\d+):(\d\d)/.exec(t || ""); return m ? 60 * m[1] + +m[2] : null }
  return { strip: secs(strip.innerText), says: strip.innerText.replace(/\s+/g, " ").trim(), first: strip.parentElement.firstElementChild === strip, card: secs(seatOf(a.member).querySelector(".timer").textContent), top: secs($("yours").textContent), title: secs(document.title) }
}
/** Is anything cut off or covered, or does it stick out? */
const tidy = room => {
  const seen = e => e.getClientRects().length > 0, at = e => e.getBoundingClientRect(), over = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1
  const cards = [...document.querySelectorAll(".player")].filter(seen), head = document.querySelector("header"), bad = [], says = c => c.querySelector(".name").textContent
  if (document.documentElement.scrollWidth > innerWidth) bad.push("the page is too wide")
  for (const c of cards) for (const e of [...c.querySelectorAll(".name, .on, .state")].filter(seen)) if (at(e).top < at(c).top - 1 || at(e).bottom > at(c).bottom + 1 || e.scrollHeight > e.clientHeight + 2) bad.push(`"${e.textContent}" is cut off`)
  cards.forEach((c, i) => cards.slice(i + 1).forEach(d => over(at(c), at(d)) && bad.push(`${says(c)} covers ${says(d)}`)))
  if (innerWidth > 900) {
    for (const b of [...document.querySelectorAll("#tools .btn")].filter(seen)) for (const c of cards) if (over(at(b), at(c))) bad.push(`${b.textContent} covers ${says(c)}`)
    if (head.scrollWidth > head.clientWidth || head.offsetHeight > 70) bad.push(`the header is ${head.scrollWidth} wide and ${head.offsetHeight} high`)
    if ($("goal").offsetWidth < 100) bad.push(`${$("goal").offsetWidth} are left for the goal`)
    if (room && !seen($("yours"))) bad.push("no time at the top")
  }
  return bad.join(", ")
}

try {
  await pc.goto(url)
  await pc.click("#share")
  await pc.click("#closed [data-share=internet]")
  await pc.locator("#soon").getByText("Your links are on their way").waitFor()
  await good(pc, "a link that doesn't work yet says so", () => $("share").textContent !== "Getting links" && $("share").textContent)
  assert.equal(await pc.locator("#teamlink").isVisible(), false)
  await shot(pc, "1-links")
  await pc.click("#sharedone")
  writeFileSync(known, "")
  await good(pc, "once it works, the window tells", () => $("share").textContent !== "Your links work" && $("share").textContent)
  await good(pc, "with room for it", tidy, false)
  await pc.click("#share")
  const link = await pc.inputValue("#teamlink")
  await pc.click("#sharedone")

  await phone.goto(link)
  await phone.getByLabel("Your name").fill("Bo")
  await phone.getByRole("button", { name: /^Join/ }).click()
  await pc.locator("#here").getByText("Bo").waitFor()
  ok("a teammate joins on a phone")

  await pc.click("#headsopen")
  await pc.click("#howmany label:nth-of-type(4)")
  await pc.click("#headsave")
  await pc.waitForFunction(() => heads().length === 3)
  await good(phone, "three orchestrators on a phone's start screen", tidy, false)
  await pc.fill("#text", "A map of free food with a guide")
  await pc.click("#send")
  await pc.locator(".ask:not([hidden]) .go").click()
  await Promise.all([pc, phone].map(p => p.locator("#asks .left").waitFor()))
  const a = await pc.evaluate(times), b = await phone.evaluate(times)
  for (const t of [a, b]) {
    assert(t.first && t.strip > 0 && t.strip <= 45 && t.card === t.strip && t.top === t.strip && t.title === t.strip, JSON.stringify(t))
    assert.match(t.says, /to answer\. Then the lead orchestrator decides\.$/)
  }
  assert(Math.abs(a.strip - b.strip) < 10, `${a.strip} and ${b.strip}`)
  ok("an orchestrator asks for another agent, and both see how long they have")
  await shot(pc, "2-asked")
  await shot(phone, "3-asked")
  await good(phone, "on a phone the time and the answers are in view", () => [...document.querySelectorAll("#asks .left, #asks .btn")].some(e => { const r = e.getBoundingClientRect(); return !r.height || r.top < 0 || r.bottom > innerHeight || r.right > innerWidth }) && "they aren't")
  await good(phone, "and nothing is cut off", tidy, false)
  await phone.click("#dash")
  await phone.click("#yours")
  await good(phone, "over the Dashboard a button with the time leads back", () => (board.open || document.activeElement.dataset.id !== S.asks[0].id) && "it doesn't")
  for (const width of [1500, 1280, 1200, 1100, 1024, 920]) {
    await pc.setViewportSize({ width, height: 768 })
    await good(pc, `everything fits into a window ${width} wide`, tidy, width >= 1200)
  }
  await pc.setViewportSize({ width: 1366, height: 768 })
  let now = a
  for (let i = 0; i < 100 && now && now.strip >= a.strip; i++) { await pc.waitForTimeout(200); now = await pc.evaluate(times) }
  assert(!now || now.strip < a.strip, JSON.stringify([a, now]))
  ok("the time runs")

  for (const p of [pc, phone]) {
    await p.locator("#feed").getByText(/No answer within .*, so the lead orchestrator decides now about the Accessibility tester/).waitFor({ state: "attached" })
    await p.locator("#feed").getByText(/You didn't answer within .*, so I decided: the \w+ orchestrator gets the Accessibility tester/).waitFor({ state: "attached" })
    await good(p, "nobody answers, so the lead orchestrator decides", () => (!$("yours").hidden || $("asks").childElementCount || /\d:\d\d/.test(document.title)) && "it still waits for an answer")
  }
  await pc.waitForFunction(() => S.ended)
  assert(await pc.evaluate(() => S.status === "done" && S.tasks.every(t => t.status === "done")))
  await shot(pc, "4-done")
  ok("the new agent's work is in, too")
  assert.deepEqual(wrong, [])
} catch (e) {
  await shot(pc, "wrong-pc").catch(() => {})
  await shot(phone, "wrong-phone").catch(() => {})
  console.error(e, wrong)
  process.exitCode = 1
}
await running.close()
