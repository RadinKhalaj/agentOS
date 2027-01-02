/* The dashboard, the bell and the colours. Loaded before the script in ui.html, whose helpers ($, el, svg, S, events, ...) it uses once it runs. */
"use strict"
const TABS = { now: "Overview", hackathon: "Hackathon", tasks: "Tasks", time: "Timeline", cost: "Cost", models: "Models", terms: "Terminals", past: "Activity", project: "Project", library: "Library" }
const HOSTS = ["project", "library"]  // about this computer, so only for its owner
const ASKED = [...HOSTS, "hackathon"]  // what they show comes from a request of their own
const board = { open: false, tab: "now", key: "", tick: 0, node: "", zoom: 1, unit: "tokens", scope: "run", past: null, asked: 0, big: "", find: "", group: "", run: null, hits: null, more: false, at: null, seen: -1, wait: 0, got: {}, doing: "", wrong: "", others: null, note: "", every: "" }
const PHASE = { running: "build", verifying: "check", testing: "check", reviewing: "check", deciding: "you", merging: "merge" }
const PHASES = { build: "building", check: "tested and reviewed", you: "waiting for you", merge: "merging" }

/* ---- small helpers ---- */
const amount = n => n < 1e3 ? String(Math.round(n)) : n < 1e6 ? (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + "K" : (n / 1e6).toFixed(n < 1e7 ? 2 : 1) + "M"
const money = n => "$" + (n >= 100 ? Math.round(n) : n.toFixed(n && n < .1 ? 3 : 2))
const at_ = t => new Date(t * 1000).toTimeString().slice(0, 5)
const when_ = t => new Date(t * 1000).toTimeString().slice(0, (S.ended || now()) - S.created < 600 ? 8 : 5)  // seconds matter in a short run
const day = t => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " " + at_(t)
const card = (title, note, ...kids) => el("section", "card", title && el("h3", "", title, note && el("small", "", note)), ...kids)
const empty = text => el("p", "empty", text)
const state = t => t.status === "done" ? "merged" : undone(t) ? "undone" : !t.sha ? doing(t) || (t.status === "pending" ? "waiting" : t.status) : t.status === "merging" ? "merged" : active(t) ? `merged, ${t.status === "running" ? "being improved" : doing(t)}` : t.status === "pending" ? "merged, more to do" : "merged, but never approved"
const first = t => t.status === "done" && !t.sent && !t.handovers
const tip = (e, text) => { e.dataset.tip = text; e.setAttribute("tabindex", "0"); e.setAttribute("role", "img"); e.setAttribute("aria-label", text.replaceAll("\n", ", ")); return e }
const seg = (label, options, value, set_) => { const d = el("div", "seg", ...Object.entries(options).map(([k, text]) => { const b = el("button", "", text); b.setAttribute("aria-pressed", k === value); b.dataset.k = label + k; b.onclick = () => { set_(k); board.key = ""; boardDraw() }; return b })); d.setAttribute("role", "group"); d.setAttribute("aria-label", label); return d }
const table = (heads, rows) => el("div", "wide-table", el("table", "", el("thead", "", el("tr", "", ...heads.map(([h, c]) => { const x = el("th", c, h); x.scope = "col"; return x }))), el("tbody", "", ...rows.map(r => el("tr", "", ...r.map((x, i) => { const c = el(i ? "td" : "th", heads[i][1] + (x === null ? " no" : ""), x === null ? "–" : x); if (!i) c.scope = "row"; return c }))))))
/** Something you can switch on for a task: see it before it's merged. */
function holdBox(t) {
  if (!live || !connected || !may("approve") || S.ended || isIn(t) || !["pending", "running", "verifying", "testing", "reviewing"].includes(t.status)) return null
  const c = el("input"); c.type = "checkbox"; c.checked = t.hold ?? S.hold ?? false; c.dataset.k = "hold" + t.id; c.onchange = () => post("hold", JSON.stringify({ task: t.id, on: c.checked }))
  return el("label", "hold", c, "Ask me before this is merged")
}
function holdAll() {
  const c = el("input", "holdall"); c.type = "checkbox"; c.checked = !!S.hold; c.onchange = () => post("hold", JSON.stringify({ on: c.checked }))
  return el("label", "hold", c, "Ask me before each task is merged")
}

/* ---- light or dark ---- */
const LOOKS = { "": ["as this device", "M12 3a9 9 0 1 0 0 18zM12 3a9 9 0 0 1 0 18"], light: ["light", "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6 19 19M19 5l-1.4 1.4M6.4 17.6 5 19"], dark: ["dark", "M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"] }
function theme(next) {
  const root = document.documentElement
  if (next !== undefined) { next ? root.dataset.theme = next : delete root.dataset.theme; try { document.cookie = `agentos-theme=${next}; max-age=31536000; path=/; samesite=lax` } catch {} kept("local", "agentos-theme", next) }  // a cookie, because each project's window has its own port
  const now_ = root.dataset.theme || "", b = $("theme"); b.replaceChildren(svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" })); b.firstChild.append(svg("path", { d: LOOKS[now_][1] }))
  b.title = `Colours: ${LOOKS[now_][0]}`; b.setAttribute("aria-label", b.title + ". Change")
}

/* ---- the bell ---- */
const LEVEL = { needs: "work", bad: "bad", good: "good", reply: "check", info: "" }, born = Date.now() / 1000
let rung = 0, bellFor = ""
const seenIn = () => "agentos-seen:" + (S.id || S.created)
const body = e => ["done", "rollback"].includes(e.kind) ? "" : e.kind === "plan" ? "Look at it and approve it, or ask for changes." : e.text.replace(/^(orchestrator|merged|failed): /, "").replace(e.tell[1] + ". ", "")  // the title is above it
function bell() {
  const news = events.filter(e => e.tell), where = seenIn()
  $("bell").hidden = S.status === "idle" && !news.length
  if (bellFor !== S.id) { bellFor = S.id; rung = 0 }
  if (!$("bellbox").hidden && news.length) kept("local", where, news.at(-1).n)
  const seen = Number(kept("local", where) ?? -1), fresh = news.filter(e => e.n > seen && e.tell[0] !== "info" && !(e.kind === "plan" && S.approved) && !(e.kind === "ask" && !(S.asks || []).some(a => a.id === e.ask)))
  $("unread").hidden = !fresh.length; set($("unread"), fresh.length > 99 ? "99+" : String(fresh.length)); $("bell").setAttribute("aria-label", fresh.length ? `Notifications, ${fresh.length} new` : "Notifications")
  for (const e of events.slice(rung)) if (e.tell && e.tell[0] !== "info" && e.t > born + skew) nudge(e.tell[1], (e.wait ? `${clock_(Math.round(60 * e.wait))} to answer. ` : "") + body(e))
  rung = events.length
  if ($("bellbox").hidden) return
  $("ringbox").hidden = !("Notification" in window) || !isSecureContext || inPhone; $("ring").checked = canRing() && kept("local", "agentos-ring") === "1"
  const key = S.id + news.length + (S.asks || []).length; if ($("news").dataset.for === key) return
  $("news").dataset.for = key
  $("news").replaceChildren(...news.length ? news.slice(-100).reverse().map(e => {
    const b = el("button", (LEVEL[e.tell[0]] || "") + (e.n > board.old ? " new" : ""), el("b", "", e.tell[1]), el("time", "", at_(e.t)), body(e) && el("span", "", line(body(e), 260)))
    b.onclick = () => { ring(false); if (e.ask && question(e.ask)) return; const t = task(e.task); if (t && !(S.asks || []).some(a => a.task === e.task)) { boardShut(); openOne(t.owner || "lead", t.id) } }; return b
  }) : [el("p", "", "Nothing yet. You'll find it here when something needs you, fails or is finished.")])
}
const canRing = () => "Notification" in window && Notification.permission === "granted"
function nudge(title, text) {  // for someone who is in another window and wants to hear about it there
  if (canRing() && kept("local", "agentos-ring") === "1" && (document.hidden || !document.hasFocus()))
    try { const n = new Notification(title, { body: line(text, 200), tag: "agentos" + S.id }); n.onclick = () => { window.focus(); n.close() } } catch {}  // some phones don't allow it this way
}
function ring(on) { board.old = Number(kept("local", seenIn()) ?? -1); $("bellbox").hidden = !on; $("bell").setAttribute("aria-expanded", on); $("news").dataset.for = ""; bell(); if (on) $("bellbox").focus() }

/* ---- opening and drawing ---- */
function boardOpen(tab) { if (tab) board.tab = tab; board.open = true; board.key = ""; boardDraw(); $("boardtabs").querySelector("[aria-selected=true]")?.focus() }
function boardShut() { if (!board.open) return; board.open = false; $("tip").hidden = true; boardDraw() }
function boardStart() {
  theme(); $("theme").onclick = () => theme({ "": "light", light: "dark", dark: "" }[document.documentElement.dataset.theme || ""])
  $("bell").onclick = () => ring($("bellbox").hidden); addEventListener("pointerdown", e => { if (!$("bellbox").hidden && !e.target.closest("#bellbox, #bell")) ring(false) })
  $("ring").onchange = async e => { if (e.target.checked && !canRing()) await Notification.requestPermission(); kept("local", "agentos-ring", e.target.checked && canRing() ? "1" : "0"); if (e.target.checked && !canRing()) tell("Your browser blocks notifications from this page. You can allow them in its settings for this address."); bell() }
  $("dash").onclick = () => board.open ? boardShut() : boardOpen(); $("boardclose").onclick = () => { boardShut(); $("dash").focus() }
  $("boardtabs").replaceChildren(...Object.entries(TABS).map(([k, text]) => { const b = el("button", "", text); b.setAttribute("role", "tab"); b.id = "tab-" + k; b.setAttribute("aria-controls", "boardmain"); b.onclick = () => { board.tab = k; board.key = board.wrong = ""; $("boardmain").scrollTop = 0; boardDraw() }; return b }))
  $("boardtabs").onkeydown = e => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!step) return; const all = Object.keys(TABS).filter(k => !$("tab-" + k).hidden), next = all[(all.indexOf(board.tab) + step + all.length) % all.length]; board.tab = next; board.key = ""; boardDraw(); $("tab-" + next).focus() }
  const show = (e, x, y) => { const t = $("tip"), of = e.target.closest?.("[data-tip]"); t.hidden = !of; if (!of) return; set(t, of.dataset.tip); const r = of.getBoundingClientRect(); x ??= r.left + r.width / 2; y ??= r.top; t.style.left = Math.max(8, Math.min(innerWidth - t.offsetWidth - 8, x + 12)) + "px"; t.style.top = (y - t.offsetHeight - 12 > 8 ? y - t.offsetHeight - 12 : y + 18) + "px" }
  $("boardmain").addEventListener("pointermove", e => show(e, e.clientX, e.clientY)); $("boardmain").addEventListener("focusin", e => show(e)); for (const k of ["pointerleave", "focusout"]) $("boardmain").addEventListener(k, () => $("tip").hidden = true)
  $("boardmain").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches("rect[data-tip]")) e.target.dispatchEvent(new MouseEvent("click", { bubbles: true })) })
}
function boardDraw() {
  if (!S) return
  document.querySelectorAll(".holdall").forEach(c => c.checked = !!S.hold); bell()
  $("dash").hidden = S.status === "idle" && role === "watch"; $("dash").setAttribute("aria-expanded", board.open); $("board").hidden = !board.open
  for (const k of ASKED) $("tab-" + k).hidden = role === "watch" || role !== "host" && HOSTS.includes(k) || !live && !lobby
  if (!board.open) return
  if ($("tab-" + board.tab).hidden) board.tab = "now"
  for (const b of $("boardtabs").children) { const on = b.id === "tab-" + board.tab; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1 }
  $("boardmain").setAttribute("aria-labelledby", "tab-" + board.tab)
  if (board.tab === "terms") return terminals()
  if (board.tab === "past") return activity()
  if (HOSTS.includes(board.tab) && (board.fresh !== board.tab + S.id + S.ended || board.got.project?.checking && Date.now() - board.wait > 1500)) { board.fresh = board.tab + S.id + S.ended; ask_() }
  if (board.tab === "hackathon") {  // others can change something too, so it's asked again now and then
    if (board.fresh !== board.tab + S.id + S.ended || Date.now() - board.wait > (eventBusy() ? 1500 : 6000)) { board.fresh = board.tab + S.id + S.ended; event_() }
    for (const t of $("boardmain").querySelectorAll("[data-since]")) set(t, clock_(Math.round(clock() - t.dataset.since)))
  }
  if (board.tab === "models" && (!board.past || board.asked !== S.id + S.ended)) { board.asked = S.id + S.ended; api("/api/past").then(d => { board.past = d; board.key = ""; boardDraw() }).catch(() => { board.asked = 0 }) }
  const main = $("boardmain"), facts = JSON.stringify([board.tab, S.id, S.status, S.tasks, S.team, S.usage, S.critical, S.asks, S.hold, S.landed, live, connected, main.clientWidth, S.integration?.tests, ...ASKED.includes(board.tab) ? [board.got[board.tab], board.doing, board.wrong, board.others, board.note, board.every, lobby?.team] : []])
  const tick = board.tab === "hackathon" ? Math.floor(Date.now() / 60000) : S.ended || ["models", "cost", "tasks", ...HOSTS].includes(board.tab) ? 0 : Math.floor(Date.now() / 3000)
  if (facts === board.key && (tick === board.tick || !$("tip").hidden || main.contains(document.activeElement))) return  // don't pull anything away from under someone
  if (board.key && [...main.querySelectorAll("video")].some(v => !v.paused)) return  // it would stop
  if (board.key && board.tab === "hackathon" && main.contains(document.activeElement) && document.activeElement.matches("input:not([type=checkbox]), textarea")) return  // least of all while they are typing
  board.key = facts; board.tick = tick
  const focus = main.contains(document.activeElement) && document.activeElement.closest("[data-k]")?.dataset.k, top = main.scrollTop, sides = [...main.querySelectorAll("#graph, .lanes, .wide-table")].map(x => [x.scrollLeft, x.scrollWidth - x.clientWidth - x.scrollLeft < 4])
  $("tip").hidden = true
  main.replaceChildren(...{ now: overview, hackathon: hackathon_, tasks: graph, time: timeline, cost: costs, models: compare, project: project_, library: library_ }[board.tab]().filter(Boolean))
  main.scrollTop = top; main.querySelectorAll("#graph, .lanes, .wide-table").forEach((x, i) => { if (sides[i]) x.scrollLeft = x.matches(".lanes") && sides[i][1] ? x.scrollWidth : sides[i][0] })
  if (focus) main.querySelector(`[data-k="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true })
}
const tiles = list => el("div", "tiles", ...list.filter(Boolean).map(([label, value, note]) => el("div", "tile", el("span", "", label), el("b", "", value), el("span", "", note || "\u00a0"))))
const nothing = () => [card("", "", empty(S.status === "planning" ? "The orchestrator is still planning. There is more to see once the team starts." : "Nothing to show yet. Tell the orchestrator what to build, and it fills up." + (role === "host" && lobby ? " Earlier runs of this project are under Models and Activity." : "")))]

/* ---- how it's going ---- */
function overview() {
  if (!S.tasks.length) return nothing()
  const T = S.tasks, done = T.filter(t => t.status === "done"), busy = T.filter(active), in_ = T.filter(isIn), open_ = in_.filter(active), bad = T.filter(t => shade(t) === "bad"), tried = T.filter(t => t.started && !undone(t) && (t.status === "done" || t.sent || t.handovers || bad.includes(t)))
  const cases = [...T, S.integration].filter(t => t?.tests).flatMap(t => t.tests.cases.map(() => t.tests.passed)), good = cases.filter(Boolean).length
  const row = m => {
    const mine = T.filter(t => t.owner === m.id), t = atWork(mine), next = mine.find(t => t.status === "pending"), talk = talks().find(k => k.members.includes(m.id))
    const last = t && events.findLast(e => e.task === t.id && by(e) === m.id && e.kind !== "out")
    const b = el("button", "who " + (talk ? "chat" : t ? TONE[t.status] : mine.length && mine.every(t => t.status === "done") ? "good" : mine.some(t => shade(t) === "bad") && !next ? "bad" : ""), el("b", "", m.role),
      el("i", "", talk ? "talking" : t ? `${doing(t)}, ${span(now() - (t.phases?.at(-1)?.[1] || t.spans.at(-1)?.start || now()))}` : next ? "waiting" : mine.length ? mine.every(t => t.status === "done") ? "merged" : "stopped" : "free"),
      el("span", "", talk ? "about " + line(talk.topic, 90) : t ? t.title + (t.status === "running" && last ? ": " + line(last.text, 90) : "") : next ? "next: " + next.title : mine.map(t => t.title).join(", ") || "no work yet"))
    if (talk) b.style.setProperty("--tone", "var(--chat)")
    b.dataset.k = "who" + m.id; b.onclick = () => { boardShut(); openOne(m.id) }; return b
  }
  const latest = events.filter(e => e.tell && e.tell[0] !== "reply").slice(-7).reverse()
  return [tiles([["Merged", `${in_.length} of ${T.length}`, open_.length ? `${open_.length} still being tested` : busy.length ? `${busy.length} in progress` : S.ended ? SAYS[S.status] : "none in progress"],
    ["Right the first time", tried.length ? `${done.filter(first).length} of ${tried.length}` : "–", bad.length ? `${bad.length} failed or stopped` : "none failed"],
    ["Test cases passing", cases.length ? `${good} of ${cases.length}` : "–", "written by the orchestrator"],
    S.deadline && !S.ended ? ["Time left", span(S.deadline - now()), `${span(now() - S.created)} so far`] : [S.ended ? "Took" : "Running for", span(now() - S.created), `since ${at_(S.created)}`],
    ["Tokens", amount(S.tokens), S.cost ? money(S.cost) + " reported" : "no cost reported"]]),
  el("div", "cols", card("The team", "", ...crew().map(row)), el("div", "", card("Activity", "", pulse()), el("div", "", "\u00a0"), card("Latest", "", ...latest.length ? latest.map(e => { const t = task(e.task), b = el(t ? "button" : "div", "who " + LEVEL[e.tell[0]], el("b", "", e.tell[1]), el("i", "", at_(e.t))); if (t) b.onclick = () => { boardShut(); openOne(t.owner || "lead", t.id) }; return b }) : [empty("Nothing notable yet.")])))]
}
const STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 43200, 86400]
/** Steps the agents take, over the whole run. */
function pulse() {
  const from = S.created, long = Math.max(60, now() - from), size = STEPS.find(s => long / s <= 40) || 86400, n = Math.ceil(long / size), counts = new Array(n).fill(0)
  for (const e of events) if (e.kind === "tool" || e.kind === "text") { const i = Math.floor((e.t - from) / size); if (i >= 0 && i < n) counts[i]++ }
  const most = Math.max(4, ...counts), W = 400, H = 120, up = 14, left = 26, w = (W - left) / n, s = svg("svg", { viewBox: `0 0 ${W} ${H + 18}`, class: "plot" }), y = v => H - v / most * (H - up)
  const each = size < 60 ? `${size} seconds` : size < 3600 ? size === 60 ? "minute" : `${size / 60} minutes` : size === 3600 ? "hour" : `${size / 3600} hours`
  for (const v of [0, most]) { s.append(svg("line", { class: "grid", x1: left, x2: W, y1: y(v), y2: y(v) })); const t = svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }); t.textContent = v; s.append(t) }
  counts.forEach((c, i) => { const bw = Math.min(24, Math.max(1.5, w - 2)), x = left + i * w + (w - bw) / 2, r = Math.min(4, bw / 2, H - y(c))
    s.append(tip(svg("rect", { class: "hit", x: left + i * w, y: 0, width: w, height: H }), `${when_(from + i * size)}\n${c} step${c === 1 ? "" : "s"}`)); if (i) s.lastChild.setAttribute("tabindex", "-1")
    if (c) s.append(svg("path", { class: "bar", d: `M${x} ${H}V${y(c) + r}Q${x} ${y(c)} ${x + r} ${y(c)}H${x + bw - r}Q${x + bw} ${y(c)} ${x + bw} ${y(c) + r}V${H}Z` })) })
  for (const [x, t, a] of [[left, from, "start"], [W, now(), "end"]]) { const l = svg("text", { x, y: H + 15, "text-anchor": a }); l.textContent = when_(t); s.append(l) }
  return el("div", "", s, el("p", "facts", `What the agents and the orchestrator say and do, per ${each}.`))
}

/* ---- which task needs which ---- */
function graph() {
  const T = S.tasks; if (!T.length) return nothing()
  const by_ = new Map(T.map(t => [t.id, t])), needs = t => t.depends_on.filter(d => by_.has(d)), level = {}
  const depth = (t, seen = []) => level[t.id] ??= seen.includes(t.id) ? 0 : Math.max(-1, ...needs(t).map(d => depth(by_.get(d), [...seen, t.id]))) + 1
  T.forEach(t => depth(t)); const layers = []; T.forEach(t => (layers[level[t.id]] ||= []).push(t.id))
  const links = T.flatMap(t => [...needs(t).map(d => [d, t.id, false]), ...(t.status !== "done" ? t.after || [] : []).filter(d => by_.has(d) && !needs(t).includes(d)).map(d => [d, t.id, true])])
  const before = {}, via = links.map(([a, b]) => { const way = [a]; for (let i = level[a] + 1; i < level[b]; i++) { const gap = `${a}>${b}>${i}`; if (!layers[i].includes(gap)) layers[i].push(gap); way.push(gap) } way.push(b); way.forEach((x, i) => { if (i) (before[x] ||= []).push(way[i - 1]) }); return way })  // an arrow past a column gets a lane of its own there, so it never runs behind a task
  const W = 196, H = 66, GX = 64, GY = 18, deep = id => by_.has(id) ? H : 6, size = l => l.reduce((s, id) => s + deep(id) + GY, -GY), high = Math.max(...layers.map(size)), mid = {}
  layers.forEach((l, i) => { const m = id => (before[id] || []).reduce((s, d) => s + mid[d], 0) / Math.max(1, (before[id] || []).length); if (i) l.sort((a, b) => m(a) - m(b)); let y = (high - size(l)) / 2 + 3; for (const id of l) { mid[id] = y + deep(id) / 2; y += deep(id) + GY } })
  const X = t => level[t.id] * (W + GX) + 3, Y = t => mid[t.id] - H / 2
  const s = svg("svg", { width: layers.length * (W + GX) - GX + 6, height: high + 6, "aria-hidden": "true" }), one = by_.get(board.node), kin = new Set()
  if (one) { const walk = (t, next) => next(t).forEach(o => { if (!kin.has(o.id)) { kin.add(o.id); walk(o, next) } }); walk(one, t => needs(t).map(d => by_.get(d))); const up_ = new Set(kin); kin.clear(); walk(one, t => T.filter(o => needs(o).includes(t.id))); up_.forEach(i => kin.add(i)); kin.add(one.id) }
  const crit = S.ended ? [] : S.critical || []
  links.forEach(([d, id, wait], n) => {
    let x = X(by_.get(d)) + W, y = mid[d], path = `M${x} ${y}`
    for (const stop of via[n].slice(1)) { const i = layers.findIndex(l => l.includes(stop)), x2 = i * (W + GX) + 3, y2 = mid[stop], k = (x2 - x) / 2; path += `C${x + k} ${y} ${x2 - k} ${y2} ${x2} ${y2}`; x = x2; y = y2; if (!by_.has(stop)) path += `H${x += W}` }
    s.append(svg("path", { d: path, class: [crit.length > 1 && crit.includes(d) && crit.includes(id) ? "crit" : isIn(by_.get(d)) ? "met" : "", wait && "wait", one && !(kin.has(d) && kin.has(id)) && "dim"].filter(Boolean).join(" ") }))
  })
  const box = el("div", "", s, ...T.map(t => { const m = S.team.find(m => m.id === t.owner), b = el("button", "node " + shade(t) + (one && !kin.has(t.id) ? " dim" : ""), el("b", "", t.title), el("i", "", state(t) + ((t.hold ?? S.hold) && !isIn(t) && t.status !== "cancelled" ? ", then asks you" : "")), el("i", "", m?.role || ""))
    b.style.cssText = `left:${X(t)}px;top:${Y(t)}px`; b.title = t.title; b.dataset.k = "node" + t.id; b.setAttribute("aria-pressed", t === one); b.onclick = () => { board.node = t === one ? "" : t.id; board.key = ""; boardDraw() }; return b }))
  box.style.cssText = `width:${s.getAttribute("width")}px;height:${s.getAttribute("height")}px`; const g = el("div", "", box); g.id = "graph"
  const key = el("div", "key", ...[crit.length > 1 && ["line", "--work", "longest chain: it decides when everything is done"], ["line", "--soft", "needs work that is merged"], ["line", "--line", "needs work that isn't merged yet"], T.some(t => t.status !== "done" && t.after?.length) && ["line dash", "--line", "waits, because it failed alone"]].filter(Boolean).map(([c, v, text]) => { const k = el("s", c); k.style.setProperty("--c", `var(${v})`); return el("span", "", k, text) }))
  return [card("What needs what", "from left to right", g, el("p", "", ""), key), one ? detail(one) : card("", "", empty("Choose a task to see what it needs and what is waiting for it."), live && !S.ended && may("approve") && S.status !== "idle" && holdAll())]
}
function detail(t) {
  const go = el("button", "btn", "Open"), used = (S.usage || []).filter(u => u.task === t.id), names = ids => ids.map(i => task(i)?.title || i).join(", "), waits = S.tasks.filter(o => o.depends_on.includes(t.id)).map(o => o.id); go.onclick = () => { boardShut(); openOne(t.owner, t.id) }
  return card(t.title, state(t), t.error && t.status !== "done" ? el("p", "facts", t.error + (t.stays ? `. It stays in the product, because ${t.stays}.` : "")) : null, el("p", "facts", [`${name(t.owner)} on ${t.agent}`, t.sent && `sent back ${t.sent}×`, t.handovers && `handed over ${t.handovers}×`, used.length && amount(used.reduce((s, u) => s + u.tokens, 0)) + " tokens"].filter(Boolean).join(", ")),
    t.depends_on.length ? el("p", "facts", "Needs: " + names(t.depends_on)) : null, waits.length ? el("p", "facts", "Waiting for it: " + names(waits)) : null, holdBox(t), el("div", "prompt", t.prompt), go)
}

/* ---- who did what when ---- */
function timeline() {
  const T = S.tasks.filter(t => t.phases?.length || t.spans.length); if (!T.length) return nothing()
  const start = t => t.phases?.[0]?.[1] || t.spans[0].start, from = S.created, to = now(), end_ = Math.max(to, from + 30), order = [...T].sort((a, b) => start(a) - start(b)), ROW_ = 40, top = 30
  const room = Math.max(260, $("boardmain").clientWidth - (innerWidth > 900 ? 262 : 166)), W = Math.round(room * board.zoom), x = t => (t - from) / (end_ - from) * (W - 12) + 2, h = top + order.length * ROW_
  const s = svg("svg", { width: W, height: h, class: "plot" }); s.style.width = W + "px"
  const size = STEPS.find(z => (end_ - from) / z * 70 < W) || 86400
  for (let t = Math.ceil(from / size) * size; t < end_; t += size) { s.append(svg("line", { class: "grid", x1: x(t), x2: x(t), y1: top - 6, y2: h })); if (x(t) > 18 && x(t) < W - 24) { const l = svg("text", { x: x(t), y: 12, "text-anchor": "middle" }); l.textContent = new Date(t * 1000).toTimeString().slice(0, size < 60 ? 8 : 5); s.append(l) } }
  order.forEach((t, i) => {
    const y = top + i * ROW_ + 8, past = t.phases?.length ? t.phases : t.spans.flatMap(z => [["running", z.start], ["pending", z.end || to]]), go = () => { boardShut(); openOne(t.owner, t.id) }
    past.forEach(([what, a], j) => { const kind = PHASE[what], b = Math.min(past[j + 1]?.[1] ?? to, to); if (!kind) return
      const same = PHASE[past[j - 1]?.[0]] === kind; if (same) return; let end = b, k = j + 1; while (PHASE[past[k]?.[0]] === kind) { end = Math.min(past[k + 1]?.[1] ?? to, to); k++ }
      const w = Math.max(2, x(end) - x(a) - 2), r = tip(svg("rect", { x: x(a), y, width: w, height: 20, rx: Math.min(4, w / 2), fill: `var(--b-${kind})` }), `${t.title}\n${PHASES[kind]}: ${span(end - a)}\n${when_(a)} to ${end === to && !S.ended ? "now" : when_(end)}`); r.dataset.k = `${t.id}.${j}`; r.onclick = go; s.append(r) })
    const last = past.at(-1), dot = (at, right, cls, text) => s.append(tip(svg("circle", { class: "end" + cls, cx: Math.min(W - 7, x(at) + right), cy: y + 10, r: 6 }), `${t.title}\n${text}`))
    const in_ = isIn(t) && S.commits?.findLast(c => c.task === t.id && !c.what && !c.undone)?.t  // its tests and the review can come after that
    if (in_) dot(in_, 0, "", `merged at ${when_(in_)}${t.status === "done" ? `, approved at ${when_(last[1])}` : ""}`)
    if (["done", "failed", "cancelled", "blocked"].includes(t.status) && last && !(in_ && t.status === "done")) dot(last[1], 5, t.status === "done" ? "" : " lost", `${t.status === "done" ? "merged" : undone(t) ? "undone" : t.status} at ${when_(last[1])}${t.status !== "done" && t.error ? "\n" + line(t.error, 120) : ""}`)
  })
  const marks = events.filter(e => ["plan", "ask", "rollback", "result"].includes(e.kind) || e.kind === "team" && /approved the plan/.test(e.text))
  for (const e of marks) { const c = Math.max(6, Math.min(W - 8, x(e.t))); s.append(tip(svg("path", { class: "mark", d: `M${c} ${top - 13}l6 6l-6 6l-6 -6Z` }), `${e.tell?.[1] || line(e.text, 80)}\n${when_(e.t)}`)) }
  if (!S.ended) s.append(svg("line", { class: "now", x1: x(to), x2: x(to), y1: top - 6, y2: h }))
  const names = el("div", "names", el("div", "", ""), ...order.map(t => { const b = el("button", "", el("b", "", t.title), el("i", "", name(t.owner))); b.title = t.title; b.onclick = () => { boardShut(); openOne(t.owner, t.id) }; return b }))
  const zoom = (text, label, z) => { const b = el("button", "", text); b.setAttribute("aria-label", label); b.dataset.k = "zoom" + label; b.disabled = z < 1 || z > 32; b.onclick = () => { board.zoom = z; board.key = ""; boardDraw() }; return b }
  return [card("Timeline", "", el("div", "pick", el("div", "key", ...Object.entries(PHASES).map(([k, text]) => { const c = el("s"); c.style.setProperty("--c", `var(--b-${k})`); return el("span", "", c, text) })), el("div", "seg", zoom("–", "Zoom out", board.zoom / 2), zoom("Fit", "Show everything", 1), zoom("+", "Zoom in", board.zoom * 2))), el("p", "", ""),
    el("div", "gantt", names, el("div", "lanes", s)), el("p", "facts", "A dot is where work was merged or stopped, a diamond something about the whole run. Choose a bar to open the task.")),
    card("In numbers", "", table([["Task", "t"], ["Started", ""], ...Object.values(PHASES).map(x => [x[0].toUpperCase() + x.slice(1), ""]), ["Now", "l"]], order.map(t => [el("span", "", t.title, el("small", "", name(t.owner))), when_(start(t)), ...Object.keys(PHASES).map(k => { const s = stretch(t, k, to); return s >= .5 ? span(s) : null }), state(t)])))]
}

/** How long a task spent being built, checked and so on. */
const stretch = (t, kind, to) => { const p = t.phases?.length ? t.phases : t.spans.flatMap(z => [["running", z.start], ["pending", z.end || to]]); return p.reduce((s, [what, a], i) => s + (PHASE[what] === kind ? (p[i + 1]?.[1] ?? to) - a : 0), 0) }

/* ---- what it takes ---- */
const doer = w => isLead(w) ? titled(w) : w === "opinion" ? "Second opinions" : w === "qa" ? "Trying it out" : S.team.find(m => m.id === w)?.role || w || "Other"
function costs() {
  const U = S.usage || []; if (!U.length) return nothing()
  const sum = (list, k) => list.reduce((s, u) => s + u[k], 0), unit = board.unit, show = v => unit === "cost" ? money(v) : amount(v)
  const group = (key, label) => { const m = new Map(); for (const u of U) m.set(key(u), [...m.get(key(u)) || [], u]); return [...m].map(([k, list]) => [label(k), sum(list, unit), list]).filter(r => r[1] > 0).sort((a, b) => b[1] - a[1]) }
  const bars = rows => { const most = rows[0]?.[1] || 1; return rows.length ? el("div", "bars", ...rows.map(([label, v, list]) => { const s = el("s"); s.style.width = v / most * 100 + "%"; const r = el("div", "", el("b", "", label), el("i", "", show(v)), s); return tip(r, `${label}\n${amount(sum(list, "tokens"))} tokens\n${sum(list, "cost") ? money(sum(list, "cost")) : "no cost"} reported\n${sum(list, "turns")} turns`) })) : empty("None of these agents' tools report a cost.") }
  const silent = [...new Set(U.filter(u => !u.cost && u.tokens).map(u => u.agent))], lent = sum(U.filter(u => u.lender), "cost")
  return [tiles([["Tokens", amount(sum(U, "tokens")), "in and out"], ["Reported cost", money(sum(U, "cost")), lent ? `${money(lent)} of it teammates'` : silent.length ? "not the whole bill" : ""], ["Per merged task", S.tasks.some(isIn) ? show(sum(U, unit) / S.tasks.filter(isIn).length) : "–", unit === "cost" ? "reported" : "tokens"], ["Turns", String(sum(U, "turns")), sum(U, "failed") ? `${sum(U, "failed")} failed` : "none failed"]]),
    el("div", "pick", seg("Show", { tokens: "Tokens", cost: "Cost" }, unit, k => board.unit = k), silent.length ? el("span", "facts", `${silent.join(", ")}: no cost reported, so it only counts in tokens.`) : null),
    el("div", "cols", card("By agent", "", bars(group(u => u.who, doer))), card("By task", "with its tests and reviews", bars(group(u => u.task, k => k ? task(k)?.title || k : "The whole project")))),
    card("Every part", "", table([["Agent", "l"], ["Task", "t"], ["Runs on", "l"], ["Turns", ""], ["Time", ""], ["Tokens", ""], ["Cost", ""]], [...U].sort((a, b) => b.tokens - a.tokens).map(u => [doer(u.who), u.task ? task(u.task)?.title || u.task : "The whole project", u.agent + (u.lender ? ` (${u.lender})` : ""), String(u.turns), span(u.seconds), u.tokens ? u.tokens.toLocaleString() : null, u.cost ? money(u.cost) : null])))]
}

