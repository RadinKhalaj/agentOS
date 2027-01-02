/* The product in the middle of the window. On the host's computer it's the product itself, running. Everyone else sees pictures of it, and can point at those the same way. */
const MAIN = "main", prod = { d: null, on: false, see: MAIN, size: "desk", pointing: false, asked: null, chosen: null, over: null, marks: [], path: "/", errors: [], stuck: "", n: 0, heard: false, newer: 0, url: "", sent: "", shots: {}, map: null, busy: false, wait: null, until: "", merged: 0 }
const prodView = (key = prod.see) => key === MAIN ? prod.d?.main : prod.d?.views?.[key]
const prodLive = (key = prod.see) => role === "host" && !!prodView(key)?.sha
/** The newest version there is a picture of. */
const prodShown = () => { const all = prod.d?.pictures || [], sha = prod.d?.main?.sha; return all.find(p => p.sha === sha) || all.at(-1) }
const prodTask = () => task(prod.see.replace(/^task:/, ""))
/** The earlier version that is looked at, if it is one. */
const prodWas = () => prod.see.startsWith("at:") ? (S.commits || []).find(c => c.sha === prod.see.slice(3)) : null
const prodPic = () => prod.see.startsWith("at:") ? prod.d?.pictures.find(p => p.sha === prod.see.slice(3)) : prodShown()
/** What the page adds when it asks how things are. */
const prodAsks = () => "&see=" + encodeURIComponent(!prod.on ? "" : prodAll() ? prodSet().list.filter(w => w.ready || w.grows).map(w => w.key).join() : prod.see)
const prodPins = () => S.tasks.filter(t => t.pin && !t.way)

/* ---- several next to each other: ways to do the same thing, whole versions of the product, or sketches of an idea ---- */
const ANGLES = ["Natural", "Bolder", "Simpler"], IDEAS = ["Natural", "Bold", "Simple"]
const prodOpenWays = () => { const all = S.tasks.filter(t => t.way), over = all.filter(t => t.way.picked).map(t => t.way.group); return S.ended ? [] : [...new Set(all.filter(t => !over.includes(t.way.group) && (active(t) || t.status === "pending")).map(t => t.way.group))] }
/** The set that is looked at, all of it or one of them. */
function prodSet(see = prod.see) {
  const [kind, id] = see.split(":"), t = kind === "task" ? task(id) : null, group = kind === "ways" ? id : t?.way?.group
  if (group) {
    if (!prodOpenWays().includes(group)) return null
    const all = S.tasks.filter(t => t.way?.group === group && t.status !== "cancelled"), race = !!all[0].race, out = t => ["failed", "blocked"].includes(t.status), of = all.filter(t => race || !out(t)), pin = of[0].pin
    return { key: "ways:" + group, group, kind: race ? "version" : "way", pin, about: pin?.text || "", ask: (S.asks || []).find(a => a.kind === "ways" && a.group === group), list: of.map(t => ({ key: "task:" + t.id, id: t.id, n: t.way.n, as: (race ? IDEAS : ANGLES)[t.way.n - 1], on: t.agent, ready: t.way.ready, sha: t.look?.sha, says: out(t) ? "This one didn't work out: " + t.error : capital(doing(t) || "waiting to start"), since: prodSince(t), errors: t.look?.errors || [],
      ...race && { failed: out(t), grows: !t.way.ready && !out(t), note: prodNote(t) } })) }
  }
  const s = kind === "sketch" && prodSketches().find(s => s.id === id.split("/")[0]); if (!s) return null
  return { key: "sketch:" + s.id, kind: "sketch", about: s.text, sketch: s, list: s.items.map(i => ({ ...i, key: `sketch:${s.id}/${i.n}`, on: i.agent, ready: !!i.sha, note: i.sha && i.says, says: i.state === "failed" ? "This one didn't work out: " + i.error : i.doing || "Thinking about it", failed: i.state === "failed", busy: i.state === "busy", since: i.t })) }
}
/** When they began, even if the user has said something in between that they had to hear. */
const prodSince = t => { const all = t.spans || []; let i = all.length - 1; while (i > 0 && all[i].start - all[i - 1].end < 5) i--; return all[i]?.start }
/** So many of them. */
const prodCount = (n, of, what = "") => (n < of ? `${n} of ${of}` : of === 1 ? "The one" : of === 2 ? "Both" : `All ${of}`) + what
/** About a version: what its builder says about it, or what they are doing right now. */
const prodNote = t => t.way.ready ? line(t.note.replace(/^[\W_]*(setup|start|check)[\W_]*:.*$/gim, "").trim(), 240) : line(events.findLast(e => e.task === t.id && by(e) === t.owner)?.text || "", 90)
const prodSketches = () => prod.d?.sketches || []
const prodAll = () => !!prod.d && !!S && prodSet()?.key === prod.see
const prodOne = () => prodSet()?.list.find(w => w.key === prod.see)
/** Who may choose: the same people who may say that a plan is good, or whoever may say what to build. */
const prodMay = of => live && connected && (of.kind !== "sketch" ? may("approve") && !S.ended : may("chat") && (!S.ended || !!lobby))
/** What there is to see of it: a version can be watched while it grows, on the computer it runs on. */
const prodOpens = w => !!w.ready || !!w.grows && prodLive(w.key)

