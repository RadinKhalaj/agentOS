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
const everywhere = async (what, f, given = [], page = pc) => {
  for (const [width, height] of [[1500, 900], [1366, 641], [1280, 720], [1200, 768], [1100, 768], [1050, 700], [960, 1000], [920, 600], [820, 1180], [390, 800]]) {
    await page.setViewportSize({ width, height })
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
    await good(page, `${what}, ${width} wide`, f, ...given)
  }
  await page.setViewportSize({ width: 1366, height: 768 })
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
  const words = e => { const r = document.createRange(); r.selectNodeContents(e); const a = at(r), b = at(e), cut = getComputedStyle(e).overflow === "hidden"; return cut ? { left: Math.max(a.left, b.left), right: Math.min(a.right, b.right), top: Math.max(a.top, b.top), bottom: Math.min(a.bottom, b.bottom) } : a }, head = document.querySelector("header"), bad = []
  // What there is to see of someone: a card, or a dial and the words under it.
  const parts = c => c.matches(".round") ? [at(c.querySelector(".dial")), ...[...c.querySelectorAll(".name, .on, .now")].filter(e => seen(e) && e.textContent.trim()).map(e => e.matches(".says:not(.small) > .now") ? at(e) : words(e))] : c.id === "welcome" ? [...c.children].filter(seen).map(e => e.textContent.trim() ? words(e) : at(e)) : [at(c)]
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
/** Are the versions next to each other or below each other, with everything that belongs to them, and nothing cut off? */
const beside = many => {
  const box = $("prodmany"), at = e => e.getBoundingClientRect(), b = at(box), cards = [...box.children], bad = []
  if (cards.filter(c => c.matches("article")).length !== many) return `${cards.length} cards`
  if (document.documentElement.scrollWidth > innerWidth || box.scrollWidth > box.clientWidth) bad.push("they are too wide")
  if (innerWidth >= 1280 && new Set(cards.filter(c => c.matches("article")).map(c => Math.round(at(c).top))).size > 1) bad.push("they aren't next to each other")
  if (b.height < 150 || at($("prodsays")).bottom > Math.max(innerHeight, document.documentElement.scrollHeight) + 1) bad.push(`${Math.round(b.height)} high`)
  cards.forEach((c, i) => {
    const a = at(c); if (a.left < b.left || a.right > b.right + 1) bad.push(`number ${i + 1} sticks out`)
    for (const e of c.querySelectorAll("button, p, .foot, textarea")) { const r = at(e); if (r.width && (r.left < a.left - 1 || r.right > a.right + 1 || e.matches(".btn") && e.scrollWidth > e.clientWidth + 1)) bad.push(`${e.textContent.slice(0, 20) || e.tagName} doesn't fit into number ${i + 1}`) }
    cards.slice(i + 1).forEach((d, j) => { const r = at(d); if (Math.min(a.right, r.right) - Math.max(a.left, r.left) > 1 && Math.min(a.bottom, r.bottom) - Math.max(a.top, r.top) > 1) bad.push(`number ${i + 1} covers ${i + j + 2}`) }) })
  return bad.join(", ")
}
/** So many agents with long names, all of them at work, and the last three talk. Nothing from AgentOS reaches the page any more after that. */
const crowd = n => {
  window.fetch = () => new Promise(() => {}); const model = Object.keys(S.agents)[0], says = "I can take the shared types and the loader, if you keep the names we have now and tell me before you change any of them"
  lobby.team = S.team = ["Machine learning and data engineer", "Accessibility and internationalization tester", "Backend engineer", "Payments and subscriptions specialist", "Designer", "Infrastructure and deployment engineer",
    "Copywriter", "Real-time collaboration engineer", "QA", "Augmented reality interaction designer", "Map specialist", "Pitch coach"].slice(0, n).map((role, i) => ({ id: "m" + i, role, agent: model, leads: [], instructions: "" }))
  Object.assign(S, { status: "running", goal: "A map of free food", talks: [{ id: "k1", topic: "the shared types", status: "open", members: S.team.slice(-3).map(m => m.id), messages: S.team.slice(-3).map(m => ({ from: m.id, text: says, t: now() })) }],
    tasks: S.team.map((m, i) => ({ id: "t" + i, owner: m.id, title: "Something worth doing " + i, status: ["running", "testing", "pending", "done"][i % 4], depends_on: [], files: [], spans: i % 4 === 2 ? [] : [{ start: now() - 65 * i - 20, agent: model }] })) })
  for (const a of Object.values(S.agents)) a.state ||= "ready"
  draw(); return crew().length === n && talks().length === 1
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
  const other = await open({ viewport: { width: 1366, height: 768 } })
  await other.goto(url)
  await other.waitForFunction(() => S?.team.length === 9)
  for (const n of [3, 5, 7, 9, 12]) {
    assert(await other.evaluate(crowd, n))
    await everywhere(`${n} agents with long names, three of them talking`, tidy, [], other)
  }
  await shot(other, "0-talking")
  await other.close()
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
  await everywhere("everything fits", tidy, [true])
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

  await pc.fill("#text", "Something where neighbours share food")
  await pc.click("#race")
  await pc.click("#racemany label:nth-of-type(3)")
  await good(pc, "the dialog for a race is all in sight", () => [...$("racing").querySelectorAll("button, select, p")].some(e => { const r = e.getBoundingClientRect(); return r.top < 0 || r.bottom > innerHeight }) && "it isn't")
  await pc.click("#racego")
  await pc.locator("#prodmany .option iframe").nth(2).waitFor()
  ok("three versions grow side by side")
  await everywhere("they fit while they grow", beside, [3])
  await pc.waitForFunction(() => S.asks.some(a => a.kind === "ways" && a.until))
  await everywhere("they fit when they are ready", beside, [3])
  await shot(pc, "5-race")
  await phone.click("#asks .go")
  await phone.locator("#prodmany .option img").nth(2).waitFor()
  await good(phone, "a teammate sees pictures of them on a phone", beside, 3)
  await shot(phone, "6-race")
  await phone.locator("#prodmany .option .go").nth(1).click()
  await pc.waitForFunction(() => S.race.rest && !prodSet("ways:race") && prodView()?.state === "on" && prod.see === "main")
  ok("the teammate takes one, and it is the product")
  await pc.waitForFunction(() => S.ended)
  assert(await pc.evaluate(() => S.status === "done" && inLine().length > 2 && inLine().every(t => t.status === "done")))
  await shot(pc, "7-done")
  ok("the team has gone on from it")
  assert.deepEqual(wrong, [])
} catch (e) {
  await shot(pc, "wrong-pc").catch(() => {})
  await shot(phone, "wrong-phone").catch(() => {})
  console.error(e, wrong)
  process.exitCode = 1
}
await running.close()