/* ---- how models do ---- */
const VENDOR = { claude: "Anthropic", codex: "OpenAI", gemini: "Google", agy: "Google", grok: "xAI" }
function here_() {
  const out = {}
  for (const t of S.tasks) for (const m of new Set(t.spans.map(x => x.agent))) {
    const mine = (S.usage || []).filter(u => u.task === t.id && u.agent === m && !isLead(u.who) && !["opinion", "qa"].includes(u.who)), tokens = mine.reduce((s, u) => s + u.tokens, 0), cost = mine.reduce((s, u) => s + u.cost, 0), merged = t.status === "done" && t.agent === m, over = merged || shade(t) === "bad" || t.agent !== m
    const r = out[m] ||= { merged: 0, gave_up: 0, first_time: 0, sent_back: 0, minutes: 0, tokens: 0, counted: 0, cost: 0, priced: 0 }; if (!over) continue
    r.merged += merged; r.gave_up += !merged; r.first_time += merged && first(t); r.sent_back += t.agent === m ? t.sent || 0 : 0; r.minutes += t.spans.filter(x => x.agent === m).reduce((s, x) => s + (x.end || now()) - x.start, 0) / 60; r.tokens += tokens; r.counted += tokens > 0; r.cost += cost; r.priced += cost > 0
  }
  return out
}
function compare() {
  const all = board.scope === "all" || !S.tasks.length, data = all ? board.past?.models || {} : here_(), n = r => (r.merged || 0) + (r.gave_up || 0)
  const rows = Object.entries(data).filter(([, r]) => n(r)).sort((a, b) => n(b[1]) - n(a[1])), cli = m => S.agents?.[m]?.cli
  const meter = (a, b) => { const s = el("s"); s.style.width = a / b * 100 + "%"; return el("span", "", el("span", "meter", s), `${a} of ${b}`) }
  const runs = board.past?.runs || []
  return [S.tasks.length ? el("div", "pick", seg("Which work", { run: "This run", all: "All projects on this computer" }, all ? "all" : "run", k => board.scope = k)) : null,
    card("Models compared", all ? "every task so far" : "tasks that are over", rows.length ? table([["Model", "l"], ["Right the first time", "l"], ["Taken away", ""], ["Sent back per task", ""], ["Time per task", ""], ["Tokens per task", ""], ["Cost per task", ""]],
      rows.map(([m, r]) => [el("span", "", m, el("small", "", [VENDOR[cli(m)], S.agents?.[m]?.model !== m && S.agents?.[m]?.model].filter(Boolean).join(", "))), meter(r.first_time || 0, n(r)), String(r.gave_up || 0), ((r.sent_back || 0) / n(r)).toFixed(1), span((r.minutes || 0) / n(r) * 60), r.counted ? amount(r.tokens / r.counted) : null, r.priced ? money(r.cost / r.priced) : null])) : empty(all && !board.past ? "Looking." : "No task is finished yet."),
      rows.length ? el("p", "facts", "Harder tasks need more tries, and the orchestrator gives them to stronger models, so a lower number doesn't make a model worse. A dash means its tool doesn't report that.") : null),
    runs.length ? card("Runs of this project", "newest first", table([["What was asked", "t"], ["When", "l"], ["How it ended", "l"], ["Merged", ""], ["Right the first time", ""], ["Took", ""], ["Tokens", ""], ["Cost", ""]], runs.slice(0, 50).map(r => { const b = el("button", "all", r.goal || r.id); b.style.cssText = "border:0;background:none;padding:0;text-align:left;font-weight:600;text-decoration:underline;text-underline-offset:3px"; b.onclick = () => { board.run = r.id; board.find = ""; board.group = ""; board.hits = null; board.tab = "past"; boardDraw() }
      return [b, day(r.created), r.id === S.id && !S.ended ? "running" : (SAYS[r.status] || r.status) + (r.landed ? ", landed" : ""), `${r.merged} of ${r.tasks}`, r.merged ? `${r.first} of ${r.merged}` : null, r.ended ? span(r.ended - r.created) : null, r.tokens ? amount(r.tokens) : null, r.cost ? money(r.cost) : null] }))) : null]
}