/** All of them, small and running. On a click one fills the whole room, where it can be used. */
function prodMany(of) {
  const box = $("prodmany"), phone = prod.size === "phone", old = Object.fromEntries([...box.children].map(c => [c.dataset.key, c])), can = prodMay(of), Kind = capital(of.kind)
  const cards = of.list.map(w => {
    const c = old[w.key] || el("article", "option", el("button", "preview", el("div", "pane"), el("div", "cover", el("div", "spin"), el("span"), el("i"))), el("div", "foot", el("b"), el("span"), el("button", "btn go")), el("p"))
    const [shot, foot, about] = c.children, [pane, wait] = shot.children, [spin, says, since] = wait.children, [n, by_, take] = foot.children, v = prodView(w.key), busy = !w.failed && (!w.ready || w.busy), again = w.failed && of.kind === "sketch"
    c.dataset.key = w.key; shot.disabled = !prodOpens(w); shot.onclick = () => { prodSee(w.key); prodDraw() }; shot.ariaLabel = `Look at ${of.kind} ${w.n}`
    if (prodLive(w.key) && !w.failed) prodPeek(pane, v, prodWhere(w.key), `${Kind} ${w.n}`)
    else if (w.ready && w.sha && role !== "host" && pane.dataset.for !== w.sha + prod.size) { pane.dataset.for = w.sha + prod.size; pane.replaceChildren(prodShot(w.sha, prod.size, `${Kind} ${w.n}`)) }
    const time = busy && w.since ? span(clock() - w.since) : "", none = role === "host" ? v?.state === "none" ? "Nothing in it opens in a browser" : v?.state === "broken" && "It doesn't start" : !w.sha && "There is no picture of it"
    wait.hidden = (w.grows || w.ready && !busy) && !!pane.firstChild; spin.hidden = !!w.failed || !busy && !!none; set(says, busy || w.failed ? w.says : none || "Starting it"); set(since, time)
    set(n, String(w.n)); set(by_, [w.as, w.on && `by ${w.on}`].filter(Boolean).join(", ")); about.className = w.grows ? "does" : ""; set(about, w.grows ? [wait.hidden && `${w.says}, ${time}`, w.note].filter(Boolean).join(": ") : w.note || "")
    prodTakes(take, of, w); if (again) set(take, "Try again"); take.hidden = !can || (of.kind === "version" ? !!w.failed : !w.failed && busy); if (again) take.onclick = () => prodDraws({ op: "again", id: of.sketch.id, n: w.n })
    return c
  })
  if (can && of.list.every(w => w.failed || w.ready && !w.busy) && (of.kind === "sketch" || of.ask)) cards.push(old.more?.dataset.of === of.key ? old.more : prodOthers())
  if (cards.length !== box.children.length || cards.some((c, i) => c !== box.children[i])) box.replaceChildren(...cards)
  box.dataset.size = prod.size; box.dataset.for = of.list.length + can; box.dataset.row = of.kind === "version" ? of.list.length : 0
}
/** Its page, small. A newer one loads behind the one that is there, so nothing flashes. */
function prodPeek(pane, v, path, title) {
  const at = v.url + "#" + v.n, last = pane.querySelector("iframe:last-child"); if (last?.dataset.for === at) return
  const f = el("iframe"); f.tabIndex = -1; f.inert = true; f.title = title; f.dataset.for = at; f.setAttribute("sandbox", $("prodframe").getAttribute("sandbox"))
  if (!last) pane.replaceChildren(f); else { f.classList.add("next"); pane.append(f) }
  f.addEventListener("load", () => setTimeout(() => { if (f.isConnected) { f.classList.remove("next"); while (pane.firstChild !== f) pane.firstChild.remove() } }, 300), { once: true }); prodLoad(f, v.url + path)
}
/** The button for the one you want. A version that isn't finished can be taken too, and then the others stop. So that asks once more. */
function prodTakes(b, of, w) {
  const early_ = !!w.grows, sure = b.dataset.sure === w.key && early_; set(b, of.kind === "sketch" ? "Build this one" : sure ? "Take it unfinished?" : "Take this one"); b.classList.toggle("go", !early_ || sure)
  b.onclick = () => { if (!early_ || sure) return prodTake(of, w, [b]); b.dataset.sure = w.key; prodDraw(); setTimeout(() => { delete b.dataset.sure; prodDraw() }, 5000) }
}
/** The last card: none of them is right yet. */
function prodOthers() {
  const { kind, list } = prodSet(), sketch = kind === "sketch", new_ = kind === "version", text = el("textarea"), go = el("button", "btn", sketch ? "Sketch 3 more" : new_ ? `Build ${list.length} new ones` : "Put them aside"), form = el("form", "option others", el("b", "", sketch ? "Not there yet?" : "None of these?"), text, go)
  form.dataset.key = "more"; form.dataset.of = prodSet().key; text.rows = 3; text.maxLength = 4000; text.ariaLabel = text.placeholder = new_ ? "What should the new ones be like?" : sketch ? "What should the next ones be like? (optional)" : "What would you like instead? (optional)"; text.required = new_
  text.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit() } }
  form.onsubmit = async e => { e.preventDefault(); const of = prodSet(), says = text.value.trim(); if (!of) return; go.disabled = true
    const ok = sketch ? await prodDraws({ op: "more", id: of.sketch.id, text: says, many: 3 }) : await post("answer", JSON.stringify({ id: of.ask?.id, group: of.group, ok: false, text: says })); go.disabled = false; if (ok) { text.value = ""; if (new_) prod.wait = of.group; else if (!sketch) { prodSee(MAIN); prodDraw() } } }
  return form
}
/** As large as they get with all of them in sight. If they'd be too small for that, one scrolls. */
function prodGrid() {
  const box = $("prodmany"), phone = prod.size === "phone", [w, h] = phone ? [390, 844] : [1280, 800], n = Math.max(box.children.length, parseInt(box.dataset.for) || 1), W = box.clientWidth - 40, H = box.clientHeight - 40, least = Math.min(W, phone ? 190 : 320)
  let wide = 0, cols = 1
  for (let c = 1; c <= n; c++) { const rows = Math.ceil(n / c), fits = Math.min((W - 20 * (c - 1)) / c, ((H - 22 * (rows - 1)) / rows - 98) * w / h); if (fits > wide) { wide = fits; cols = c } }
  const row = parseInt(box.dataset.row) || 0, each = (W - 20 * (row - 1)) / row  // versions are next to each other, if that's wide enough for them
  if (row && each >= Math.min(least, 250)) { cols = row; wide = Math.max(Math.min(least, each), Math.min(each, (H - 98) * w / h)) }
  else if (wide < least) { cols = Math.max(1, Math.floor((W + 20) / (least + 20))); wide = (W - 20 * (cols - 1)) / cols }
  wide = Math.floor(Math.min(wide, w)); box.style.gridTemplateColumns = `repeat(${cols}, ${wide}px)`; box.style.setProperty("--k", wide / w)
}

/** That's the one: it goes on from there. */
async function prodTake(s, w, buttons) {
  for (const b of buttons) b.disabled = true
  const ok = s.kind !== "sketch" ? await post("answer", JSON.stringify({ id: s.ask?.id, group: s.group, ok: true, pick: w.id })) : await prodDraws({ op: "take", id: s.sketch.id, n: w.n })
  for (const b of buttons) b.disabled = false
  if (ok) { s.kind === "version" && role === "host" ? prodFollow(w.key) : prodSee(MAIN); prodDraw() }
}
/** Stay with what is made there until it's in the product. */
function prodFollow(key) { if (prod.see !== key) prodSee(key); prod.until = key; prod.merged = 0 }
/** It's merged, but the product isn't up with it yet. Until then there is no need to look at a spinner. */
const prodSoonIn = t => { const at = sha => (S.commits || []).findIndex(c => c.sha === sha), m = prod.d.main; prod.merged ||= Date.now(); return at(m?.sha) < at(t.sha) && Date.now() - prod.merged < (["ask", "broken"].includes(m?.state) ? 4000 : 180000) }
/** Ask for something about sketches. */
async function prodDraws(d) { try { prod.d.sketches = await api("/api/sketch", d); prodDraw(); return true } catch (e) { tell(capital(e.message)); return false } }

/** Several models each make one of this, and you see them appear. */
async function prodSketch(text, files = []) {
  prod.d.sketches = await api("/api/sketch", { op: "new", text, files, many: 3 }); prodGo("sketch:" + prod.d.sketches[0].id)
}

