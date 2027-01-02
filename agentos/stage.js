/* The picture: who is there, who leads whom and what each is up to. One orchestrator has its team around it. Several make a chart, from whoever
   leads them down to the agents. Anyone can be moved with the cursor. Loaded before the script in ui.html, whose helpers it uses once it runs. */
"use strict"
const BARS = 44, BUCKET = 3  // a dial shows the last couple of minutes. Like on a clock, every moment has its own place, so marks stay where they are

/* ---- what they are up to ---- */
/** With whom. Where one orchestrator leads the others, they talk through it. */
const others_ = (talk, id) => listed(talk.members.filter(i => i !== id && !(headOf() && isLead(id) && isLead(i) && ![id, i].includes(headOf()) && !direct(id).includes(i))).map(i => isLead(i) ? i === headOf() ? "the lead" : leadOf(i).area || `the ${nth(i)}` : name(i)))
function leadDoes(id) {
  const own = S.tasks.filter(t => bossOf(t) === id), tests = own.filter(t => ["testing", "reviewing"].includes(t.status)), yours = own.filter(t => t.status === "deciding").length, many = several(), on = S.status === "running", talk = many && talks().find(k => k.members.includes(id))
  const next_ = on && S.race && !S.race.rest && S.tasks.some(t => t.race && isIn(t)), whole = on && !next_ && S.tasks.length && S.tasks.every(t => !active(t) && t.status !== "pending"), wanted = waiting && (!asked.length || asked.includes(id)), at = own.filter(active).length - yours, kind = tests.every(t => t.status === "testing") ? "in testing" : "in review"
  const busy = S.status === "planning" && id === LEAD || tests.length || wanted || whole || on && !many, tone = S.status === "failed" ? "bad" : S.status === "done" ? "good" : S.status === "approval" && id === LEAD || on && yours && !at ? "work" : talk ? "chat" : busy ? "check" : ""
  if (!many) {
    const chat = talks().length && !S.tasks.some(active) ? new Set(talks().flatMap(k => k.members)).size : 0
    const [big, what] = !on ? ["", SAYS[S.status]] : next_ ? ["", "planning what's next"] : whole ? ["", "testing it all together"] : yours && !at ? ["", "waits for you"] : tests.length ? [tests.length, kind] : chat ? [chat, "talking"] : [at, "at work"]
    return { tone, big, what }
  }
  const about = on && (S.asks || []).find(a => a.member && passed(a) === id); if (about) return { tone: "check", what: `decides about the ${name(about.member)}` }
  const quiet = id === headOf() && !crewOf(id).length ? "waiting for reports" : own.length && own.every(t => t.status === "done") ? "its part is merged" : "waiting"
  return { tone, what: { planning: id === LEAD ? "designing the team" : "waiting for the plan", approval: id === LEAD ? "plan ready" : "ready to start", idle: id === LEAD ? "makes the plan" : leadOf(id).area ? "" : $("hall").clientWidth < 640 ? "part from the plan" : "gets its part from the plan" }[S.status]
    ?? (!on ? SAYS[S.status] : next_ && id === chair() ? "planning what's next" : whole ? id === chair() ? "testing it all together" : "looking at its part" : yours && !at ? "waits for you" : talk ? `talking with ${others_(talk, id)}` : tests.length ? `${tests.length} ${kind}` : wanted ? "answering you" : at ? `${at} at work` : quiet) }
}
function agentDoes(m) {
  if (m.asked) {
    const wish_ = (S.asks || []).find(a => a.member === m.id), who = wish_ && passed(wish_)
    return { tone: who ? "check" : "work", on: onModel(m, m.agent), big: "", what: who ? `${who === headOf() ? "the lead" : "the " + called(who)} decides` : toDecide().includes(wish_) ? "needs your yes" : "asked for", more: S.tasks.find(t => t.owner === m.id)?.title || "" }
  }
  const mine = S.tasks.filter(t => t.owner === m.id), t = atWork(mine), next = mine.filter(t => t.status === "pending"), done = mine.length > 0 && mine.every(t => t.status === "done"), broke = !t && !next.length && mine.some(t => shade(t) === "bad")
  const talk = talks().find(k => k.members.includes(m.id)), spoke = talk?.messages.findLast(x => x.from === m.id), s = t?.spans.at(-1), model = (t || mine.findLast(t => t.spans.length))?.agent || m.agent, a = S.agents[model]
  const after = next.length && next[0].depends_on.map(d => task(d)).filter(d => d && !isIn(d)).map(d => d.title)
  const off = a && a.state !== "ready" ? `, ${a.state}` : ""
  return { t, talk, done, says: !!spoke, on: onModel(m, model) + off, short: (model || "") + off, tone: S.before ? "" : talk ? "chat" : t ? TONE[t.status] : broke ? "bad" : done ? "good" : "", big: talk ? "" : s ? span(now() - s.start) : done ? "✓" : "",
    what: S.before ? "was there last time" : talk ? several() ? `talking with ${others_(talk, m.id)}` : "talking" : t ? doing(t) : broke ? "stuck" : done ? "merged" : next.length ? "waiting" : S.status === "idle" ? "ready" : "free",
    more: talk ? spoke ? line(spoke.text, 110) : "about: " + line(talk.topic, 60) : t ? !several() && t.status === "running" && line(events.findLast(e => e.task === t.id && by(e) === m.id)?.text || "", 60) || t.title : after?.length ? "after " + after.join(", ") : next.length ? "next: " + next[0].title : several() && mine.length ? mine.at(-1).title : "" }
}

/** For a moment after work was sent back to them, unless it's merged already. */
const returned = m => (sentBack[m.id] || 0) > Date.now() && S.tasks.some(t => t.owner === m.id && t.status !== "done")