/* ---- a terminal for each agent ---- */
const SHELL = /^(?:\w*(?:bash|shell|terminal|exec)\w*): /i
function terminals() {
  const main = $("boardmain"); let box = $("terms"); board.key = ""
  if (!box) { box = el("div"); box.id = "terms"; main.replaceChildren(box) }
  const who = [...crew().map(m => m.id), ...heads().map(seat)]
  for (const x of [...box.children]) if (!who.includes(x.dataset.who)) x.remove()
  if (!who.includes(board.big)) board.big = ""
  box.className = board.big ? "one" : ""
  for (const id of who) {
    let x = [...box.children].find(c => c.dataset.who === id)
    if (!x) { const b = el("button", "", "Enlarge"); x = el("section", "term", el("header", "", el("h3"), b), el("pre")); x.dataset.who = id; x.dataset.at = 0; x.dataset.run = S.id; b.onclick = () => { board.big = board.big === id ? "" : id; terminals(); const p = x.querySelector("pre"); p.scrollTop = p.scrollHeight }; x.querySelector("pre").tabIndex = 0; box.append(x) }
    if (x.dataset.run !== S.id) { x.dataset.run = S.id; x.dataset.at = 0; x.querySelector("pre").replaceChildren() }
    const m = S.team.find(m => m.id === id), t = m && S.tasks.find(t => t.owner === id && active(t)), h = x.querySelector("h3"), pre = x.querySelector("pre"), says = m ? `${m.role}|${onModel(m, t?.agent || m.agent)}, ${t ? doing(t) : "idle"}` : `${titled(who_(id))}|${onModel(leadOf(who_(id)), modelOf(who_(id)))}`
    x.classList.toggle("big", board.big === id); set(x.querySelector("button"), board.big === id ? "Show all" : "Enlarge"); x.querySelector("button").setAttribute("aria-label", `${board.big === id ? "Show all" : "Enlarge"}: ${m?.role || titled(who_(id))}`)
    if (h.dataset.for !== says) { h.dataset.for = says; h.replaceChildren(says.split("|")[0] + " ", el("i", "", says.split("|")[1])); pre.setAttribute("aria-label", says.split("|")[0]) }
    x.style.setProperty("--lamp", t ? { work: "#ffb651", check: "#7fc6ff", merge: "#67d8a0" }[TONE[t.status]] : !m && !S.ended && S.status !== "idle" ? "#7fc6ff" : "#4a6068")
    const from = Math.max(Number(x.dataset.at), 0), stick = !from || pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40, own = new Set(S.tasks.filter(t => t.owner === id).map(t => t.id))
    const add = events.slice(from).filter(e => ["text", "tool", "out", "warn", "error"].includes(e.kind) && (m ? own.has(e.task) && !e.lead : (e.lead || !e.task) && by({ ...e, lead: true }) === id)); x.dataset.at = events.length
    if (add.length || !from) pre.querySelector(".off")?.remove()
    pre.append(...add.slice(-400).map(e => e.kind === "tool" && SHELL.test(e.text) ? el("div", "cmd", "$ " + e.text.replace(SHELL, "")) : el("div", e.kind, e.kind === "tool" ? "> " + e.text : e.text)))
    while (pre.childElementCount > 400) pre.firstChild.remove()
    if (!pre.childElementCount) pre.append(el("div", "off", m ? "Nothing yet." : "It hasn't run anything yet."))
    if (stick) pre.scrollTop = pre.scrollHeight
  }
}