/* ---- a race: several models each build the whole first version, and the team goes on from the one you take ---- */
let entry = null  // what the dialog is about: how many, on which models, and which sketch they start from
const raceMay = () => !!lobby?.race?.on.length && may("approve")
function raceOpen(sketch) { entry = { many: Math.min(3, lobby.race.many), on: lobby.race.on.slice(0, 3), sketch }; raceDraw(); $("racing").showModal() }
function raceDraw() {
  const n = entry.many, where_ = role === "host" ? "this computer" : `${host}'s computer`, next = lobby.built ? "next" : "first"
  set($("racehead"), `Race for the ${next} version`)
  $("racemany").replaceChildren(el("legend", "", "How many build it"), ...[1, 2, 3].map(i => { const r = el("input"); r.type = "radio"; r.name = "racemany"; r.value = i; r.checked = n === i; r.onchange = () => { entry.many = i; raceDraw(); $("racemany").querySelector(`[value="${i}"]`).focus() }; return el("label", "", r, el("span", "", i)) }))
  set($("racesays"), n > 1 ? `Each of them builds the whole ${next} version, ${entry.sketch ? "from the sketch and " : ""}in a way of its own. You watch them grow side by side, and take the one you like whenever you like. The team goes on from it, and brings over what the others did better.` : `It builds the whole ${next} version in one go, ${entry.sketch ? "from the sketch and " : ""}without waiting for a plan. You watch it grow, and the team goes on from it.`)
  $("raceon").replaceChildren(...entry.on.slice(0, n).map((on, i) => { const s = el("select"); s.replaceChildren(...Object.keys(lobby.models).map(m => new Option(label(m), m))); s.value = on; s.onchange = () => entry.on[i] = s.value; return el("label", "", el("span", "", n > 1 ? IDEAS[i] : "Runs on"), s) }))
  set($("racenote"), (n > 1 ? `Until you take one, this uses about ${n === 2 ? "twice" : "three times"} as much of your plans as one builder. ` : "") + `What they build runs on ${where_} while you watch.`)
}
/** Off they go: with what is written there, or from the sketch. */
async function raceStart(text, files = []) {
  const { many, on, sketch } = entry, race = { many, on: on.slice(0, many).filter(Boolean) }; prod.wait = ""
  try { if (sketch) prod.d.sketches = await api("/api/sketch", { op: "take", ...sketch, race }); else await api("/api/race", { text: JSON.stringify({ text, ...race }), files }) } catch (e) { prod.wait = null; throw e }
}
/** The newest whole version that is being built, as long as none is taken. */
const raceNow = s => s.ended ? null : s.tasks.findLast(t => t.race && !t.way?.picked && (active(t) || t.status === "pending"))
/** It was started from here, or was on already when this window was opened. So it's what comes into view as soon as it's there. */
function raceOn() {
  const t = prod.wait != null && !lobby && raceNow(S); if (!t || t.way && t.way.group === prod.wait) return
  prod.wait = null; if (t.way) prodGo("ways:" + t.way.group); else if (role === "host") { prodFollow("task:" + t.id); prodGo(prod.see) }
}

/** The tasks worth showing one by one. Several ways to do the same thing are one until one of them is picked, and the others aren't anything afterwards. */
const inLine = () => S.tasks.filter(t => { if (!t.way || t.way.picked) return true; const of = S.tasks.filter(x => x.way?.group === t.way.group), off = x => ["cancelled", "failed", "blocked"].includes(x.status); return !of.some(x => x.way.picked) && t === (of.find(x => !off(x)) || (of.every(x => x.status === "cancelled") ? null : of[0])) })
function prodStop(t) {
  const of = S.tasks.filter(x => x.way?.group === t.way.group && active(x)), ready = of.filter(x => x.way.ready).length, b = el("button", "stop " + (of.length ? "work" : shade(t)), el("b", "", t.race ? "The whole product" : t.title.replace(/, way \d+$/, "")), el("i", "", of.length ? ready === of.length ? "pick one" : `${of.length} ${t.race ? "versions" : "ways"}, ${ready} ready` : t.status !== "pending" ? t.status : S.ended ? "stopped" : "waiting"))
  b.onclick = () => of.length ? prodGo("ways:" + t.way.group) : openOne(t.owner, t.id); return b
}
/** Show this in the middle of the window. */
const prodGo = see => { prodSee(see); prod.on ? prodDraw() : prodOpen(true) }
/** Somebody has to say yes to this. They should see what it is like now, and what it was like. */
function prodBefore(box, a, t) {
  const pics = [["before", a.look?.before], ["after", a.look?.sha]].filter(([, sha]) => sha).map(([says, sha]) => el("figure", "", prodShot(sha, "small", `The product ${says}`), el("figcaption", "", says)))
  const go = el("button", "btn", "Try it out"); go.onclick = () => prodGo("task:" + t.id)
  const row = el("div", "looks", ...pics); if (pics.length) box.querySelector("p").after(row); if (role === "host" && a.look) box.querySelector(".acts").append(go)
}

/** The question in the conversation: which of them it's going to be. */
function prodQuestion(a) {
  const s = prodSet("ways:" + a.group), go = el("button", "btn go", "Look at them"), ready = s?.list.filter(w => w.ready) || [], all = s?.list.filter(w => !w.failed).length || 0, race = s?.kind === "version", left = el("div", "left", el("b"), el("span"), el("i"))
  go.onclick = () => prodGo("ways:" + a.group); left.role = "timer"; left.hidden = !a.until
  return el("div", "pickone", left, el("b", "", "Pick the one you like"), el("p", "", `${s?.about ? `“${line(s.about, 90)}”: ` : ""}${prodCount(ready.length, all, race ? " versions" : " ways to do it")} ${ready.length === 1 ? "is" : "are"} ready to be tried out.${race ? " The team goes on from the one you take." : ""}`),
    ready.some(w => w.sha) && el("div", "looks", ...ready.filter(w => w.sha).map(w => { const b = el("button", "", prodShot(w.sha, "small", `${capital(s.kind)} ${w.n}`)); b.title = `Look at ${s.kind} ${w.n}`; b.onclick = () => prodGo(w.key); return b })), el("div", "acts", go, a.until && !a.turn && prodLonger(a)))
}
/** Somebody is still trying them out, so nobody else picks one. */
function prodLonger(a) { const b = el("button", "btn", "I need longer"); b.onclick = () => once([b], "answer", JSON.stringify({ id: a.id, longer: true })); return b }

/** A picture of a version, once it has come. `lost`: it got lost on the way, more than once. */
function prodPicture(sha, size, img, lost) {
  const key = sha + size, all = prod.shots
  all[key] ||= bring(`/api/picture?sha=${sha}&size=${size}`).catch(e => { delete all[key]; return e.status ? "" : null })
  all[key].then(url => { if (url && img.src !== url) img.src = url; if (url === null) lost?.() }); return img
}
const prodShot = (sha, size = "small", alt = "") => { const i = el("img"); i.alt = alt; return prodPicture(sha, size, i) }

/** Small, at the end of the line of tasks: what they all lead to. */
function prodMini() {
  const p = prodShown(); if (!p || !prod.d?.on) return null
  const b = el("button", "tiny", prodShot(p.sha, "small", "The product as it is now")); b.title = "Look at the product"; b.onclick = () => prodOpen(true); return b
}

function prodOpen(on) {
  if (prod.on === on) return
  prod.on = on; kept("local", "agentos-view:" + repo, `${on ? "product" : "team"} ${S.id}`); if (!on) prodPoint(false); if (on && look) shut()
  prodDraw(); if (!on) stage()
}