/* ---- moving them ---- */
let spots = null, grip = null, shown = { rects: {}, boxes: [], follow: {} }  // spots[view][id] = [how far right of the middle its own middle is, how far down its top, who led it then, in which run]
/** With one orchestrator: do its agents stand in rows, because there's no room for an arc? */
const inRows = W => W < 640 || innerWidth <= 900 || !arcs(W)
const viewed = () => { const W = $("hall").clientWidth; return several() ? W < 640 ? "narrow-chart" : "wide-chart" : inRows(W) ? "narrow" : "wide" }
const spotsName = () => "agentos-spots:" + repo
function spotsNow() {
  if (!spots || spots.of !== repo) { try { spots = JSON.parse(kept("local", spotsName())) || {} } catch { spots = {} } spots.of = repo }
  return spots[viewed()] ||= {}
}
const spotsKeep = () => kept("local", spotsName(), JSON.stringify(spots))
const under_ = id => { const m = several() && !isLead(who_(id)) && S.team.find(m => m.id === id); return m ? certain(m) ? ledBy(m).join("+") : "?" : "" }
/** Where someone was put. That's over once somebody else leads them: then they go where they belong now. */
const spotOf = id => { const s = spotsNow()[id]; return s && s[2] === under_(id) ? s : null }
const put_ = (id, x, y) => spotsNow()[id] = [Math.round(x), Math.round(y), under_(id), S.id]
const apart = (a, b) => a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y
/** The team changes from run to run. A place from an earlier one still counts if `free` says so. */
function settled(id, free) { const s = !S.before && spotOf(id); if (!s || s[3] === S.id || free()) return true; delete spotsNow()[id]; return false }
const inside = (v, least, most) => Math.max(least, Math.min(v, Math.max(least, most)))
/** Where someone is: where they were put, or else their place in the picture. */
const placed = (id, r, W, h) => { const s = spotOf(id); return s ? { ...r, x: inside(W / 2 + s[0] - r.w / 2, 4, W - r.w - 4), y: inside(s[1], 4, h - r.h - 4) } : r }
const lowest = rects => Math.max(0, ...Object.entries(rects).map(([id, r]) => (spotOf(id)?.[1] ?? r.y) + r.h))
function gripStart(e) {
  const b = e.target.closest?.(".player"), r = b && shown.rects[b.dataset.id]; if (!r || e.button || e.ctrlKey || grip || document.body.classList.contains("before")) return
  const hall = $("hall"), box = hall.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top + hall.scrollTop, id = b.dataset.id, now_ = spotsNow()
  grip = { id, b, pointer: e.pointerId, x: e.clientX, y: e.clientY, off: [x - r.x - r.w / 2, y - r.y], was: JSON.stringify(now_), on: false, to: "", h: +$("wires").getAttribute("height"),
    along: Object.entries(shown.follow).filter(([m, lead]) => seat(lead) === id && spotOf(m)).map(([m]) => [m, now_[m][0] - (r.x + r.w / 2 - hall.clientWidth / 2), now_[m][1] - r.y]) }
  // With a finger, moving means scrolling. Holding it there first means picking up.
  if (e.pointerType === "touch") grip.hold = setTimeout(() => { if (grip?.hold) { gripUp(); navigator.vibrate?.(12) } }, 350)
}
function gripUp() { grip.on = true; grip.hold = 0; document.body.classList.add("moving"); grip.b.classList.add("held"); try { grip.b.setPointerCapture(grip.pointer) } catch {} }
function gripMove(e) {
  if (!grip || e.pointerId !== grip.pointer) return
  if (!grip.on) { if (Math.hypot(e.clientX - grip.x, e.clientY - grip.y) < 7) return; if (e.pointerType === "touch") return gripEnd(); gripUp() }
  const hall = $("hall"), box = hall.getBoundingClientRect(), W = hall.clientWidth, r = shown.rects[grip.id], edge = e.clientY - box.top < 24 ? -14 : box.bottom - e.clientY < 24 ? 14 : 0; if (!r) return gripEnd()
  if (edge) hall.scrollTop += edge
  const x = e.clientX - box.left, y = e.clientY - box.top + hall.scrollTop, cx = inside(x - grip.off[0], r.w / 2 + 4, W - r.w / 2 - 4), top = inside(y - grip.off[1], 4, grip.h + 300 - r.h)
  put_(grip.id, cx - W / 2, top); for (const [m, dx, dy] of grip.along) put_(m, cx - W / 2 + dx, top + dy)
  const m = several() && !isLead(who_(grip.id)) && editable() && crew().find(m => m.id === grip.id), over_ = m && shown.boxes.find(b => x > b.x && x < b.x + b.w && y > b.y && y < b.y + b.h)?.id
  grip.to = over_ && (ledBy(m).length > 1 || ledBy(m)[0] !== over_ || !certain(m)) ? over_ : ""
  grip.frame ||= requestAnimationFrame(() => { if (grip) grip.frame = 0; if (S) stage() })
}
function gripEnd(back = false) {
  const g = grip; if (!g) return
  clearTimeout(g.hold); grip = null; if (!g.on) return
  document.body.classList.remove("moving"); g.b.classList.remove("held"); g.b.dataset.moved = 1; setTimeout(() => delete g.b.dataset.moved, 60)  // the click that comes next isn't one
  if (back) spots[viewed()] = JSON.parse(g.was); else { spotsKeep(); if (g.to) assign(g.id, g.to, g.was) }
  if (S) stage()
}
function gripKeys(e) {
  if (e.key === "Escape" && grip?.on) { e.stopPropagation(); return gripEnd(true) }
  const id = e.target.dataset?.id, r = e.shiftKey && !document.body.classList.contains("before") && shown.rects[id], by_ = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[e.key]; if (!r || !by_) return
  e.preventDefault(); const W = $("hall").clientWidth, x = r.x + r.w / 2 - W / 2
  for (const [m, lead] of Object.entries(shown.follow)) { const s = seat(lead) === id && spotOf(m); if (s) put_(m, s[0] + by_[0], s[1] + by_[1]) }
  put_(id, inside(x + by_[0], r.w / 2 + 4 - W / 2, W / 2 - r.w / 2 - 4), Math.max(4, r.y + by_[1]))
  spotsKeep(); stage()
}
/** An agent was dropped where another orchestrator has its own. That can mean two things, or nothing. */
function assign(id, to, was) {
  const m = S.team.find(m => m.id === id), had = certain(m) ? ledBy(m) : [], both = heads().filter(i => had.includes(i) || i === to), box = $("assign"), say = (text, go, cls = "") => { const b = el("button", "btn " + cls, text); b.type = "button"; b.onclick = () => { box.onclose = null; box.close(); go() }; return b }
  const lead = ids => () => { delete spotsNow()[id]; spotsKeep(); m.leads = ids; post("team", JSON.stringify({ op: "change", id, leads: ids })); drawn = ""; draw() }, back = () => { spots[viewed()] = JSON.parse(was); spotsKeep(); stage() }
  set($("assignhead"), `Who leads the ${m.role}?`); set($("assignsays"), had.length ? `Now it's ${had.length > 1 ? "shared by" : "led by"} the ${listed(had.map(called))}.` : "So far the plan decides.")
  $("assignacts").replaceChildren(say(`${had.includes(to) ? "Only the" : "The"} ${called(to)}`, lead([to]), "go"), ...had.length && !had.includes(to) ? [say(`${both.length > 2 ? "They all" : "Both"} share it`, lead(both))] : [], say("Only move it in the picture", () => {}), say("Cancel", back, "last"))
  box.onclose = back; box.showModal()
}
/** Whether it's settled who leads an agent. Before a run it can be left to the plan. */
const certain = m => !(lobby && S.status === "idle") || !!m.leads?.length
function stageStart() {
  const p = $("players")
  p.addEventListener("pointerdown", gripStart); addEventListener("pointermove", gripMove); addEventListener("pointerup", e => grip?.pointer === e.pointerId && gripEnd()); addEventListener("pointercancel", e => grip?.pointer === e.pointerId && gripEnd())
  p.addEventListener("touchmove", e => grip?.on && e.preventDefault(), { passive: false }); p.addEventListener("contextmenu", e => grip && e.preventDefault()); p.addEventListener("dragstart", e => e.preventDefault())
  addEventListener("keydown", gripKeys, true)
  $("tidy").onclick = () => { spots[viewed()] = {}; spotsKeep(); stage() }
  $("rankset").onclick = () => headsOpen()
}