/* ---- everything that happened, and finding it again ---- */
const GROUPS = { "": "Everything", talk: "What was said", work: "Work", checks: "Tests and reviews", problems: "Problems" }
const KIND = { goal: "You asked", plan: "The plan", result: "The result", talk: "Conversation", decision: "Decided", step: "Step", team: "Team", done: "Merged", rollback: "Went back", test: "Tests", verify: "Check", review: "Review", revise: "Sent back", opinion: "Second opinion", qa: "Tried out", audit: "Dependencies", ask: "Asked you", warn: "Warning", error: "Failed", text: "Said while working", tool: "Did" }
function activity() {
  const main = $("boardmain"); board.key = ""
  if (board.run === null) board.run = S.goal ? S.id : ""
  if (!$("find")) {
    const find = el("input"), group = el("select"), runs = el("select"), list = el("section", "card"); find.id = "find"; find.type = "search"; find.placeholder = "Search what was said and done"; find.setAttribute("aria-label", find.placeholder); find.value = board.find; group.setAttribute("aria-label", "Kind"); runs.setAttribute("aria-label", "Runs"); runs.id = "runs"; group.id = "group"; list.append(Object.assign(el("div"), { id: "hits" }))
    group.append(...Object.entries(GROUPS).map(([k, t]) => new Option(t, k))); group.value = board.group
    let later; find.oninput = () => { board.find = find.value; clearTimeout(later); later = setTimeout(look_, 250) }; group.onchange = () => { board.group = group.value; look_() }; runs.onchange = () => { board.run = runs.value; look_() }
    main.replaceChildren(el("div", "pick", find, group, runs), list); board.hits = null
    if (role === "host") api("/api/past").then(d => { board.past = d; choose() }).catch(() => {})
  }
  choose()
  if (!board.hits || board.run === S.id && board.seen !== events.length && Date.now() - board.wait > 3000) look_()
}
function choose() {
  const runs = $("runs"); if (!runs) return
  runs.hidden = role !== "host"; const list = [["", "All runs"], ...(S.goal ? [[S.id, "This run"]] : []), ...(board.past?.runs || []).filter(r => r.id !== S.id).map(r => [r.id, `${day(r.created)}: ${line(r.goal, 50)}`])], key = JSON.stringify(list)
  if (runs.dataset.for !== key) { runs.dataset.for = key; runs.replaceChildren(...list.map(([k, t]) => new Option(t, k))) } runs.value = board.run
}
let asking = 0
async function look_() {
  const mine = ++asking, q = new URLSearchParams({ q: board.find, group: board.group, run: board.run || "" }); board.wait = Date.now(); board.seen = events.length; board.hits ||= []
  try { const d = await api("/api/search?" + q); if (mine !== asking) return; board.hits = d.hits; board.more = d.more; found() } catch (e) { if (mine === asking && $("hits")) $("hits").replaceChildren(empty("The search didn't work: " + e.message)) }
}
function lit(text) {
  const words = board.find.trim().split(/\s+/).filter(Boolean).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")); if (!words.length) return [text]
  return text.split(new RegExp(`(${words.join("|")})`, "gi")).map((x, i) => i % 2 ? el("mark", "", x) : x)
}
function found() {
  const box = $("hits"); if (!box) return
  if (!board.hits.length) return box.replaceChildren(empty(board.find ? "Nothing found. Every word has to appear in the same message." : "Nothing has happened yet."))
  let run = "", when = ""; const out = []
  for (const h of board.hits) {
    if (!board.run && h.run !== run) { run = h.run; out.push(el("h3", "", h.run === S.id ? "This run: " : "", h.goal)) }
    const you = h.kind === "chat" && h.text.startsWith("you: "), who = h.kind === "msg" ? `${h.from} to ${h.to.join(", ")}` : h.kind === "chat" ? you ? person(h.by || "") : "Orchestrator" : KIND[h.kind] || h.kind
    const text = h.kind === "chat" ? h.text.replace(/^(you|orchestrator): /, "") : h.text, own = h.run === S.id, t = own && task(h.task), d = new Date(h.t * 1000).toDateString()
    const b = el(t || !own || board.find ? "button" : "div", "hit" + (board.at === h.run + h.n ? " here" : ""), el("time", "", d !== new Date().toDateString() && d !== when ? day(h.t) : at_(h.t)), el("div", "", el("b", "", who), h.title ? el("small", "", " " + h.title) : null, el("p", "", ...lit(text)))); when = d
    b.onclick = t && !board.find ? () => { boardShut(); openOne(t.owner || "lead", t.id) } : b.tagName === "BUTTON" ? () => { if (!board.find && board.run) return; board.at = h.run + h.n; board.run = h.run; board.find = $("find").value = ""; board.group = $("group").value = ["text", "tool"].includes(h.kind) ? "" : board.group; choose(); look_().then(() => box.querySelector(".here")?.scrollIntoView({ block: "center" })) } : null
    out.push(b)
  }
  if (board.more) out.push(el("p", "facts", "Only the newest 200 are shown. Search for something more specific to see older ones."))
  box.replaceChildren(...out)
}