function prodDraw() {
  const can = !!prod.d && role !== "watch", v = prodView()
  for (const e of document.querySelectorAll(".views")) { e.hidden = !can; for (const b of e.children) b.setAttribute("aria-pressed", (b.dataset.v === "product") === prod.on) }
  $("product").hidden = !can || !prod.on; document.body.classList.toggle("producing", can && prod.on); if (!can) return
  raceOn(); prodFirst(); const first = $("feed").querySelector(".news img"), newest = first && prodShown(); if (newest) prodPicture(newest.sha, "small", first)  // it grows there too
  if (!prod.on) return
  const own = prodTask(), stays = prod.until === prod.see && own && !S.ended && (isIn(own) ? prodSoonIn(own) : active(own) || own.status === "pending"); if (prod.until && !stays) { if (prod.until === prod.see) prodSee(MAIN); prod.until = "" }
  if (!prodSet() && (/^(ways|sketch):/.test(prod.see) || own?.way && !stays)) prodSee(MAIN)  // it was decided, or is gone
  prodChoice()
  const many = prodAll(), one = prodOne(), live_ = !many && prodLive(), p = one ? one.sha && { ...one, says: "" } : prodPic(), shows = !many && (live_ || role !== "host" && p && (prod.d.on || !!one)), room = $("prodroom"), of = prodSet()
  $("prodmany").hidden = !many; $("prodscreen").hidden = !shows; $("prodempty").hidden = shows || many; $("prodphone").hidden = false
  for (const id of ["prodagain", "prodpath", "prodtab"]) $(id).hidden = !live_ || id === "prodpath" && !!one
  $("prodpoint").hidden = !shows || !may("chat") || prod.see !== MAIN && !one?.key.startsWith("sketch:"); $("prodpoint").disabled = !(live && connected && (!S.ended || !!lobby)) || !shows || !!one?.busy
  if (prod.pointing && ($("prodpoint").hidden || $("prodpoint").disabled)) prodPoint(false)
  $("prodways").hidden = !!one; $("prodpoint").classList.toggle("go", !one); const take = $("prodtake"); take.hidden = !one || !prodOpens(one) || one.busy || !prodMay(of); if (one) prodTakes(take, of, one)
  room.dataset.size = prod.size
  if (many) prodMany(of); else if (live_) prodFrame(v); else if (shows) prodStill(p); else prodEmpty(v)
  prodFit(); if (of) prodSetSays(of, one, live_); else prodSays(v, p, live_); prodMarks()
}

/** Which version: what is merged, or what someone is in the middle of. */
function prodChoice() {
  const open_ = role === "host" ? S.tasks.filter(t => aside(t) && (!t.way || t.way.picked)) : [], list = [[MAIN, "What is merged"], ...prodOpenWays().map(g => { const s = prodSet("ways:" + g); return [s.key, s.kind === "version" ? `${s.list.length} versions, side by side` : `${s.list.length} ways: ${line(s.about || "something better", 40)}`] }), ...open_.map(t => ["task:" + t.id, `${name(t.owner)}: ${t.title}`]), ...prodSketches().map(s => ["sketch:" + s.id, `Sketches: ${line(s.text, 40)}`])], box = $("prodsee"), of = prodSet(), each = $("prodeach")
  const was = prodWas(); if (prod.see.startsWith("at:")) was ? list.push([prod.see, `Earlier: ${line(was.title, 40)}`]) : prodSee(MAIN)
  if (editions().length > 1) list.push(["versions", "Earlier versions…"])
  if (!of && prod.see !== MAIN && !list.some(([k]) => k === prod.see)) { const t = prodTask(); if (!t || prod.until !== prod.see && (!prodView()?.sha || isIn(t))) prodSee(MAIN); else list.push([prod.see, `${name(t.owner)}: ${t.title}`]) }
  const key = JSON.stringify(list); if (box.dataset.for !== key) { box.dataset.for = key; box.replaceChildren(...list.map(([k, says]) => new Option(says, k))) }
  box.hidden = list.length < 2; if (document.activeElement !== box) box.value = of?.key || prod.see
  each.hidden = !of || prodAll(); if (each.hidden) return
  const which = JSON.stringify(of.list.map(w => [w.key, prodOpens(w)])); if (each.dataset.for !== which) { each.dataset.for = which; each.replaceChildren(...[["All", of.key, true, `All ${of.kind}s`], ...of.list.map(w => [String(w.n), w.key, prodOpens(w), `${capital(of.kind)} ${w.n}`])].map(([says, k, on, title]) => { const b = el("button", "", says); b.dataset.key = k; b.disabled = !on; b.title = title; b.ariaLabel = title; b.onclick = () => { prodSee(k); prodDraw() }; return b })) }
  for (const b of each.children) b.setAttribute("aria-pressed", b.dataset.key === prod.see)
}
/** Where somebody gets to see it first: what they pointed at may be on another page. */
const prodWhere = key => { const page = prodSet(key)?.pin?.page; return page?.startsWith("/") ? page : "/" }
function prodSee(key) { prod.see = key; prod.url = ""; prod.path = prodWhere(key); prod.errors = []; prod.stuck = ""; prod.newer = 0; $("prodstill").dataset.for = ""; prodPoint(false) }