/* ---- drawing ---- */
function stage() {
  // While the next plan is being made, those from the last run are still there, though only as a reminder.
  const real = S, last = ["planning", "answered"].includes(S.status) && !crew().length && S.was?.team?.length && (!several() || heads().join() === [LEAD, ...(S.was.leads || []).filter(x => !x.gone).map(x => x.id)].join()) ? S.was : null
  if (last) S = { ...S, ...last, orchestrator: S.orchestrator || last.orchestrator, tasks: [], talks: [], before: true }
  try {
    document.body.classList.toggle("many", several()); document.body.classList.toggle("before", !!last)
    if (several()) chart(); else dials()
    $("tidy").hidden = !Object.keys(shown.rects).some(spotOf)
    document.querySelectorAll(".player").forEach(p => p.setAttribute("aria-expanded", p.dataset.id === look))
  } finally { S = real }
}
const seatOf = id => document.querySelector(`.player[data-id="${CSS.escape(id)}"]`)
const tools_ = { key: "", low: 0 }
/** How far down the buttons at the top left reach if everyone has to start below them, or 0 if they fit beside the lead orchestrator, or lie elsewhere. It counts every button there can be, so nobody moves when one more shows up. */
function underTools(W, rows) {
  const t = $("tools"), many = several(), over = innerWidth > 900 && (many || rows), beside = over && many && W >= 640 && headOf(), key = [W, innerWidth, many, rows, !!beside].join(); if (tools_.key === key) return tools_.low
  const all = [...t.children], was = all.map(e => e.hidden), low = most => { t.style.setProperty("--beside", most); return t.offsetTop + t.offsetHeight }
  t.classList.toggle("flat", many || rows); all.forEach(e => e.hidden = false)
  tools_.low = !over || beside && low(W / 2 - 152 + "px") <= 96 ? 0 : low("none"); if (!over) low("none")
  all.forEach((e, i) => e.hidden = was[i]); tools_.key = key; return tools_.low
}
const corner_ = { key: 0, is: null }
/** How far right and how far down each of them reaches if they stand below each other, with a little room around them. */
function corner() {
  if (corner_.key === innerWidth) return corner_.is
  const t = $("tools"), all = [...t.children], was = all.map(e => e.hidden), flat = t.classList.contains("flat"); t.classList.remove("flat"); all.forEach(e => e.hidden = false)
  Object.assign(corner_, { key: innerWidth, is: all.map(e => [t.offsetLeft + e.offsetLeft + e.offsetWidth + 6, t.offsetTop + e.offsetTop + e.offsetHeight + 4]) }); all.forEach((e, i) => e.hidden = was[i]); t.classList.toggle("flat", flat); return corner_.is
}
function player(id, cls, ...kids) {
  let b = seatOf(id); if (b?.classList.contains(cls)) return b
  b?.remove(); b = el("button", "player " + cls, ...kids); b.dataset.id = id; b.type = "button"; if (id === "lead") b.id = "lead"
  b.onclick = () => { if (!b.dataset.moved) id[0] === "+" ? hire(id.slice(1)) : openOne(id) }
  $("players").append(b); return b
}
/** Everyone else leaves, and the rest are there in this order, which is the one the Tab key takes. */
function only_(ids) {
  const box = $("players"), key = ids.join(); box.querySelectorAll(".player").forEach(p => ids.includes(p.dataset.id) || p.remove())
  if (box.dataset.order === key) return
  box.dataset.order = key; const on = box.contains(document.activeElement) && document.activeElement; box.append(...ids.map(seatOf).filter(Boolean)); if (on) on.focus({ preventScroll: true })
}
function strokes(s, W, H, list) {
  s.setAttribute("width", W); s.setAttribute("height", H); const key = JSON.stringify(list); if (s.dataset.key === key) return
  s.dataset.key = key; s.replaceChildren(...list.map(([tag, a]) => svg(tag, a)))
}

/* ---- one orchestrator, and its team around it ---- */
function dial(id) { const s = svg("svg", { viewBox: "-50 -50 100 100" }); s.append(svg("circle", { class: "face", r: 33 }), svg("path", { class: "rest" }), svg("path", { class: "beat" })); return player(id, "round", el("span", "dial", s, el("span", "")), el("span", "name"), el("span", "on"), el("span", "now")) }
function beats(b, id) {
  const n = new Array(BARS).fill(0), at = t => Math.floor(t / BUCKET), t0 = at(now())
  for (let i = events.length - 1; i >= 0; i--) { const k = at(events[i].t); if (t0 - k >= BARS) break; if (by(events[i]) === id) n[k % BARS]++ }
  let on = "", off = ""
  n.forEach((c, i) => { const a = -Math.PI / 2 + i / BARS * 2 * Math.PI, x = Math.cos(a), y = Math.sin(a), r = 38 + Math.min(12, c ? 3 + c * 2.2 : 0)
    if (c) on += `M${(x * 38).toFixed(1)} ${(y * 38).toFixed(1)}L${(x * r).toFixed(1)} ${(y * r).toFixed(1)}`; else off += `M${(x * 38).toFixed(1)} ${(y * 38).toFixed(1)}l0 .01` })
  b.querySelector(".beat").setAttribute("d", on); b.querySelector(".rest").setAttribute("d", off)
}
/** An arc around the orchestrator, or two: where each dial goes if the words under it are `w` wide. */
function arcAt(n, W, h, { w, out, step, fx, fy }) {
  const lead = [W / 2, h - 236], rx = Math.min(W / 2 - w / 2 - 12, 560), ry = lead[1] - 18
  const arc = (i, k, rx, ry, wide) => { const a = Math.PI / 2 + (k === 1 ? 0 : (.5 - i / (k - 1)) * wide); return [W / 2 + rx * Math.cos(a), lead[1] - ry * Math.sin(a)] }
  return { lead, at: i => i < out ? arc(i, out, rx, ry, Math.min(Math.PI * .86, (out - 1) * step)) : arc(i - out, n - out, rx * fx, ry * fy, Math.min(Math.PI * .86, (n - out - 1) * .95)) }
}
/** How many lines the longest of these names takes if there is this much room. More than three are never shown. */
const nameWide = s => long_(s, "650 14px system-ui, sans-serif"), linesOf = (names, w) => Math.min(3, Math.max(1, ...names.map(name => { let n = 1, line = ""; for (const word of name.split(/\s+/)) { const more = line ? line + " " + word : word; if (line && nameWide(more) > w - 2) { n++; line = word } else line = more } return n })))
const arcs_ = { key: "", is: null }
/** The best arcs in which nobody gets in anybody's way, or null if there are none. Every computer has other letters, so it goes by how wide the names are here. It stays the same as long as the window and the team do.
    `talk` is how many lines there is room for when somebody says something: none if it only fits without a bubble. What matters less has the smaller cost. */