/* ---- about the project and what you keep for all of them: only for whoever's computer it is ---- */
/** Get what the open tab shows, or have something done about it. True if that worked. */
async function ask_(d, what = "") {
  const tab = board.tab; board.wait = Date.now(); if (d) { board.doing = what || "Working"; board.wrong = ""; board.key = ""; boardDraw() }
  let r = null; try { r = await api("/api/" + tab, d); if (!d || r.packs && r.broken || "checking" in r) board.got[tab] = r } catch (e) { board.wrong = e.message }
  if (d) board.doing = ""
  board.key = ""; boardDraw(); return r
}
const button = (text, act, cls = "btn") => { const b = el("button", cls, text); b.dataset.k = text; b.disabled = !!board.doing; b.onclick = () => act(b); return b }
const field = (label, input) => { input.setAttribute("aria-label", label); return el("label", "field", el("span", "", label), input) }
const trouble = () => board.wrong ? [Object.assign(el("p", "wrong", board.wrong[0].toUpperCase() + board.wrong.slice(1)), { role: "alert" })] : []
const STANDS = { good: "OK", warn: "Could be better", bad: "Needs fixing", unknown: "Not known" }

function project_() {
  const d = board.got.project; if (!d) return board.wrong ? trouble() : [card("", "", empty("Looking..."))]
  const out = trouble(), w = d.waiting
  if (w) {
    const idle = !!lobby, changes = el("details", "", el("summary", "", "What changed"), el("pre", "", w.changed || "Nothing"))
    out.push(card("Maintenance is ready", day(w.when), el("p", "", w.says), el("ul", "plain", ...w.tasks.map(t => el("li", "", t))), changes,
      el("div", "acts", ...idle ? [button(`Bring it into ${w.branch}`, () => ask_({ op: "accept" }, "Merging"), "btn go"), button("Drop it", () => confirm("Drop this maintenance? Your branch stays as it is.") && ask_({ op: "decline" }))] : [],
        w.pull && Object.assign(el("a", "btn", "Open the pull request"), { href: w.pull, target: "_blank", rel: "noopener noreferrer" })), !idle && el("p", "facts", "You can bring it in when this run is over.")))
  }
  const row = i => { const more = i.detail && el("details", "", el("summary", "", i.state === "good" ? "Details" : "What it says"), el("pre", "", i.detail)); return el("li", i.state, el("b", "", i.title), el("i", "", STANDS[i.state]), el("span", "", i.says), more) }
  const fix = d.goal && lobby && button("Have the team fix this", () => { boardShut(); $("text").value = d.goal; $("text").focus(); $("text").scrollTop = 0 })
  const busy = d.checking && !d.checking.startsWith("failed")
  const look = button(busy ? "Checking" : d.now ? "Check again" : "Check now", () => ask_({ op: "check" })); look.disabled ||= !!busy
  out.push(card("How it's doing", d.now ? `${STANDS[d.state].toLowerCase()}, looked at ${day(d.now.t)}` : "", d.now ? el("ul", "checks", ...d.now.items.map(row)) : empty("Nobody has looked yet. A check runs the project's tests, looks for known holes in what it uses and for what is out of date. It uses no model, so it's free."),
    d.checking && el("p", d.checking.startsWith("failed") ? "wrong" : "facts", d.checking), el("div", "acts", look, fix)))
  const lines = [["coverage", "Covered by tests", "%"], ["holes", "Known vulnerabilities", ""], ["outdated", "Dependencies out of date", ""]].map(([k, title, unit]) => trend(title, d.past.filter(p => p[k] != null).map(p => [p.t, p[k]]), unit)).filter(Boolean)
  if (lines.length) out.push(el("div", "cols", ...lines))
  if (S.simulated || lobby?.simulated) return out  // nothing to keep up there
  const s = d.schedule, every = el("select"), when = el("input"), on = el("select"), now_ = board.every || s?.every || "never"
  every.append(new Option("Never", "never"), new Option("Every day", "day"), new Option("Every week", "week")); every.value = now_; every.dataset.k = "every"; every.onchange = () => { board.every = every.value; board.key = ""; boardDraw() }
  for (const x of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]) on.append(new Option(x)); on.value = s?.day || "Monday"; when.type = "time"; when.value = s?.at || "03:17"
  const save = button("Save", async () => { await ask_({ op: "schedule", every: every.value, day: on.value, at: when.value }, "Saving"); if (!board.wrong) board.every = ""; board.key = ""; boardDraw() })
  out.push(card("Maintenance by itself", s ? `every ${s.every === "day" ? "day" : s.day} at ${s.at}` : "off", el("p", "", "It checks the project like above. If something needs fixing, a team does that on a branch of its own, tested and reviewed. You're told, and nothing reaches your branch until you accept it. The team uses your model accounts, up to the limits in your settings, and this computer has to be on."),
    el("div", "pick", field("How often", every), now_ === "week" && field("On", on), now_ !== "never" && field("At", when), save)))
  const box = el("input"); box.type = "checkbox"; box.checked = d.pulls; box.disabled = !d.repo && !d.pulls || !!board.doing; box.dataset.k = "pulls"; box.onchange = () => ask_({ op: "pulls", on: box.checked })
  out.push(card("Pull requests", "", el("label", "hold", box, "Open a pull request after every finished run"), el("p", "facts", d.repo ? `What the orchestrator approved is pushed to a new branch on ${d.repo} and opened as a pull request, as you and without asking first. While one is open, the next run's work is added to it. You merge it yourself.` : d.no_repo[0].toUpperCase() + d.no_repo.slice(1)),
    d.pull && Object.assign(el("a", "", "The last one"), { href: d.pull.url, target: "_blank", rel: "noopener noreferrer" })))
  return out
}
/** One number over time. Not a chart until there are two points. */
function trend(title, points, unit) {
  if (points.length < 2) return null
  points = points.slice(-30); const W = 400, H = 110, left = 40, right = 46, top = 12, vs = points.map(p => p[1]), hi = unit ? 100 : Math.max(4, ...vs), s = svg("svg", { viewBox: `0 0 ${W} ${H + 18}`, class: "plot mini" }), y = v => H - v / hi * (H - top), x = i => left + 6 + i * (W - left - right - 12) / (points.length - 1)
  for (const v of [0, hi]) { s.append(svg("line", { class: "grid", x1: left, x2: W - right, y1: y(v), y2: y(v) })); const t = svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }); t.textContent = v + unit; s.append(t) }
  s.append(svg("path", { class: "trend", d: "M" + points.map((p, i) => `${x(i).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("L") }))
  const step = points.length > 1 ? x(1) - x(0) : 20
  points.forEach((p, i) => { s.append(tip(svg("rect", { class: "hit", x: x(i) - step / 2, y: 0, width: step, height: H }), `${day(p[0])}\n${p[1]}${unit}`)); if (i < points.length - 1) s.lastChild.setAttribute("tabindex", "-1"); s.append(svg("circle", { class: "dot", cx: x(i), cy: y(p[1]), r: i === points.length - 1 ? 4.5 : 2.5 })) })
  const last = svg("text", { class: "now", x: x(points.length - 1) + 9, y: y(vs.at(-1)) + 4 }); last.textContent = vs.at(-1) + unit; s.append(last)
  for (const [i, a] of [[0, "start"], [points.length - 1, "end"]]) { const t = svg("text", { x: x(i), y: H + 15, "text-anchor": a }); t.textContent = new Date(points[i][0] * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }); s.append(t) }
  return card(title, "", s, el("details", "", el("summary", "", "As a table"), table([["When", ""], [title, ""]], points.toReversed().map(p => [day(p[0]), p[1] + unit]))))
}

const save_ = (name, text) => { const a = el("a"); a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000) }
/** Show what a pack brings before it's added, above all what it would run. */
async function offer(d) {
  const p = await ask_({ op: "look", ...d }, "Reading it"); if (!p) return
  const box = el("dialog"), done = () => { box.close(); box.remove() }, yes = el("button", "btn go", "Add it"), no = el("button", "btn last", "Cancel")
  box.setAttribute("aria-label", `Add ${p.name}`); box.id = "offer"
  box.append(el("h2", "", p.name), el("p", "", [p.about, p.author && `By ${p.author}.`].filter(Boolean).join(" ")), el("ul", "plain", ...p.has.map(x => el("li", "", x))))
  if (p.runs.length) box.append(el("p", "wrong", "It has this computer run these commands when its agents are used. Only add it if you trust whoever made it:"), el("pre", "", p.runs.join("\n")))
  box.append(el("div", "acts", yes, no)); no.onclick = done; box.oncancel = () => box.remove()
  yes.onclick = async () => { done(); if (await ask_({ op: "add", ...d }, "Adding")) { board.note = `${p.name} is added.`; board.key = ""; boardDraw() } }
  document.body.append(box); box.showModal()
}
function library_() {
  const d = board.got.library; if (!d) return board.wrong ? trouble() : [card("", "", empty("Looking..."))]
  const out = [...trouble(), ...board.note ? [Object.assign(el("p", "facts", board.note), { role: "status" })] : []], KINDS = { team: "a team", agents: "agents", settings: "settings" }
  const row = (p, ...acts) => el("li", "", el("b", "", p.name), el("i", "", [p.size ? `team of ${p.size}` : "", ...p.kinds.filter(k => k !== "team").map(k => KINDS[k])].filter(Boolean).join(", ") + (p.where === "built in" ? "" : p.author ? `, by ${p.author}` : "")), el("span", "", p.about), el("div", "acts", ...acts))
  const export_ = async p => { const r = await ask_({ op: "export", name: p ? p.id : "" }, "Writing it"); if (!r) return; save_(r.file, r.text); board.note = r.left.length ? `Left out: ${r.left.join("; ")}` : ""; board.key = ""; boardDraw() }
  const share = async p => { const r = await ask_({ op: "export", name: p.id }); if (r && confirm(`GitHub opens with "${p.name}" filled in. It becomes public once you press "Propose changes" there. Go on?`)) window.open(r.propose, "_blank", "noopener") }
  const team = S.team.filter(m => !m.gone).length, name = el("input"); name.placeholder = "Name for this team"; name.setAttribute("aria-label", name.placeholder); name.maxLength = 60
  const form = el("form", "pick", name, el("button", "btn", "Save this team")); form.onsubmit = async e => { e.preventDefault(); if (name.value.trim() && await ask_({ op: "save", name: name.value.trim() }, "Saving")) { board.note = "Saved. You can start with it in any project."; board.key = ""; boardDraw() } }
  out.push(card("Yours", "teams, agents and settings to use again, in all your projects", el("ul", "packs", ...d.packs.map(p => row(p, lobby && p.size > 0 && button("Start with this team", async () => { await post("template", p.id); boardShut() }), button("Export", () => export_(p)),
    p.where !== "built in" && button("Share with everyone", () => share(p)), p.where !== "built in" && button("Remove", () => confirm(`Remove ${p.name}?`) && ask_({ op: "remove", name: p.id }))))),
    ...d.broken.map(([id, why]) => el("p", "wrong", `${id} can't be used: ${why}`)), team > 0 && form))
  const file = el("input"), url = el("input"); file.type = "file"; file.accept = ".toml"; file.hidden = true; file.onchange = async () => { const f = file.files[0]; if (f) offer({ text: await f.text() }) }
  url.placeholder = "Or paste a web address"; url.setAttribute("aria-label", "Web address of a file"); const from = el("form", "pick", button("Choose a file", b => { file.click() }), file, url, el("button", "btn", "Look at it")); from.querySelector("button").type = "button"; from.onsubmit = e => { e.preventDefault(); if (url.value.trim()) offer({ name: url.value.trim() }) }
  out.push(card("From the community", "made by others, and looked at before they're listed", board.others ? board.others.packs.length ? el("ul", "packs", ...board.others.packs.map(p => row(p, p.added ? el("span", "dim", "Added") : button("Look and add", () => offer({ name: p.id }))))) : empty("Nothing is listed yet. Yours could be the first.") : el("p", "facts", "The list comes from GitHub."),
    board.others?.note && el("p", "facts", board.others.note), el("div", "acts", button(board.others ? "Look again" : "Show the list", async () => { const r = await ask_({ op: "community", again: !!board.others }, "Loading"); if (r) { board.others = r; board.key = ""; boardDraw() } }))))
  out.push(card("Move your setup to another computer", "", el("p", "facts", "An export has your agents and settings, never your keys or logins."), el("div", "acts", button("Export my setup", () => export_())), el("h3", "", "Import"), from))
  return out
}
