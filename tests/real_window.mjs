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
/** The same in windows of every size: whole screens, half of one, a tablet, a phone. */
const everywhere = async (what, f, ...given) => {
  for (const [width, height] of [[1500, 900], [1280, 720], [1200, 768], [1100, 768], [1050, 700], [960, 1000], [920, 600], [820, 1180], [390, 800]]) {
    await pc.setViewportSize({ width, height })
    await pc.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
    await good(pc, `${what}, ${width} wide`, f, ...given)
  }
  await pc.setViewportSize({ width: 1366, height: 768 })
}

/** What the time shows everywhere, all read at the same moment. */
const times = () => {
  const strip = document.querySelector("#asks .left"), a = S.asks.find(a => a.member); if (!a) return null
  const secs = t => { const m = /(\d+):(\d\d)/.exec(t || ""); return m ? 60 * m[1] + +m[2] : null }
  return { strip: secs(strip.innerText), says: strip.innerText.replace(/\s+/g, " ").trim(), first: strip.parentElement.firstElementChild === strip, card: secs(seatOf(a.member).querySelector(".timer").textContent), top: secs($("yours").textContent), title: secs(document.title) }
}
/** Is anything cut off or covered, or does it stick out? */
const tidy = asked => {
  const seen = e => e.getClientRects().length > 0, at = e => e.getBoundingClientRect(), over = (p, q) => p.some(a => q.some(b => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1))
  const words = e => { const r = document.createRange(); r.selectNodeContents(e); return at(r) }, head = document.querySelector("header"), bad = []
  // What there is to see of someone: a card, or a dial and the words under it.
  const parts = c => c.matches(".round") ? [at(c.querySelector(".dial")), ...[...c.querySelectorAll(".name, .on, .now")].filter(e => seen(e) && e.textContent.trim()).map(words)] : c.id === "welcome" ? [...c.children].filter(seen).map(e => e.textContent.trim() ? words(e) : at(e)) : [at(c)]
  const there = [...document.querySelectorAll(".player, #welcome, #rank, #how")].filter(seen).map(c => [(c.querySelector(".name") || c).textContent.trim().slice(0, 40), parts(c)])
  if (document.documentElement.scrollWidth > innerWidth || $("hall").scrollWidth > $("hall").clientWidth || $("hall").offsetWidth > $("stage").clientWidth) bad.push("the page is too wide")
  for (const c of [...document.querySelectorAll(".plate")].filter(seen)) for (const e of [...c.querySelectorAll(".name, .on, .state")].filter(seen)) if (at(e).top < at(c).top - 1 || at(e).bottom > at(c).bottom + 1 || e.scrollHeight > e.clientHeight + 2) bad.push(`"${e.textContent}" is cut off`)
  there.forEach(([who, p], i) => there.slice(i + 1).forEach(([other, q]) => over(p, q) && bad.push(`${who} covers ${other}`)))
  if (innerWidth > 900) {
    for (const b of [...$("tools").children].filter(seen)) for (const [who, p] of there) if (over([at(b)], p)) bad.push(`${b.textContent} covers ${who}`)
    if (head.scrollWidth > head.clientWidth || head.offsetHeight > 70) bad.push(`the header is ${head.scrollWidth} wide and ${head.offsetHeight} high`)
    if ($("goal").offsetWidth < 100) bad.push(`${$("goal").offsetWidth} are left for the goal`)
    if (asked && innerWidth >= 1200 && !seen($("yours"))) bad.push("no time at the top")
  }
  return bad.join(", ")
}
/** Is everything that belongs to the product above it, and nothing on top of something else? */
const barred = () => {
  const bar = $("prodbar").getBoundingClientRect(), on = [...$("prodbar").children].filter(e => e.getClientRects().length && !e.matches(".gap")), at = on.map(e => e.getBoundingClientRect()), says = e => e.id || "Team and Product", bad = []
  on.forEach((e, i) => { const a = at[i]; if (a.left < bar.left + 4 || a.right > bar.right - 4 || a.bottom > bar.bottom) bad.push(`${says(e)} sticks out`)
    at.slice(i + 1).forEach((b, j) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1 && bad.push(`${says(e)} covers ${says(on[i + 1 + j])}`)) })
  for (const id of ["prodpath", "prodpoint"]) if (!on.includes($(id))) bad.push(`no ${id}`)
  return bad.join(", ")
}
const team = (page, e) => page.evaluate(e => post("team", JSON.stringify({ effort: "", instructions: "", ...e })), e)

try {
  await pc.goto(url)
  await everywhere("the start", tidy)
  for (const [i, role] of ["Foundation engineer", "Interface designer", "Application engineer", "Test engineer", "Data engineer", "Map specialist", "Accessibility tester", "Guide writer", "Demo producer"].entries()) {
    await team(pc, { op: "add", role, model: "", leads: [] })
    await pc.waitForFunction(n => S.team.length === n, i + 1)
    if ([4, 8].includes(i)) await everywhere(`one orchestrator and ${i + 1} agents`, tidy)
  }
  for (const id of await pc.evaluate(() => S.team.map(m => m.id))) await team(pc, { op: "remove", id })
  await pc.waitForFunction(() => !S.team.length)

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
  await good(phone, "three orchestrators on a phone's start screen", tidy)
  await everywhere("three orchestrators before they start", tidy)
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
  await good(phone, "and nothing is cut off", tidy)
  await phone.click("#dash")
  await phone.click("#yours")
  await good(phone, "over the Dashboard a button with the time leads back", () => (board.open || document.activeElement.dataset.id !== S.asks[0].id) && "it doesn't")
  await everywhere("everything fits", tidy, true)
  await pc.click("#tools [data-v=product]")
  await everywhere("what is above the product", barred)
  await pc.click("#prodbar [data-v=team]")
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