function arcs(W) {
  const names = crew().map(m => m.role), n = names.length, H = innerHeight - 160, key = [W, H, ...names].join("|"); if (arcs_.key === key) return arcs_.is  // what the header and the line of tasks leave
  const shapes = [], sizes = [], word = Math.min(176, Math.max(112, ...names.flatMap(s => s.split(/\s+/)).map(s => nameWide(s) + 2)))
  if (n < 6) for (const step of [.8, .7, .6, .9, 1]) shapes.push({ out: n, step, d: 104, h: 500, cost: 10 * Math.abs(step - .8) })
  if (n > 2) for (const more of [0, 1]) for (const step of [.8, .7, .9]) for (const fx of [.66, .6, .54, .7]) for (const fy of [.42, .46, .5, .54, .58]) for (const h of [640, 600, 560]) { const out = Math.ceil(n * .56) + more; if (out < n) shapes.push({ out, step, fx, fy, d: 78, h, cost: 3 * more + 10 * Math.abs(step - .8) + 25 * Math.abs(fx - .66) + 12 * (fy - .42) + Math.max(0, h - H) / 5 + (n < 6 ? 4 : 0) }) }
  for (let w = 176; w >= word; w -= 4) { const lines = linesOf(names, w); sizes.push({ w, high: 40 + 18 * lines, cost: 6 * (lines - 1) + (176 - w) / 8 }) }
  const taken = corner(), clear = (s, more) => { const { lead, at } = arcAt(n, W, Math.max(H, s.h), s), all = names.map((_, i) => at(i)), words = s.high + more, low = s.d + words
    return all.every((a, i) => taken.every(([right, under]) => a[0] - s.w / 2 >= right || a[1] >= under || a[0] - s.d / 2 >= right && a[1] + s.d >= under) && (a[1] + low <= lead[1] || Math.abs(a[0] - lead[0]) >= (s.w + 138) / 2 + 6)
      && all.slice(i + 1).every(b => { const x = Math.abs(a[0] - b[0]), y = Math.abs(a[1] - b[1]); return x >= s.w + 8 || y >= low || y >= words && x >= (s.w + s.d) / 2 + 6 })) }
  let is = null, least = 1e9
  for (const s of shapes.filter(s => s.h <= H + 40).sort((a, b) => a.cost - b.cost)) {
    if (s.cost >= least) break
    if (!n || clear({ ...s, w: word, high: 58 }, 0)) for (const z of sizes) for (const [talk, cost] of [[3, 0], [2, 1], [1, 3], [0, 6]]) if (s.cost + z.cost + cost < least && clear({ ...s, ...z }, talk && 18 * talk - 6)) { least = s.cost + z.cost + cost; is = { ...s, ...z, talk } }
  }
  Object.assign(arcs_, { key, is }); return is
}
function places(n, W, H, under) {
  const hi = n ? 0 : $("welcome").offsetHeight, wide = innerWidth > 900  // with nobody yet, the welcome is above the orchestrator
  if (inRows(W)) {  // small, and the orchestrator underneath
    const most = W < 640 ? 3 : Math.min(6, Math.floor(W / 122)), rows = Math.ceil(n / most), per = Math.ceil(n / rows) || 1, w = Math.min(W < 640 ? 122 : 160, Math.floor(W / per)), row = [120, 134, 152][linesOf(crew().map(m => m.role), w) - 1], low = n ? rows * row + 12 : Math.max(196, hi + 24), first = under + (n && wide ? inside((H - under - low - 156) / 3, 0, 70) : 0), top = hi && wide ? Math.max(under + hi + 36, H - 190) : first + low
    return { h: Math.max(H, top + 156), w, d: 56, high: row - 62, big: 92, lead: [W / 2, top], at: i => { const r = i / per | 0, k = Math.min(per, n - r * per); return [W * (i % per + .5) / k, first + r * row + 12] } }
  }
  const s = arcs(W), h = Math.max(H, s.h, hi && wide ? .34 * H + hi / 2 + 248 : 0); return { ...s, h, big: 138, ...arcAt(n, W, h, s) }
}
function face(b, big, small, name, on, doing) {
  const c = b.querySelector(".dial > span"), key = big + "|" + small
  if (c.dataset.key !== key) { c.dataset.key = key; c.replaceChildren(String(big), el("small", "", small)) }
  set(b.querySelector(".name"), name); set(b.querySelector(".on"), on); set(b.querySelector(".now"), doing || "")
}
function dials() {
  const team = crew(), hall = $("hall"), W = hall.clientWidth, phone = inRows(W), under = underTools(W, phone), P = places(team.length, W, hall.clientHeight, under), auto = {}
  $("welcome").style.setProperty("--at", phone ? (under + P.lead[1]) / 2 + "px" : "34%")
  const seatAt = ([x, y], w, h) => ({ x: x - w / 2, y, w, h }); auto.lead = seatAt(P.lead, phone ? 220 : 280, P.big + 74)
  team.forEach((m, i) => auto[m.id] = seatAt(P.at(i), P.w, P.d + P.high + 4))
  const h = Math.max(P.h, lowest(auto) + 6), at = {}, mid = r => r.x + r.w / 2, put = (b, r, d) => b.style.cssText = `left:${mid(r).toFixed(1)}px;top:${r.y.toFixed(1)}px;--d:${d}px`
  for (const id in auto) at[id] = settled(id, () => Object.keys(auto).every(o => o === id || spotOf(o) || apart(placed(id, auto[id], W, h), auto[o]))) ? placed(id, auto[id], W, h) : auto[id]
  $("players").style.height = h + "px"; $("rank").hidden = $("ownhead").hidden = $("how").hidden = true
  const lead = dial("lead"), L = at.lead, on = modelOf(LEAD), { tone, big, what } = leadDoes(LEAD), last = events.findLast(e => e.lead && (e.kind === "tool" || e.kind === "text") && by(e) === "lead")
  lead.className = `player round boss ${tone}${grip?.on && grip.id === "lead" ? " held" : ""}`; put(lead, L, P.big); lead.title = ""
  face(lead, big, what, titled(LEAD), on ? effortOf(leadOf(LEAD), on) ? onModel(leadOf(LEAD), on) : `${on}${S.agents[on] ? ", " + S.agents[on].model : ""}` : "", last && !S.ended ? line(last.text, 80) : ""); beats(lead, "lead")
  const wires = [], tall = $("lead").offsetHeight
  for (const m of team) {
    const b = dial(m.id), r = at[m.id], x = mid(r), d = agentDoes(m), word = S.before ? "last time" : d.what; put(b, r, P.d); b.style.width = P.w + "px"; b.style.setProperty("--talk", P.talk ?? 3); b.className = `player round ${d.tone}${d.says ? " says" : ""}${phone ? " small" : P.talk ? "" : " hushed"}${S.before ? " before" : ""}${grip?.on && grip.id === m.id ? " held" : ""}`; b.title = m.instructions || ""
    face(b, S.before ? "" : d.big, phone ? "" : word, m.role, long_(d.on, "12px system-ui, sans-serif") > P.w ? d.short : d.on, phone ? word : d.more); beats(b, m.id)  // a small dial has no room for the word
    // From under its name to the orchestrator, whose dial covers the end. If it was moved, from whichever side is nearer.
    const low = r.y + b.offsetHeight + 5, c = [mid(L), L.y + P.big / 2], below = r.y > L.y + tall, side = !below && low > c[1] - 8, from = below ? [x, r.y + 2] : side ? [x, r.y + P.d / 2] : [x, low], to = below ? [c[0], L.y + tall + 4] : c
    const bend = below || side ? [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2] : [(from[0] + to[0]) / 2 + (from[0] - to[0]) * .2, Math.max((from[1] + to[1]) / 2 + 24, from[1])], back = returned(m)
    const line_ = `M${from.map(v => +v.toFixed(1))}Q${bend.map(v => +v.toFixed(1))} ${to.map(v => +v.toFixed(1))}`, cls = d.talk ? "" : back ? "back" : d.t ? d.tone : d.done ? "fin" : ""
    wires.push(["path", { d: line_, class: cls }], ["path", { d: line_, class: "flow " + cls }])
  }
  // Nobody hired yet: empty seats.
  if (!team.length) for (let i = 0; i < 7; i++) { const a = Math.PI * (.93 - i * .86 / 6), R = Math.min(W / 2 - 60, 520), low = L.y; wires.push(["circle", { r: 24, cx: +(W / 2 + R * Math.cos(a)).toFixed(1), cy: +(low + 40 - (low - 20) * Math.sin(a) * (phone ? .5 : 1)).toFixed(1) }]) }
  $("wires").classList.toggle("busy", S.status === "planning"); strokes($("wires"), W, h, wires)
  // Whoever is talking is joined up, dial to dial.
  const arcs = [], spot = id => { const r = at[id === LEAD ? "lead" : id]; return r && [mid(r), r.y, id === LEAD ? P.big : P.d] }
  for (const k of talks()) { const who = k.members.map(spot).filter(Boolean).sort((a, b) => a[0] - b[0]); who.slice(1).forEach((b, i) => { const a = who[i], y = Math.min(a[2], b[2]) / 2, r = y * .72
    // Level: over the top. Otherwise up from the lower dial and in at the side of the higher one, clear of its name.
    const [lo, hi] = a[1] > b[1] ? [a, b] : [b, a], side = Math.sign(lo[0] - hi[0]) || 1
    arcs.push(lo[1] - hi[1] < 40 ? `M${a[0] + r * .7} ${a[1] + y - r * .7}Q${(a[0] + b[0]) / 2} ${Math.max(4, hi[1] - 20)} ${b[0] - r * .7} ${b[1] + y - r * .7}` : `M${lo[0]} ${lo[1] + y - r}Q${lo[0]} ${hi[1] + y} ${hi[0] + side * r} ${hi[1] + y}`) }) }
  strokes($("links"), W, h, arcs.flatMap(d => [["path", { d }], ["path", { d, class: "flow" }]]))
  only_(["lead", ...team.map(m => m.id)]); shown = { rects: at, boxes: [], follow: {} }
}