/* ---- the product itself ---- */
const prodTell = (kind, more) => { const f = $("prodframe"); if (prod.url && f.contentWindow) f.contentWindow.postMessage({ agentos: kind, ...more }, prod.url) }
/** Into this frame with it. If it gets lost on the way, the browser shows a page of its own there, which says nothing to us. Then it's tried again. */
function prodLoad(f, url, tries = 2) {
  f.quiet = true; f.tries = tries; f.src = url
  f.look = ms => { clearTimeout(f.late); f.late = setTimeout(() => {
    if (!f.quiet || !f.tries || !f.isConnected || [prod.d?.main, ...Object.values(prod.d?.views || {})].some(v => v?.plain && f.src.startsWith(v.url))) return
    prodLoad(f, f.id === "prodframe" ? prod.url + prod.path : url, f.tries - 1) }, ms) }
  f.onload = () => { f.loads = (f.loads || 0) + 1; f.look(1500) }; f.look(20000)  // not every browser says so when nothing has come
}
function prodFrame(v) {
  const f = $("prodframe"); $("prodstill").hidden = true; f.hidden = false
  if (prod.url !== v.url) { prod.url = v.url; prod.heard = false; prod.n = v.n; prod.errors = []; return prodLoad(f, v.url + prod.path) }
  if (v.state !== "on" || v.n === prod.n) return
  if (prod.heard) prodTell("version", { n: v.n, style: v.style, hot: v.hot }); else { prod.n = v.n; prodLoad(f, v.url + prod.path) }  // a page that isn't ours to talk to, such as plain text
}
/** Load it again, or another page of it. If nobody in there listens, that's done from here. */
function prodMove(path) {
  prodDrop(); const load = () => prodLoad($("prodframe"), prod.url + (path || prod.path)); clearTimeout(prod.moving); if (!prod.heard) return load()
  prod.moving = setTimeout(load, 700); prodTell("go", path ? { path } : {})
}
addEventListener("message", e => {
  const d = e.data, f = typeof d?.agentos === "string" && [...document.querySelectorAll("#product iframe")].find(f => f.contentWindow === e.source); if (!f) return
  if (d.agentos === "here" || d.agentos === "at") { f.quiet = false; f.tries = 2 } else if (d.agentos === "going") { f.quiet = true; f.look(20000) }
  if (f.id !== "prodframe" || !prod.url || e.origin !== prod.url) return
  if (d.agentos === "here" || d.agentos === "going") clearTimeout(prod.moving)
  prod.heard = true; prod.n = +d.n || 0
  if (d.agentos === "here") { prod.newer = 0; prod.sent = prod.stuck = ""; prod.errors = []; prodTell("hello"); prodMarks(); if (prod.asked) prodTell("choose", prod.asked); else if (prod.chosen) prodTell("choose", { selector: prod.chosen.selector }) }  // a click while it was loading got no answer
  else if (d.agentos === "at") { prod.path = String(d.path || "/").slice(0, 2000); prod.errors = prodLines(d.errors); prod.stuck = prodLines([d.stuck || ""])[0]; if (document.activeElement !== $("prodpath")) $("prodpath").value = prod.path; prodAfter() }
  else if (d.agentos === "wrong") { prod.errors = prodLines(d.errors); prod.stuck = prodLines([d.stuck || ""])[0]; prodAfter() }
  else if (d.agentos === "newer") { prod.newer = +d.to || 0; prodAfter() }
  else if (d.agentos === "fresh") { prod.newer = 0; prodAfter() }
  else if (d.agentos === "over") { prod.over = prodWhat(d.what); prodLight() }
  else if (d.agentos === "held" && prod.chosen) { prod.chosen.box = prodBox(d.box); prodLight() }
  else if (d.agentos === "chosen") { prod.asked = null; prodCard(prodWhat(d.what)) }
  else if (d.agentos === "marks") { prod.marks = (Array.isArray(d.marks) ? d.marks : []).filter(m => Array.isArray(m) && m.every(Number.isFinite)).slice(0, 60); prodNumbers() }
})
// What comes from the page is its own business, so it's only ever taken for text and numbers.
const prodLines = list => (Array.isArray(list) ? list : []).slice(0, 30).map(x => String(x).slice(0, 300))
const prodBox = b => Array.isArray(b) && b.length === 4 && b.every(Number.isFinite) ? b : [0, 0, 0, 0]
const prodWhat = w => w && typeof w === "object" ? { ...Object.fromEntries(Object.entries(w).filter(([, x]) => ["string", "boolean"].includes(typeof x)).map(([k, x]) => [k, typeof x === "string" ? x.slice(0, 2000) : x])), box: prodBox(w.box), view: Array.isArray(w.view) ? w.view.slice(0, 2).map(Number) : [] } : null
const prodAfter = () => { if (!S || !prod.on) return; const of = prodSet(); of ? prodSetSays(of, prodOne(), !prodAll() && prodLive()) : prodSays(prodView(), prodPic(), prodLive()) }

/* ---- a picture of it, for whoever can't open it ---- */
function prodStill(p) {
  const i = $("prodstill"); $("prodframe").hidden = true; i.hidden = false; prod.path = "/"; if (prod.chosen && i.dataset.for) return  // not while somebody says what should change in it
  prod.pic = p.sha
  const which = p.sha + prod.size, lost = () => { if (i.dataset.for === which) i.dataset.for = "" }; if (i.dataset.for === which) return
  i.dataset.for = which; prodPicture(p.sha, prod.size, i, lost); prod.map = null; api(`/api/picture?sha=${p.sha}&map=${prod.size}`).then(m => { prod.map = m; prodMarks() }, e => { prod.map = []; if (!e.status) lost() })
}
/** What is at this place on the picture: the smallest thing there. */
const prodUnder = (x, y) => (prod.map || []).filter(w => x >= w.box[0] && y >= w.box[1] && x <= w.box[0] + w.box[2] && y <= w.box[1] + w.box[3]).sort((a, b) => a.box[2] * a.box[3] - b.box[2] * b.box[3])

/* ---- when there is nothing to see ---- */
function prodEmpty(v) {
  const box = $("prodempty"), key = JSON.stringify([prod.see, prodTask()?.status, v?.key, v?.state, v?.says, v?.log, v?.how, S.status, prod.d.on, role, S.id, prodSketches()[0]?.id, prodSketches()[0]?.taken]); if (box.dataset.for === key) return
  box.dataset.for = key
  const acts = (...b) => el("div", "acts", ...b), btn = (says, go, op) => { const b = el("button", go ? "btn go" : "btn", says); b.onclick = op; return b }, p = t => el("p", "", t)
  const change = () => { box.dataset.for = ""; box.replaceChildren(...prodHow(v?.how, true)) }
  if (!prod.d.on) return box.replaceChildren(el("h2", "", "The live product is switched off"), p("When it's on, the newest version always runs here while the team works on it."), ...role === "host" ? [acts(btn("Switch it on", true, () => prodDo({ op: "on" })))] : [])
  if (role !== "host") return box.replaceChildren(el("h2", "", "Nothing to see yet"), p(prod.d.blind ? `${host}'s computer can't take pictures of it: ${prod.d.blind}.` : "As soon as there is something that opens in a browser, you see it here."))
  const builds = prodTask(); if (builds?.race && !isIn(builds) && active(builds) && !builds.way?.ready && v?.state !== "on") return box.replaceChildren(el("h2", "", "It's being built"), p("As soon as something in it opens in a browser, you see it here, and it grows from there."), el("div", "spin"))
  if (v?.state === "ask") return box.replaceChildren(...prodHow(v.how))
  if (v?.state === "busy" || !v && prod.see !== MAIN) return box.replaceChildren(el("h2", "", "One moment"), p(capital(v?.says || "getting it ready") + "."), el("div", "spin"))
  if (v?.state === "broken") {
    const early_ = !S.ended && S.tasks.some(t => t.status !== "done")
    return box.replaceChildren(el("h2", "", early_ ? "It doesn't start yet" : "It doesn't start"), p(`${v.says}.${early_ ? " That can be because parts of it aren't there yet. It's tried again after every merge." : ""}`), v.log ? el("pre", "", v.log) : null,
      acts(live && may("chat") && (!S.ended || lobby) ? btn("Have it fixed", !early_, e => { once([e.target], "message", `The product doesn't start. ${v.says}.${v.log ? `\n\nWhat it printed:\n${v.log.slice(-1500)}` : ""}\n\nFind the cause and fix it.`) }) : null, btn("Try again", false, () => prodDo({ op: "again", see: prod.see })), btn("Start it another way", false, change)))
  }
  if (prod.see !== MAIN) return box.replaceChildren(el("h2", "", "Nothing to see here"), p("There is nothing in it that opens in a browser."), acts(btn("Back to what is merged", false, () => { prodSee(MAIN); prodDraw() })))
  box.replaceChildren(el("h2", "", S.goal || S.tasks.length ? "Nothing to see yet" : "Your product will run here"), p(S.ended || lobby && !S.goal ? "Say what you want to build. From the first piece that is merged, you see it here, live, and it grows while the team works." : "As soon as the first piece that opens in a browser is merged, it runs here, and it grows with every merge."), prodSketches().length ? acts(btn(prodSketches()[0].taken ? "Look at the sketch again" : "Look at the sketches again", false, () => { const s = prodSketches()[0]; prodSee("sketch:" + s.id + (s.taken ? "/" + s.taken : "")); prodDraw() })) : "",
    el("details", "", el("summary", "", "It's there already, or it needs a command"), ...prodHow(v?.how, true)))
}
/** How it's started. Commands run on the host's computer, so nobody else gets to see this. */
function prodHow(how = {}, own) {
  const start = el("input"), setup = el("input"), go = el("button", "btn go", "Start it"), find = el("button", "btn", "Find out"), note = el("p", "dim"), form = el("form", "how")
  start.value = how?.start || ""; setup.value = how?.setup || ""; start.placeholder = "npm run dev"; setup.placeholder = "npm install"; for (const i of [start, setup]) { i.spellcheck = false; i.autocomplete = "off" }
  const waits = !!(lobby || S.ended || S.status === "idle")
  go.type = "submit"; find.type = "button"; find.hidden = !waits; find.title = "A model reads the project and finds out"; find.onclick = async () => { find.disabled = true; if (await prodDo({ op: "find" })) set(note, "A model is reading the project. What it finds shows up here."); else find.disabled = false }
  form.append(el("label", "", "Starts it", start), el("label", "", "Before that, once", setup), el("div", "acts", go, find), note)
  form.onsubmit = e => { e.preventDefault(); prodDo({ op: "how", start: start.value, setup: setup.value }) }
  return [!own && el("h2", "", "See it run here?"), el("p", "", own ? "One command that starts all of it. It gets a port in $PORT, and further ones after that. Leave it empty if the files are all it takes." : "This is probably how the project starts. It runs on your computer, so have a look at it first."), form].filter(Boolean)
}
async function prodDo(d) { try { prod.d = await api("/api/product", { see: prod.see, ...d }); $("prodempty").dataset.for = ""; prodDraw(); return true } catch (e) { tell(capital(e.message)); return false } }