/* ---- several orchestrators: who leads whom ---- */
const order_ = { key: "", ids: [] }
/** From left to right, as they were added, but with those next to each other who share agents. */
function inOrder(ids, shared) {
  const key = ids.join() + "|" + shared.map(m => ledBy(m).join("+")).join(); if (order_.key === key) return order_.ids
  const far = row => shared.reduce((n, m) => { const at = ledBy(m).map(i => row.indexOf(i)); return n + 100 * (Math.max(...at) - Math.min(...at) - at.length + 1) }, 0) + row.reduce((n, id, i) => n + Math.abs(i - ids.indexOf(id)), 0)
  let best = ids, least = far(ids)
  const go = (row, rest) => { if (rest.length) return rest.forEach((id, i) => go([...row, id], rest.filter((_, j) => j !== i))); const n = far(row); if (n < least) { least = n; best = row } }
  if (least) go([], ids)
  Object.assign(order_, { key, ids: best }); return best
}
let pen = null
const long_ = (text, font) => { pen ||= document.createElement("canvas").getContext("2d"); pen.font = font; return pen.measureText(text).width }
/** Everyone's place in the chart: the lead orchestrator on top, below it the others, each in a box with its own agents, and between two boxes the agents they share. */
function plot(W, H, under) {
  const phone = W < 640, top = headOf(), team = [...crew(), ...hoped()], own = id => team.filter(m => certain(m) && ledBy(m).length === 1 && ledBy(m)[0] === id), shared = team.filter(m => certain(m) && ledBy(m).length > 1), loose = team.filter(m => !certain(m))
  const direct = top && (own(top).length || shared.some(m => ledBy(m).includes(top)))  // the lead orchestrator has agents of its own only if the user wants that
  const cols = inOrder([...heads().filter(i => i !== top), ...direct ? [top] : []], shared), add = editable() && S.status !== "running" && !S.before, rects = {}, boxes = [], adds = [], follow = {}
  let lanes = cols.map((id, i) => shared.filter(m => ledBy(m).length === 2 && ledBy(m).includes(id) && ledBy(m).includes(cols[i + 1]))), foot = shared.filter(m => !lanes.some(l => l.includes(m))), y
  const anchor = id => id === top ? "own" : id
  for (const id of cols) for (const m of own(id)) follow[m.id] = id
  if (phone) {
    const X = 30, w = W - X - 10, PAD = 8, AH = 50, OH = 56, small = (m, y) => rects[m.id] = { x: X + PAD + 16, y, w: w - 2 * PAD - 16, h: AH }
    const start = under ? under + 8 : 10; if (top) rects[top] = { x: 10, y: start, w: W - 20, h: 68 }
    y = start + (top ? 82 : 40)
    cols.forEach((id, i) => {
      const mine = own(id), h = 2 * PAD + OH + (mine.length ? 4 + mine.length * (AH + 6) : 0) + (add ? 44 : 0); boxes.push({ id, x: X, y, w, h }); rects[anchor(id)] = { x: X + PAD, y: y + PAD, w: w - 2 * PAD, h: OH }
      mine.forEach((m, j) => small(m, y + PAD + OH + 10 + j * (AH + 6))); if (add) adds.push({ id, empty: !mine.length, x: X + PAD + 16, y: y + h - PAD - 36, w: w - 2 * PAD - 16, h: 36 })
      y += h + 10; lanes[i].forEach(m => { small(m, y); y += AH + 10 })
    })
    foot.concat(loose).forEach(m => { small(m, y + 4); y += AH + 8 })
    return { h: Math.max(H, y + 8), rects, boxes, adds, follow, cols, lanes, foot, loose, top, anchor, phone, tall: false, bus: start + 10 }
  }
  const PAD = 10, GAP = 14, STEM = 18, MID = 26, sum = a => a.reduce((x, y) => x + y, 0), below = () => foot.length + loose.length ? 34 : 14
  const lower = under && Math.max(0, under - (top ? 4 : 43)); let OH = 70; y = lower + (top ? 126 : 88)
  const fits = most => { const c = cols.map(id => inside(Math.ceil(own(id).length / most), 1, 2)), n = lanes.filter(l => l.length).length; return { c, n, w: Math.min(236, Math.floor((W - 28 - (cols.length + n - 1) * GAP - sum(c.map(k => 2 * PAD + (k > 1 ? MID : STEM)))) / (sum(c) + n))) } }
  const more = S.status === "running" || add ? 44 : 0, rows = () => Math.max(2, Math.floor((H - y - 2 * PAD - OH - 12 - more - below() - (below() > 14 ? 70 : 0)) / 71))
  let f = fits(rows()); if (f.w < 136) f = fits(99)
  if (cols.some((id, i) => id !== top && long_(titled(id), "650 14.5px system-ui, sans-serif") > f.c[i] * f.w + STEM - 26)) { OH += 19; f = fits(rows()); if (f.w < 136) f = fits(99) }
  if (f.w < 136 && f.n) { foot = shared; lanes = lanes.map(() => []); f = fits(rows()); if (f.w < 136) f = fits(99) }
  const most = Math.max(0, ...cols.map((id, i) => Math.ceil(own(id).length / f.c[i]))), deep = Math.max(most, ...lanes.map(l => l.length)), fw = Math.max(f.w, 210), per = Math.max(1, Math.floor((W - 28 + GAP) / (fw + GAP))), last = Math.ceil((foot.length + loose.length) / per)
  let RG = 8, AH = 63 + (team.some(m => long_(m.role, "650 13.5px system-ui, sans-serif") > f.w - 26) ? 17 : 0)
  const full = AH => y + 2 * PAD + OH + Math.max(most * (AH + RG) + 12 - RG + more, deep * (AH + RG) + 12 - RG) + below() + last * (AH + 10)
  const tall = team.length > 0 && full(AH + 17) <= H; if (tall) AH += 17; else if (full(AH) > H) { AH -= 3; RG = 5 }
  const tight = RG < 8
  const down = Math.round(inside((H - full(AH)) / 4, 0, 34)), boxH = 2 * PAD + OH + (most ? 12 - RG + most * (AH + RG) : 0) + (add ? 44 : 0), width = f.c.map(k => k * f.w + 2 * PAD + (k > 1 ? MID : STEM)); y += down
  if (top) rects[top] = { x: W / 2 - 130, y: lower + 14 + down, w: 260, h: 70 }
  let x = (W - sum(width) - f.n * f.w - (cols.length + f.n - 1) * GAP) / 2
  cols.forEach((id, i) => {
    const mine = own(id), first = y + PAD + OH + 12, two = f.c[i] > 1; boxes.push({ id, x, y, w: width[i], h: boxH }); rects[anchor(id)] = { x: x + PAD, y: y + PAD, w: width[i] - 2 * PAD, h: OH }
    mine.forEach((m, j) => rects[m.id] = { x: x + PAD + (two ? j % 2 * (f.w + MID) : STEM), y: first + (two ? j >> 1 : j) * (AH + RG), w: f.w, h: AH })
    if (add) adds.push({ id, empty: !mine.length, x: x + PAD + (two ? 0 : STEM), y: first + Math.ceil(mine.length / f.c[i]) * (AH + RG), w: two ? width[i] - 2 * PAD : f.w, h: 36 })
    x += width[i] + GAP
    if (lanes[i].length) { lanes[i].forEach((m, j) => rects[m.id] = { x, y: first + j * (AH + RG), w: f.w, h: AH }); x += f.w + GAP }
  })
  const end = Math.max(y + boxH, y + PAD + OH + 12 + deep * (AH + RG) - RG), rest = [...foot, ...loose]
  rest.forEach((m, j) => { const r = Math.floor(j / per), n = Math.min(per, rest.length - r * per); rects[m.id] = { x: W / 2 + (j % per - n / 2) * (fw + GAP) + GAP / 2, y: end + 34 + r * (AH + 10), w: fw, h: AH } })
  return { h: Math.max(H, end + (rest.length ? 34 + last * (AH + 10) : 0) + 12), rects, boxes, adds, follow, cols, lanes, foot, loose, top, anchor, phone, tall, tight, bus: lower + (top ? 105 : 62) + down }
}
/** A line along these points, with round corners. */
function bent(points, r = 9) {
  const to = (a, b, n) => { const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return [a[0] + (b[0] - a[0]) * n / l, a[1] + (b[1] - a[1]) * n / l].map(v => +v.toFixed(1)) }, half = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]) / 2
  return "M" + points[0].map(v => +v.toFixed(1)) + points.slice(1, -1).map((b, i) => { const a = points[i], c = points[i + 2], u = Math.min(r, half(a, b), half(b, c)); return `L${to(b, a, u)}Q${b.map(v => +v.toFixed(1))} ${to(b, c, u)}` }).join("") + "L" + points.at(-1).map(v => +v.toFixed(1))
}
/** A line between two cards, wherever they are. */
function between(a, b) {
  const ax = a.x + a.w / 2, bx = b.x + b.w / 2, n = v => +v.toFixed(1), under_ = b.y - a.y - a.h >= 12, above = a.y - b.y - b.h >= 12
  if ((under_ || above) && Math.abs(ax - bx) > 30 || under_ && b.y - a.y - a.h < 60) { const p = under_ ? a.y + a.h : a.y, q = under_ ? b.y : b.y + b.h, m = n((p + q) / 2); return `M${n(ax)} ${n(p)}C${n(ax)} ${m} ${n(bx)} ${m} ${n(bx)} ${n(q)}` }
  const ay = n(a.y + a.h / 2), by_ = n(b.y + b.h / 2)
  if (Math.abs(ax - bx) < (a.w + b.w) / 2) { const e = Math.max(a.x + a.w, b.x + b.w), o = n(e + 22); return `M${n(a.x + a.w)} ${ay}C${o} ${ay} ${o} ${by_} ${n(b.x + b.w)} ${by_}` }
  const right = bx > ax, p = n(right ? a.x + a.w : a.x), q = n(right ? b.x : b.x + b.w), m = n((p + q) / 2); return `M${p} ${ay}C${m} ${ay} ${m} ${by_} ${q} ${by_}`
}
function chart() {
  const hall = $("hall"), W = hall.clientWidth, P = plot(W, hall.clientHeight, underTools(W)), { top, cols, anchor, phone } = P; hall.classList.toggle("slim", phone)
  const team = [...crew(), ...hoped()], lines = [], links = [], auto = Object.fromEntries(Object.entries(P.rects).map(([id, r]) => [isLead(id) ? seat(id) : id, r]))
  const how = !!lobby && S.status === "idle", h = Math.max(P.h, lowest(auto) + (how ? phone ? 74 : 50 : 10)), at = {}, mid = r => r.x + r.w / 2, half = r => r.y + r.h / 2
  // Whoever leads agents takes its box and them along.
  const by_ = (r, [x, y]) => ({ ...r, x: r.x + x, y: r.y + y }), shift = id => { const k = id === top ? "own" : seat(id), a = auto[k], b = at[k]; return [b.x - a.x, b.y - a.y] }
  for (const [id, r] of Object.entries(auto)) if (!P.follow[id]) at[id] = id === "own" ? r : placed(id, r, W, h)
  for (const b of P.boxes) if (b.id !== top && !settled(seat(b.id), () => P.boxes.every(o => o === b || spotOf(seat(o.id)) || apart(by_(b, shift(b.id)), o)) && (!top || apart(by_(b, shift(b.id)), at[seat(top)])))) at[seat(b.id)] = auto[seat(b.id)]
  const boxes = P.boxes.map(b => by_(b, shift(b.id))), over = r => boxes.find(b => mid(r) > b.x && mid(r) < b.x + b.w && half(r) > b.y && half(r) < b.y + b.h)?.id
  for (const m of team) { const id = P.follow[m.id], there = id ? by_(auto[m.id], shift(id)) : auto[m.id], put = spotOf(m.id) && placed(m.id, auto[m.id], W, h); at[m.id] = put && settled(m.id, () => (!over(put) || over(put) === id) && team.every(o => o === m || spotOf(o.id) || apart(put, auto[o.id]))) ? put : there }
  const A = id => at[id === top ? "own" : seat(id)], still = id => { const a = auto[id], b = at[id]; return Math.abs(a.x - b.x) + Math.abs(a.y - b.y) < 1 }, home = m => { const s = shift(P.follow[m]); return Math.abs(at[m].x - auto[m].x - s[0]) + Math.abs(at[m].y - auto[m].y - s[1]) < 1 }
  const together = (a, b) => talks().some(k => k.members.includes(a) && k.members.includes(b)), ids = []
  $("players").style.height = h + "px"
  const put = (b, r, cls) => { b.className = `player plate ${cls}${spotOf(b.dataset.id) ? " put" : ""}${grip?.on && grip.id === b.dataset.id ? " held" : ""}`; b.style.cssText = `left:${r.x.toFixed(1)}px;top:${r.y.toFixed(1)}px;width:${r.w.toFixed(1)}px;height:${r.h}px`; ids.push(b.dataset.id) }
  const says = (b, name, on, state, now_, title, all = on) => { for (const [k, v] of [["name", name], ["on", on], ["state", state], ["now", now_]]) set(b.querySelector("." + k), v || ""); const full = [name, all, state, now_].filter(Boolean).join(", "); if (b.title !== title) b.title = title; if (b.ariaLabel !== full) b.ariaLabel = full }
  const fit = (texts, w, font = "12px system-ui, sans-serif") => texts.find(t => long_(t, font) <= w) ?? texts.at(-1), ranks = [], tag = i => i === top ? "the lead" : leadOf(i).area || `the ${nth(i)}`
  const card = id => player(id, "plate", el("span", "name"), el("span", "on"), el("span", "state"), el("span", "now"), el("span", "timer"))
  const drawLead = id => { const x = leadOf(id), d = leadDoes(id), on = onModel(x, modelOf(id)), led = cols.filter(i => i !== top); put(card(seat(id)), at[seat(id)], `boss ${d.tone}${id === top ? " top" : ""}${on ? "" : " vacant"}`)
    const runs = on || "the first one picks its model"; says(seatOf(seat(id)), titled(id), id !== top ? runs : fit([`${runs}, leads ${listed(led.map(tag))}`, `${runs}, leads ${led.length} others`, `leads ${led.length} others`], at[seat(id)].w - 28), d.what, "", x.instructions || "", id === top ? `${runs}, leads the ${listed(led.map(called))}` : undefined) }
  const drawAgent = m => { const d = agentDoes(m), who = certain(m) ? ledBy(m) : [], b = card(m.id); if (!m.asked) set(b.querySelector(".timer"), ""); put(b, at[m.id], d.tone + (S.before ? " before" : m.asked ? " asked" : "") + (P.tight ? " tight" : ""))
    says(b, m.role, who.length > 1 ? fit([`${d.on}, shared by ${listed(who.map(tag))}`, `${d.on}, shared by ${who.length}`, `shared by ${who.length}`], at[m.id].w - (phone ? 130 : 28)) : who.length ? d.on : fit([`${d.on}, the plan decides who leads it`, "the plan decides who leads it"], at[m.id].w - (phone ? 80 : 28)), d.what + (d.big && !d.done && !S.before ? ` ${d.big}` : ""), P.tall ? d.more : "", m.instructions || "", who.length ? `${d.on}, ${who.length > 1 ? "shared by" : "led by"} the ${listed(who.map(called))}` : undefined); return d }
  if (top) drawLead(top)
  boxes.forEach((b, i) => {
    const id = cols[i], a = A(id), mine = team.filter(m => P.follow[m.id] === id), two = !phone && mine.length > 1 && Math.abs(auto[mine[0].id].y - auto[mine[1].id].y) < 1
    lines.push(["rect", { x: +b.x.toFixed(1), y: +b.y.toFixed(1), width: +b.w.toFixed(1), height: b.h, rx: 14, class: "group" + (grip?.on && grip.to === id ? " target" : "") }])
    if (id !== top) drawLead(id)
    // From whoever leads them to each orchestrator, or from what makes them equals.
    const chat = top ? id !== top && together(top, id) : talks().some(k => k.members.includes(id) && k.members.filter(isLead).length > 1), T = top && at[seat(top)], free = id === top || still(seat(id)), calm = free && (!T || still(seat(top)))
    ranks.push([chat, phone ? calm ? bent([[18, T ? T.y + T.h : P.bus + 14], [18, half(a)], [a.x, half(a)]]) : between(T || { x: 10, y: P.bus - 12, w: 60, h: 30 }, a)
      : calm ? bent([...T ? [[mid(T), T.y + T.h], [mid(T), P.bus]] : [[W / 2, P.bus]], [mid(a), P.bus], [mid(a), a.y]]) : between(T || { x: W / 2 - 60, y: P.bus - 12, w: 120, h: 24 }, a)])
    // From an orchestrator to its own agents: along the side, or down the middle if there are two rows of them.
    const ties = [], tie = (m, d) => { if (m.asked) return lines.push(["path", { class: "tie asked " + agentDoes(m).tone, d }]); const back = returned(m), chat = ledBy(m).some(i => together(i, m.id)); if (back || chat) lines.push(["path", { class: "tie " + (back ? "back" : "chat"), d }]); else ties.push(d) }
    for (const m of mine) { drawAgent(m); const r = at[m.id], x = two ? mid(a) : a.x + (phone ? 7 : 9), left = two && mid(r) < x, over_ = m.asked && Math.max(...mine.filter(o => !o.asked && home(o.id) && half(at[o.id]) < half(r)).map(o => half(at[o.id]))); tie(m, home(m.id) ? bent([[x, over_ > 0 ? over_ : a.y + a.h], [x, half(r)], [left ? r.x + r.w : r.x, half(r)]]) : between(a, r)) }
    P.lanes[i].forEach((m, j) => { drawAgent(m); const n = A(cols[i + 1]), r = at[m.id], x = mid(r), calm = still(m.id) && [id, cols[i + 1]].every(k => k === top || still(seat(k)))
      if (!calm) { tie(m, between(a, r)); tie(m, between(n, r)) } else if (phone) tie(m, `M${r.x + 24} ${b.y + b.h}V${r.y}M${r.x + 24} ${r.y + r.h}V${boxes[i + 1].y}`)
      else tie(m, j ? `M${x.toFixed(1)} ${r.y - 8}V${r.y}` : bent([[a.x + a.w, half(a)], [x, half(a)], [x, r.y]]) + bent([[n.x, half(n)], [x, half(n)], [x, r.y]])) })
    if (ties.length) lines.push(["path", { class: "tie", d: ties.join("") }])
  })
  for (const chat of [false, true]) { const d = ranks.filter(r => !!r[0] === chat).map(r => r[1]).join(""); if (d) lines.push(["path", { class: "rank" + (chat ? " chat" : !top && S.head !== "none" ? " open" : ""), d }]) }
  // Shared by orchestrators who aren't next to each other, or by more than two: from below their boxes.
  P.foot.forEach((m, j) => { drawAgent(m); const r = at[m.id], fy = Math.max(...P.boxes.map(b => b.y + b.h)) + 12 + j % 3 * 5
    for (const id of phone ? [] : ledBy(m)) { const b = boxes[cols.indexOf(id)], calm = still(m.id) && (id === top || still(seat(id))); lines.push(["path", { class: "tie", d: calm ? bent([[mid(b), b.y + b.h], [mid(b), fy], [mid(r), fy], [mid(r), r.y]]) : between(b, r) }]) } })
  P.loose.forEach(drawAgent)
  // Orchestrators who also talk to each other directly, although one leads them all.
  for (const [p, q] of top && !phone ? S.lines || [] : []) { let [i, j] = [cols.indexOf(p), cols.indexOf(q)].sort((a, b) => a - b); if (i < 0 || p === top || q === top) continue
    const a = A(cols[i]), b = A(cols[j]), calm = [i, j].every(k => still(seat(cols[k]))), y = boxes[i].y - 8; lines.push(["path", { class: "direct" + (together(p, q) ? " chat" : ""), d: !calm ? between(a, b) : j === i + 1 ? `M${(a.x + a.w).toFixed(1)} ${a.y + 16}H${b.x.toFixed(1)}` : bent([[a.x + a.w - 26, a.y], [a.x + a.w - 26, y], [b.x + 26, y], [b.x + 26, b.y]]) }]) }
  for (const a of P.adds) { const r = by_(a, shift(a.id)), b = player("+" + a.id, "add", el("span", "name")); b.className = "player plate add"; b.style.cssText = `left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px`; set(b.firstChild, "+ Add an agent"); b.title = `The ${called(a.id)} leads it. The plan adds more if they're needed`; ids.push("+" + a.id) }
  // Whoever is talking without a line of their own already gets one.
  for (const k of talks()) { const who = k.members.map(i => at[isLead(i) ? seat(i) : i] && [i, at[isLead(i) ? seat(i) : i]]).filter(Boolean).sort((a, b) => a[1].x - b[1].x || a[1].y - b[1].y)
    who.slice(1).forEach(([j, b], n) => { const [i, a] = who[n]; if (isLead(i) && isLead(j) || P.follow[i] === j || P.follow[j] === i) return; links.push(["path", { d: between(a, b) }]) }) }
  strokes($("wires"), W, h, lines); strokes($("links"), W, h, links)
  ranked(P, W, auto.own)
  $("how").hidden = !how; if (how) { $("how").style.top = Math.max(...boxes.map(b => b.y + b.h), ...Object.values(at).map(r => r.y + r.h)) + 16 + "px"; set($("how"), team.length ? "Click anyone to change them. Drag an agent into another box to change who leads it." : "Say what to build, and the first orchestrator picks the agents. You can also add some yourself.") }
  const own = [top && seat(top), ...cols.flatMap((id, i) => [id !== top && seat(id), ...team.filter(m => P.follow[m.id] === id).map(m => m.id), P.adds.some(a => a.id === id) && "+" + id, ...P.lanes[i].map(m => m.id)]), ...P.foot.map(m => m.id), ...P.loose.map(m => m.id)].filter(Boolean)
  only_(own); shown = { rects: Object.fromEntries(Object.entries(at).filter(([id]) => id !== "own")), boxes: [...boxes, ...top && !P.follow.own ? [{ id: top, ...at[seat(top)] }] : []], follow: P.follow }
}
/** Without a lead orchestrator the picture says how they decide, and lets you choose one. */
function ranked(P, W, own) {
  const box = $("rank"), open_ = S.head !== "none"; box.hidden = !!P.top; $("ownhead").hidden = !own; if (own) $("ownhead").style.cssText = `left:${own.x}px;top:${own.y}px;width:${own.w}px;height:${own.h}px`
  if (P.top) return
  box.style.top = P.bus + "px"; set($("ranksays"), open_ ? "Who leads the others: the first one decides" : "Equals: they decide together"); set($("rankset"), open_ ? "Choose" : "Choose a lead"); $("rankset").hidden = !editable()
}
let newFor = ""  // whose agent the next one is going to be
function hire(id = "") { newFor = id; look = null; $("edit").dataset.for = ""; openOne("+"); $("erole").focus() }