/* ---- how it's doing ---- */
function prodSays(v, p, live_) {
  const bar = $("prodsays"), mine_ = prod.see !== MAIN, same = p && p.sha === v?.sha && !mine_, errs = [...new Set([...live_ ? prod.errors : [], ...same ? p.errors : []])], busy = v?.state === "busy" && v.sha, t = prodTask(), was = prodWas()
  const can = live && connected && may("chat") && (!S.ended || !!lobby), says = [], acts = []; let tone = "good", more = errs.join("\n"), ask = ""
  if (live_ || p) {
    if (v?.behind) { tone = "bad"; says.push(`The newest version doesn't come up: ${v.behind.says}. This is the one before it.`); more = [v.behind.log, more].filter(Boolean).join("\n\n"); ask = `The newest version of the product doesn't start. ${v.behind.says}.${v.behind.log ? `\n\nWhat it printed:\n${v.behind.log.slice(-1500)}` : ""}\n\nFind the cause and fix it.` }
    else if (busy) { tone = "work"; says.push(capital(v.says || "putting the newest version in place") + ".") }
    else if (was) { const all = editions().filter(c => !c.undone), since = all.length - 1 - all.findIndex(c => c.sha === was.sha); tone = "check"; says.push(`How it was after “${line(was.title, 60)}”. ${was.undone ? "That was undone." : since ? `${since} version${since === 1 ? " has" : "s have"} been merged since.` : "That is the newest version."}`) }
    else if (mine_) { tone = "work"; says.push(t && isIn(t) ? "It's merged, and it's just being started as the product." : `As the ${name(t?.owner)} has it right now. Nobody has checked this yet.`) }
    else {
      const at_ = live_ ? prod.path.split(/[?#]/)[0] : "/", now_ = live_ && prod.stuck && `shows an error instead: ${prod.stuck}`, wrong = now_ || same && p.says; says.push(wrong ? `${now_ && at_ !== "/" ? "This page" : "The first page"} ${wrong}.` : errs.length ? `${errs.length} error${errs.length === 1 ? "" : "s"} on it.` : same ? p.wide > 2 || !p.fits ? "Opens without errors. On a phone it doesn't fit." : "Opens on computers and phones, without errors." : prod.d.blind ? "Running." : "Running. Having a look at it.")
      tone = wrong ? "bad" : errs.length || same && (p.wide > 2 || !p.fits) ? "work" : same || prod.d.blind ? "good" : ""
      if (wrong || errs.length) ask = `In the product, the page ${now_ || !wrong ? at_ : "/"} ${wrong || `shows ${errs.length === 1 ? "an error" : "errors"}`}.${errs.length ? `\n\n${errs.slice(0, 8).join("\n")}` : ""}\n\nFind the cause and fix it.`
      else if (same && (p.wide > 2 || !p.fits)) ask = `On a phone (390 pixels wide) the first page of the product ${p.fits ? `is ${p.wide} pixels wider than the screen` : "isn't made for the small screen, so everything is tiny"}. Make it fit.`
    }
  }
  const key = JSON.stringify([says, more, ask, can, was && mayUndo(was), prod.newer > (v?.n || 0) - 1 && prod.newer, role, prod.busy]); if (bar.dataset.for === key) return
  bar.dataset.for = key; const unfolded = bar.querySelector("details")?.open
  if (prod.newer && prod.newer === v?.n) { const b = el("button", "btn", "Load it"); b.onclick = () => { prod.newer = 0; prodTell("version", { n: v.n, now: true }); prodAfter() }; says.unshift("There is a newer version. "); tone = "check"; acts.push(b) }
  if (was) { const b = el("button", "btn", "Show the newest"); b.onclick = () => { prodSee(MAIN); prodDraw() }; acts.push(b); if (mayUndo(was)) acts.push(goBack(was, () => { prodSee(MAIN); prodDraw() })) }
  if (ask && can) { const b = el("button", "btn", "Have it fixed"); b.onclick = () => once([b], "message", ask); acts.push(b) }
  const d = more && el("details", "", el("summary", "", "Details"), el("pre", "", more)); if (d) d.open = !!unfolded
  bar.hidden = !says.length; bar.className = tone; bar.replaceChildren(el("span", "", says.join("")), ...acts, ...d ? [d] : [])
}
/** Below ways or sketches: what they are, and what else there is to do with them. */
function prodSetSays(s, one, live_) {
  const bar = $("prodsays"), can = prodMay(s), ready = s.list.filter(w => w.ready && !w.busy).length, busy = s.list.filter(w => !w.failed && (!w.ready || w.busy)).length, errs = one ? [...new Set([...live_ ? prod.errors : [], ...one.errors || []])] : [], sketch = s.kind === "sketch", race = s.kind === "version"
  const left = s.ask?.until ? Math.ceil(leftFor(s.ask) / 60) : 0, soon = !s.ask?.until ? "" : passed(s.ask) ? ` The ${called(passed(s.ask))} is picking one now. If you're quicker, that counts.` : ` Otherwise the ${called(chair())} takes one in ${left > 1 ? `${left} minutes` : "a minute"}.`
  const says = one ? [`${capital(s.kind)} ${one.n} of ${s.list.length}, ${one.as.toLowerCase()}, by ${one.on}.`, one.grows ? ` It's still being built: ${one.says.toLowerCase()}.` : one.busy ? ` ${capital(one.says)}.` : "", one.error && !one.busy ? ` It stayed as it was: ${one.error}.` : one.note && !one.grows ? ` ${one.note}` : "", errs.length ? ` ${errs.length} error${errs.length === 1 ? "" : "s"} on it.` : ""].join("")
    : race ? busy ? `${prodCount(busy, s.list.length)} ${busy === 1 ? "is" : "are"} still being built. Take one whenever you like it. What you write in the chat reaches all who build.` : `Open one to try it out. The team goes on from the one you take.${soon}`
    : sketch ? (busy ? `${busy} of ${s.list.length} ${busy === 1 ? "is" : "are"} being ${ready ? "worked on" : "made"}. This usually takes a few minutes.` : "Open one to click through it. You can point at anything in it to have that changed.") : busy ? `${busy} of ${s.list.length} ${busy === 1 ? "is" : "are"} still being made.` : "Open one to try it out. The one you take is tested, checked and merged, and the others are put aside."
  const key = JSON.stringify([s.key, one?.key, says, errs, can, busy > 0]); if (bar.dataset.for === key) return
  bar.dataset.for = key; const acts = [], btn = (text, op) => { const b = el("button", "btn", text); b.onclick = () => op(b); acts.push(b) }
  if (can && !one && sketch) { busy ? btn("Stop", () => prodDraws({ op: "stop", id: s.sketch.id })) : btn("Delete them", b => { if (b.dataset.sure) return prodDraws({ op: "drop", id: s.sketch.id }); b.dataset.sure = 1; set(b, "Really delete them?"); setTimeout(() => { delete b.dataset.sure; set(b, "Delete them") }, 4000) }) }
  if (can && one && !sketch && s.ask && one.ready) btn("Take it, but change something", () => prodAsk("What should still change?", "Take it", async text => { const ok = await post("answer", JSON.stringify({ id: s.ask.id, ok: true, pick: one.id, text })); if (ok) race && role === "host" ? prodFollow(one.key) : prodSee(MAIN); return ok }))
  if (can && one && sketch && !one.busy && one.ready && raceMay()) btn("Race to build it", () => raceOpen({ id: s.sketch.id, n: one.n }))
  if (can && soon && !passed(s.ask)) acts.push(prodLonger(s.ask))
  const d = errs.length ? el("details", "", el("summary", "", "Details"), el("pre", "", errs.join("\n"))) : null
  bar.hidden = false; bar.className = busy || one?.busy ? "work" : errs.length ? "work" : "good"; bar.replaceChildren(el("span", "", says), ...acts, ...d ? [d] : [])
}
/** One line of text before something is done, right there below. */
function prodAsk(says, go, make) {
  const bar = $("prodsays"), i = el("input"), form = el("form", "askline", i, el("button", "btn go", go)), no = el("button", "btn", "Cancel"); i.placeholder = i.ariaLabel = says; i.maxLength = 4000; no.type = "button"; form.append(no)
  const over = () => { bar.dataset.for = ""; prodDraw() }; no.onclick = over; form.onsubmit = async e => { e.preventDefault(); form.querySelector(".go").disabled = true; if (await make(i.value.trim())) over(); else form.querySelector(".go").disabled = false }
  bar.replaceChildren(form); i.focus()
}

/** In the conversation, once, when there is something to see for the first time. */
function prodFirst() {
  const p = prodShown(); if (!p || prod.on || !S.goal || S.ended || !S.commits?.some(c => c.sha === p.sha) || prod.told === S.id || kept("local", "agentos-seen") === S.id) return
  prod.told = S.id; kept("local", "agentos-seen", S.id)
  const go = el("button", "btn go", "Look at it"), shot = el("button", "news", prodShot(p.sha, "small", "The product as it is now")), box = $("feed"), stick = box.scrollHeight - box.scrollTop - box.clientHeight < 60
  go.onclick = shot.onclick = () => prodOpen(true); box.append(said(chair(), "There is something to see. It runs, and it's fresh after every merge. Point at anything in it to have it changed.", shot, go)); if (stick) box.scrollTop = box.scrollHeight
}

/* ---- its size ---- */
/** A phone is shown in its real size, or smaller if there isn't enough room. */
function prodFit() {
  if (!$("prodmany").hidden) return prodGrid()
  const room = $("prodroom"), s = $("prodscreen"), phone = prod.size === "phone", still = !$("prodstill").hidden, W = room.clientWidth, H = room.clientHeight
  const [w, h] = phone ? [390, 844] : still ? [1280, 800] : [W, H], k = phone || still ? Math.min(1, (W - 32) / w, (H - 24) / h) : 1
  Object.assign(s.style, { width: w + "px", height: h + "px", transform: `translate(${Math.max(0, (W - w * k) / 2)}px, ${Math.max(0, (H - h * k) / 2)}px) scale(${k})` }); s.classList.toggle("framed", phone || still); prod.scale = k
}

/* ---- pointing ---- */
function prodPoint(on) {
  if (prod.pointing === on) return
  prod.pointing = on; prod.over = null; $("prodglass").hidden = !on; set($("prodpoint"), on ? "Done" : "Point"); $("prodpoint").setAttribute("aria-pressed", on); $("prodhint").hidden = !on; prodDrop(); if (!on) prodTell("done"); prodNumbers()
}
const prodDrop = () => { const late = prod.chosen && !prodLive(); prod.chosen = prod.asked = null; $("prodcard").hidden = true; prodTell("done"); prodLight(); if (late && S) prodDraw() }
const prodAt = e => { const r = $("prodscreen").getBoundingClientRect(); return [(e.clientX - r.left) / prod.scale, (e.clientY - r.top) / prod.scale] }
/** What the cursor is on, or what was picked, gets a frame. */
function prodLight() {
  const w = prod.chosen || prod.over, h = $("prodlight"); h.hidden = !w || !prod.pointing; if (h.hidden) return
  const [x, y, W, H] = w.box; Object.assign(h.style, { left: x + "px", top: y + "px", width: W + "px", height: H + "px" }); h.classList.toggle("picked", !!prod.chosen); set(h.firstChild, prodCalled(w)); h.firstChild.classList.toggle("low", y < 26)
  if (prod.chosen) prodPlace()
}
const prodCalled = w => w.kind === "page" ? "the whole page" : w.words ? `${w.kind} “${line(w.words, 40)}”` : w.kind || "area"
/** The same in the middle of a sentence. */
const prodAbout = w => w.kind === "page" ? prodCalled(w) : "the " + prodCalled(w)
function prodCard(w) {
  if (!prod.pointing) return
  const was = prod.chosen; prod.chosen = w; if (!w) return prodDrop()
  set($("prodwhat"), capital(prodCalled(w))); $("prodwider").hidden = !w.more; $("prodcard").hidden = false; prodLight(); if (!was) $("prodtext").value = ""; $("prodtext").placeholder = S.simulated || lobby?.simulated ? "Pretend agents understand: make it green, larger, rounder, remove it, call it “Share it”" : "What should change? For example: larger, and say what it does"; $("prodtext").focus({ preventScroll: true })
}
/** Next to what was picked, and always in view. */
function prodPlace() {
  const c = $("prodcard"), room = $("prodroom"), R = room.getBoundingClientRect(), s = $("prodscreen").getBoundingClientRect(), k = prod.scale, [x, y, w, h] = prod.chosen.box, left = s.left - R.left + x * k, top = s.top - R.top + y * k, W = c.offsetWidth, H = c.offsetHeight
  const below = top + h * k + 10, above = top - H - 10, t = below + H < R.height - 8 ? below : above > 8 ? above : R.height - H - 12
  Object.assign(c.style, { left: Math.max(8, Math.min(left, R.width - W - 8)) + "px", top: Math.max(8, t) + "px" })
}
function prodPick(x, y, to) {
  if (prodLive()) { prod.asked = to ? { to } : { x, y }; return prodTell("choose", prod.asked) }
  const list = to ? (prod.map || []).filter(w => w.box[0] <= to[0] + 6 && w.box[1] <= to[1] + 6 && w.box[0] + w.box[2] >= to[0] + to[2] - 6 && w.box[1] + w.box[3] >= to[1] + to[3] - 6).sort((a, b) => a.box[2] * a.box[3] - b.box[2] * b.box[3]) : prodUnder(x, y)
  prod.around = list; prodCard(list[0] ? { ...list[0], more: list.length > 1 } : { kind: "page", words: "", selector: "body", page: "/", html: "", looks: "", box: [0, 0, 1280, 800], view: [1280, 800] })
}
/** What should change there. With several `ways` it can be left to the models what would be better. */
async function prodSend(ways = 1) {
  const text = $("prodtext").value.trim(), w = prod.chosen; if (!w || prod.busy) return; if (!text && ways === 1) return $("prodtext").focus()
  const { more, ...pin } = w, one = prodOne(), busy = on => { prod.busy = on; for (const id of ["prodgo", "prodways"]) $(id).disabled = on }; busy(true)
  const ok = one ? await prodDraws({ op: "change", id: prodSet().sketch.id, n: one.n, text, pin: { ...pin, size: prod.size } }) : await post("pin", JSON.stringify({ text, ways, pin: { ...pin, size: prod.size, sha: prodLive() ? prodView().sha : prod.pic } }))
  busy(false); if (ok) one ? prodPoint(false) : prodDrop()
}

/** Numbers where something was asked for, until it's there. */
const prodOpenPins = () => prodPins().filter(t => t.status !== "cancelled" && (t.status !== "done" || clock() - (t.spans.at(-1)?.end || 0) < 90))
function prodMarks() {
  if (!S) return
  if (prodAll()) return
  const list = prod.see === MAIN ? prodOpenPins() : []
  if (!prodLive()) { const now_ = list.map(t => { const w = (prod.map || []).find(w => w.selector === t.pin.selector); return w && prod.size === (t.pin.size || "desk") && [t.pin.n, ...w.box] }).filter(Boolean); prod.marks = now_; return prodNumbers() }
  const pins = list.map(t => ({ n: t.pin.n, selector: t.pin.selector, page: (t.pin.page || "/").split(/[?#]/)[0] })), key = JSON.stringify(pins)
  if (prod.heard && prod.sent !== key) { prod.sent = key; prodTell("pins", { pins }) } else prodNumbers()
}
function prodNumbers() {
  const box = $("prodmarks"), by_ = Object.fromEntries(prodPins().map(t => [t.pin.n, t])), list = prod.marks.filter(([n]) => by_[n]), key = JSON.stringify(list.map(([n, x, y, w]) => [n, x, y, w, by_[n].status])); if (box.dataset.for === key) return
  box.dataset.for = key
  box.replaceChildren(...list.map(([n, x, y, w]) => { const t = by_[n], b = el("button", "pin " + (shade(t) || "work"), t.status === "done" ? "✓" : String(n)); b.style.left = x + w + "px"; b.style.top = y + "px"; b.title = `${t.pin.text}\n${t.status === "done" ? "Done" : t.status === "pending" ? "Waiting to start" : capital(doing(t) || t.status)}`; b.onclick = () => openOne(t.owner, t.id); return b }))
}

function prodStart() {
  for (const e of document.querySelectorAll(".views")) for (const b of e.children) b.onclick = () => prodOpen(b.dataset.v === "product")
  $("prodsee").onchange = e => { const to = e.target.value; if (to === "versions") { e.target.value = prodSet()?.key || prod.see; return openVersions() }; prodSee(to); prodDraw() }
  for (const b of $("prodsize").children) b.onclick = () => { prod.size = b.dataset.size; for (const x of $("prodsize").children) x.setAttribute("aria-pressed", x === b); prodDrop(); prodDraw() }
  if (innerWidth <= 700) prod.size = "phone"; for (const x of $("prodsize").children) x.setAttribute("aria-pressed", x.dataset.size === prod.size)
  $("prodagain").onclick = () => prodMove()
  $("prodpath").onkeydown = e => { if (e.key !== "Enter") return; prodMove("/" + e.target.value.trim().replace(/^https?:\/\/[^/]+/, "").replace(/^\/+/, "")); e.target.blur() }
  $("prodtab").onclick = () => window.open(prod.url + prod.path, "_blank", "noopener")
  $("prodpoint").onclick = () => prodPoint(!prod.pointing); $("prodcancel").onclick = prodDrop; $("prodcard").onsubmit = e => { e.preventDefault(); prodSend() }
  $("prodwider").onclick = () => { if (prodLive()) return prodTell("choose", { wider: true }); const a = prod.around, i = a.findIndex(w => w.selector === prod.chosen.selector); if (a[i + 1]) prodCard({ ...a[i + 1], more: !!a[i + 2] }) }
  $("prodtext").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); prodSend() } }; $("prodways").onclick = () => prodSend(3)
  const glass = $("prodglass"); let from = null, soon = 0
  glass.onpointermove = e => {
    if (from) { const [x, y] = prodAt(e), b = [Math.min(x, from[0]), Math.min(y, from[1]), Math.abs(x - from[0]), Math.abs(y - from[1])]; if (b[2] + b[3] > 14) { from.far = b; prod.over = { box: b, kind: "area", words: "" }; prodLight() } return }
    if (prod.chosen || e.pointerType === "touch" || soon) return
    const [x, y] = prodAt(e); soon = requestAnimationFrame(() => { soon = 0; if (prodLive()) prodTell("over", { x, y }); else { prod.over = prodUnder(x, y)[0] || null; prodLight() } })
  }
  glass.onpointerdown = e => { if (e.button) return; e.preventDefault(); prodDrop(); from = prodAt(e); glass.setPointerCapture(e.pointerId) }
  glass.onpointerup = e => { if (!from) return; const far = from.far, [x, y] = prodAt(e); from = null; prodPick(x, y, far) }; glass.onpointercancel = () => { from = null }
  glass.onpointerleave = () => { if (!from) { prod.over = null; prodLight() } }
  glass.addEventListener("wheel", e => { e.preventDefault(); const [x, y] = prodAt(e), by_ = e.deltaMode ? 30 : 1; prodTell("scroll", { x, y, dx: e.deltaX * by_, dy: e.deltaY * by_ }) }, { passive: false })
  addEventListener("keydown", e => { if (e.key === "Escape" && prod.pointing && !document.querySelector("dialog[open]")) { e.stopImmediatePropagation(); if (prod.chosen) prodDrop(); else prodPoint(false) } }, true)
  new ResizeObserver(() => { if (prod.on && S) { prodFit(); prodLight() } }).observe($("prodroom"))
}
