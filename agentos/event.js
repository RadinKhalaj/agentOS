/* The dashboard's Hackathon tab. Loaded after board.js, whose helpers it uses. */
"use strict"
const PARTS = { event: "Event", ideas: "Ideas", judges: "Judges", rehearsal: "Rehearsal", pitch: "Pitch", hand: "Hand in" }
const ev = { part: "", form: {}, shots: {}, edit: "", at: 0 }  // `form` keeps what was typed until it's saved

/* ---- asking for things ---- */
async function event_(d) {
  board.wait = Date.now(); if (d) { board.wrong = ""; ev.at++; board.doing = "Working"; board.key = ""; boardDraw() }
  const n = ev.at, list = ev.part === "hand"
  try { const r = d ? await api("/api/hackathon", { ...d, list }) : await api("/api/hackathon" + (list ? "?list=1" : "")); if (n !== ev.at) return null; if (d) board.key = ""; board.got.hackathon = r; return r }
  catch (e) { if (d || !board.got.hackathon) { board.wrong = e.message; board.key = "" } return null }
  finally { if (d) board.doing = ""; boardDraw() }
}
/** Something is going on that this tab shows. */
const eventBusy = () => { const d = board.got.hackathon; return !!(d && (d.doing || d.online)) }
const forTeam = text => { boardShut(); $("text").value = text; $("text").focus(); $("text").scrollTop = 0; $("text").dispatchEvent(new Event("input")) }
/** An input that keeps what was typed when the page is drawn again. */
function typed(input, key, value, label) {
  input.value = ev.form[key] ?? value ?? ""; input.dataset.k = key; input.setAttribute("aria-label", label); input.oninput = () => { ev.form[key] = input.value }
  return input
}
const area = (key, value, label, rows, hint = "") => { const t = el("textarea"); t.rows = rows; t.placeholder = hint; return typed(t, key, value, label) }
const text_ = (key, value, label, hint = "", type = "text") => { const i = el("input"); i.type = type; i.placeholder = hint; return typed(i, key, value, label) }
const row_ = (label, input, note) => el("label", "line", el("span", "", label), input, note && el("small", "", note))
const forget = (...keys) => { for (const k of Object.keys(ev.form)) if (keys.some(x => k.startsWith(x))) delete ev.form[k] }
/** The little of Markdown that such a text has. */
const paragraphs = text => text.replace(/^(#+ .*)$/gm, "\n\n$1\n\n").split(/\n{2,}/).map(p => p.trim()).filter(Boolean).map(p => /^#+ /.test(p) ? el("h4", "", p.replace(/^#+ /, "")) : p.split("\n").every(l => /^[-*] /.test(l)) ? el("ul", "", ...p.split("\n").map(l => el("li", "", l.slice(2)))) : el("p", "", p))
const local = t => { if (!t) return ""; const d = new Date(t * 1000); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16) }
const lasts = s => { s = Math.max(0, Math.round(s / 60)); const d = s / 1440 | 0, h = (s % 1440) / 60 | 0, m = s % 60; return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min` }
const clock_ = s => `${s < 0 ? "-" : ""}${Math.abs(s) / 60 | 0}:${String(Math.abs(s) % 60).padStart(2, "0")}`
const weekday = t => { const d = new Date(t * 1000), today = d.toDateString() === new Date(clock() * 1000).toDateString(); return d.toLocaleString(undefined, { ...today ? {} : { weekday: "short" }, hour: "2-digit", minute: "2-digit" }) }

/* ---- the tab ---- */
function hackathon_() {
  const d = board.got.hackathon; if (!d) return board.wrong ? trouble() : [card("", "", empty("Looking..."))]
  ev.part ||= d.next.part || "event"
  const parts = seg("Part", PARTS, ev.part, k => { ev.part = k; $("boardmain").scrollTop = 0; if (k === "hand") event_() }), out = [parts]; parts.classList.add("parts")
  if (d.told) out.push(tiles(standing(d)))
  if (d.next.part !== ev.part || !d.told) out.push(el("p", "next", el("b", "", "Next: "), d.next.says, " ", d.next.part && d.next.part !== ev.part && button(`Go to ${PARTS[d.next.part]}`, () => { ev.part = d.next.part; board.key = ""; boardDraw(); if (ev.part === "hand") event_() })))
  if (d.doing) {
    const time = el("i", "", ""); time.dataset.since = d.doing.t; time.textContent = clock_(Math.round(clock() - d.doing.t)); const stop = el("button", "btn", "Stop"); stop.dataset.k = "stopjob"; stop.onclick = () => event_({ op: "stop" })
    out.push(Object.assign(el("div", "doing", el("b", "", d.doing.title[0].toUpperCase() + d.doing.title.slice(1)), time, el("span", "", d.doing.says || "starting"), stop), { role: "status" }))
  } else if (d.trouble) out.push(Object.assign(el("p", "wrong", d.trouble.says), { role: "alert" }))
  return [...out, ...trouble(), ...{ event: aboutEvent, ideas: someIdeas, judges: theJury, rehearsal: theDemo, pitch: thePitch, hand: handIn }[ev.part](d)]
}
/** A button for what takes a while, and only one of these at a time. */
const long = (d, text, act, cls) => { const b = button(text, act, cls); b.disabled ||= !!d.doing || !may("chat"); return b }
function standing(d) {
  const e = d.event, next = d.marks.find(m => m.at > clock()), j = d.judged, r = d.demo, over = d.phase === "over"
  return [e.ends ? [over ? "It closed" : "Time left", over ? weekday(e.ends) : lasts(e.ends - clock()), over ? "" : "until " + weekday(e.ends)] : ["Time left", "?", "say when it ends, under Event"],
    next && [next.title, weekday(next.at), next.text], j && ["The judges", `${Math.round(j.total)} of 100`, j.now ? "for what is there now" : "before the last changes"], r && ["Rehearsal", r.ok ? "Went well" : "Went wrong", r.now ? "with what is there now" : "before the last changes"]].filter(Boolean)
}

/* ---- who judges ---- */
const and = list => list.length > 1 ? `${list.slice(0, -1).join(", ")} and ${list.at(-1)}` : list.join("")
/** How many there are, and a row for each. What was typed is in ev.form until it's saved, like everything else here. */
function seats(d, key, have) {
  const rows = ev.form[key] || have.map(j => ({ ...j })), keep = () => { ev.form[key] = rows }, again = () => { keep(); board.key = ""; boardDraw() }
  const known = name => d.kinds.find(k => k.name.toLowerCase() === name.trim().toLowerCase()), usual = text => !text.trim() || d.kinds.some(k => k.about === text.trim())
  const many = el("select"), kinds = el("datalist", "", ...d.kinds.map(k => new Option(k.name))); kinds.id = "kinds"
  many.append(new Option("Not known yet", 0), ...Array.from({ length: d.most }, (_, n) => new Option(n ? `${n + 1} judges` : "1 judge", n + 1))); many.value = rows.length; many.dataset.k = key; many.setAttribute("aria-label", "How many judges")
  many.onchange = () => { const n = Number(many.value); while (rows.length < n) rows.push({ ...d.kinds.find(k => !rows.some(j => known(j.name) === k)) || { name: "", about: "" } }); rows.length = n; again() }
  const row = (j, n) => {
    const who = el("input"), about = el("textarea"), off = el("button", "btn", "×"), name = (x, k, text) => { x.dataset.k = `${key}.${n}.${k}`; x.setAttribute("aria-label", `Judge ${n + 1}: ${text}`) }
    name(who, "name", "speciality"); name(about, "about", "what they look for"); name(off, "off", "take off"); off.title = "Take this one off"; off.onclick = () => { rows.splice(n, 1); again() }
    who.value = j.name; who.maxLength = 80; who.placeholder = "What they know best"; who.setAttribute("list", "kinds"); about.value = j.about; about.maxLength = 400; about.rows = 2; about.placeholder = "What they look for. You can leave it empty."
    who.oninput = () => { j.name = who.value; if (usual(about.value)) j.about = about.value = known(who.value)?.about || ""; keep() }; about.oninput = () => { j.about = about.value; keep() }
    return el("div", "seat", who, about, off)
  }
  return { rows, box: el("div", "seats", many, kinds, ...rows.map(row)) }
}

/* ---- what it's about ---- */
const lines_ = rows => { const same = new Set(rows.map(r => r.weight)).size < 2; return rows.map(r => r.name + (same || !r.weight ? "" : ` ${r.weight}`) + (r.about ? `: ${r.about}` : "")).join("\n") }
function aboutEvent(d) {
  const e = d.draft || d.event, out = [], at = d.draft ? "draft." : "event."
  if (!d.draft) {
    const box = area("read", "", "The event's page or what it says", d.told ? 1 : 3, "https://the-event.com/rules"), go = long(d, "Read it", async () => { if (await event_({ op: "read", text: box.value })) { forget("read"); board.key = ""; boardDraw() } }, d.told ? "btn" : "btn go")
    const read = el("div", "", el("p", "", "Paste the address of the event's page, or the text from it. A model picks out what is judged, the prizes, the rules and when it ends, and you check that before it's used."), box, el("div", "acts", go))
    out.push(card(d.told ? "" : "What is the event about?", "", d.told ? el("details", "", el("summary", "", "Read it from the event's page again"), read) : read))
  }
  const ends = text_(at + "ends", local(e.ends), "When it has to be handed in", "", "datetime-local"), demo = text_(at + "demo", e.demo, "Minutes for the demo", "", "number"); demo.min = .5; demo.step = .5; demo.max = 60
  const name = text_(at + "name", e.name, "Name"), fields = { criteria: area(at + "criteria", lines_(e.criteria), "What is judged", 4, "Originality 40: how new it is\nTechnology 30\nImpact 30"), prizes: area(at + "prizes", lines_(e.prizes), "Prizes", 2, "Best use of maps: 500 euros"),
    submit: area(at + "submit", e.submit.join("\n"), "What has to be handed in", 2, "A public repository\nA video of two minutes"), rules: area(at + "rules", e.rules, "Rules", 3), team: area(at + "team", e.team, "Your team", 2, "Two developers and a designer. One of us is a nurse.") }
  const ai = text_(at + "ai", e.ai, "What they say about AI tools", "Allowed, but it has to be mentioned"), jury = seats(d, at + "judges", e.judges)
  const save = button("Save", async () => {
    const t = ends.value ? new Date(ends.value).getTime() / 1000 : 0
    if (await event_({ op: "save", event: { url: e.url, name: name.value, ends: t, demo: demo.value, ai: ai.value, judges: jury.rows, ...Object.fromEntries(Object.entries(fields).map(([k, x]) => [k, x.value])) } })) { forget("draft.", "event."); $("boardmain").scrollTop = 0; board.key = ""; boardDraw() }
  }, "btn go"); save.disabled ||= !may("chat")
  out.push(card(d.draft ? "Is this right?" : d.told ? "The event" : "Or fill it in yourself", d.draft ? "nothing of it is used until you save it" : "all of it is optional",
    el("div", "lines", row_("Name", name), row_("Hand in by", ends, "Runs then end in time to rehearse, and you're told when to stop adding things."), row_("Demo, in minutes", demo, "How long you have to show your project. The pitch is written for that."), row_("Judged on", fields.criteria, "One per line. A number after it says how much it counts."),
      Object.assign(el("div", "line", el("span", "", "Judges"), jury.box, el("small", "", jury.rows.length ? "What each of them knows best, and what they look for." : `Until you know, ${and(d.kinds.slice(0, 3).map(k => `${/^[aeiou]/i.test(k.name) ? "an" : "a"} ${k.name.toLowerCase()}`))} look at it.`)), { role: "group", ariaLabel: "Judges" }),
      row_("Prizes", fields.prizes, "One per line"), row_("To hand in", fields.submit, "One per line"), row_("Rules", fields.rules), row_("About AI tools", ai), row_("Your team", fields.team, "What you know and have. Ideas and the pitch build on it.")),
    el("div", "acts", save, d.draft && button("Drop it", () => { forget("draft."); event_({ op: "drop" }) }), d.told && !d.draft && d.own && button("It's not for a hackathon", () => confirm("Forget the event? Ideas, scores and rehearsals are kept.") && event_({ op: "forget" })))))
  return out
}

/* ---- ideas ---- */
function someIdeas(d) {
  const x = d.ideas, wish = area("wish", x?.wish, "What you want", 2, "Something with maps. We know the city's open data, and one of us is a nurse.")
  const out = [card("Ideas", "from different models, and the orchestrator picks what can win", el("p", "", "Say what you want, have or know, or leave it empty." + (d.event.criteria.length ? "" : " They fit better once you've said under Event what is judged.")), wish,
    el("div", "acts", long(d, x ? "Get other ideas" : "Get ideas", async () => { if (await event_({ op: "ideas", text: wish.value })) forget("wish") }, x ? "btn" : "btn go")))]
  if (x) out.push(el("div", "ideas", ...x.list.map((i, n) => card(i.title, i.score == null ? "" : `${i.score} of 100`, el("p", "", i.pitch), el("dl", "", ...[["For", i.who], ["In the demo", i.wow], ["Fits", i.fits], ["Prize", i.prize], ["Risk", i.risk], ["Why this place", i.why], ["To make it better", i.better], ["Takes", i.hours ? `about ${i.hours} hours` : ""]].flatMap(([k, v]) => v ? [el("dt", "", k), el("dd", "", v)] : [])),
    el("div", "acts", may("chat") && Object.assign(button("Build this", () => forTeam([i.brief, i.better].filter(Boolean).join("\n\n")), n ? "btn" : "btn go"), { title: "Puts it in the chat, where you can still change it" }))))))
  return out
}

/* ---- the jury ---- */
function theJury(d) {
  const j = d.judged, out = [], c = d.event.criteria, unsaid = why => el("small", "", why), shut_ = () => { ev.edit = ""; forget("jury."); board.key = ""; boardDraw() }
  if (ev.edit === "jury") {
    const who = seats(d, "jury.judges", d.jury)
    out.push(card("Who judges", "", el("p", "", "Take as many as your event has, and say what each of them knows best. They judge the project from there, and plans, ideas and the pitch are made with them in mind. Each judge is one more question to a model, so more of them take longer and cost more."), who.box,
      el("div", "acts", button("Save", async () => { if (await event_({ op: "jury", judges: who.rows })) shut_() }, "btn go"), button("Cancel", shut_))))
  } else {
    const about = el("dl", "", el("dt", "", "Who"), el("dd", "", d.jury.map(x => x.name).join(", "), !d.event.judges.length && unsaid("The usual three, because nobody said who judges.")),
      el("dt", "", "Judged on"), el("dd", "", (c.length ? lines_(c.map(x => ({ ...x, about: "" }))).split("\n") : d.usual).join(", "), !c.length && unsaid("The usual things, because nobody said what is judged.")))
    const had = j && ["the code", j.seen && "the pictures from your rehearsal", j.heard && "your pitch"].filter(Boolean), more = j && [!j.seen && "a rehearsal of what is there now", !j.heard && "a written pitch"].filter(Boolean)
    out.push(card("The judges", j ? [`asked ${day(j.t)}`, j.cost && `for ${money(j.cost)}`, j.jury && j.judges.length < j.jury.length && `${j.judges.length} of ${j.jury.length} answered`].filter(Boolean).join(", ") : "",
      el("p", "", "Each of them looks at the project alone, on different models if you have several. They read the code, see the pictures from your last rehearsal and read your pitch, because they can't be there for the demo."), about,
      j && el("p", "facts", [!j.now && "The project has changed since.", !j.same && "The judges have changed since.", `They had ${and(had)}.`, more.length && `With ${and(more)}, they could judge the demo better.`].filter(Boolean).join(" ")),
      el("div", "acts", long(d, j ? "Ask them again" : "Ask the judges", () => event_({ op: "judge" }), j ? "btn" : "btn go"), may("chat") && button("Change the judges", () => { ev.edit = "jury"; board.key = ""; boardDraw() }),
        may("chat") && button("Change what is judged", () => { ev.part = "event"; board.key = ""; boardDraw(); $("boardmain").querySelector("[data-k$='.criteria']").focus() }))))
  }
  if (!j) return out
  const asks = new Map(); for (const x of j.judges) for (const q of x.questions) if (q) asks.set(q, [...new Set([...asks.get(q) || [], x.as])])
  out.push(el("div", "cols", card(`${j.total} of 100`, d.scores.length > 1 ? `${d.scores.at(-2)[1]} the time before${d.others ? ", from other judges" : ""}` : "", j.says && el("p", "", j.says), table([["Judged on", "l"], ["Score", ""], ["From and to", ""]], j.marks.map(m => [m.name, el("span", "", meter_(m.score * 10), m.score.toFixed(1)), `${m.low}–${m.high}`])),
    el("p", "facts", "These are models, so take the scores as a rough guide: good for comparing one version with the next, not for guessing your place." + (j.usual ? " Your event didn't say what is judged, so they went by what is usual." : ""))),
    card("What to do next", "what gains most for the time it takes comes first", j.todo.length ? el("ol", "plain todo", ...j.todo.map(t => el("li", "", t.what, el("small", "", [t.criterion, t.why, `about ${t.minutes} min`].filter(Boolean).join(" · "))))) : empty("They had nothing to change."),
      el("div", "acts", j.goal && may("chat") && button("Have the team do this", () => forTeam(j.goal), "btn go")))))
  out.push(el("div", "cols", ...j.judges.map(x => card(x.as[0].toUpperCase() + x.as.slice(1), `${x.total} of 100, ${x.agent}`, el("p", "", "+ " + x.best), el("p", "", "− " + x.worst), el("details", "", el("summary", "", "Their reasons"), el("ul", "plain", ...x.marks.map(m => el("li", "", el("b", "", `${m.criterion}, ${m.score}: `), m.why))))))))
  out.push(el("div", "cols", asks.size > 0 && card("What they would ask you", "", el("ul", "plain asks", ...[...asks].map(([q, who]) => el("li", "", q, el("small", "", who.join(", ")))))), trend("Score over time", d.scores, "")))
  return out
}
const meter_ = share => { const s = el("s"), m = el("span", "meter", s); s.style.width = share + "%"; return m }

/* ---- the rehearsal ---- */
function picture(run, shot) {
  const key = run + "/" + shot.file, img = el("img", shot.phone ? "phone" : ""), b = el("button", "shot", img, el("span", "", shot.shows)); img.alt = shot.shows; b.dataset.k = key
  const have = ev.shots[key] ||= fetch(`/api/shot?id=${encodeURIComponent(run)}&file=${encodeURIComponent(shot.file)}`, { headers: { "X-Token": token } }).then(r => { if (!r.ok) throw 0; return r.blob() }).then(URL.createObjectURL)
  have.then(url => { img.src = url }).catch(() => { delete ev.shots[key]; img.alt = "This picture couldn't be loaded" })
  b.onclick = async () => {
    const url = await have.catch(() => ""), box = el("dialog", "big"), big = el("img"), shut_ = el("button", "btn last", "Close"), get = el("a", "btn", "Download"); if (!url) return
    big.src = url; big.alt = shot.shows; get.href = url; get.download = `${line(shot.shows, 40).replace(/[^\w]+/g, "-").replace(/^-|-$/g, "") || "picture"}.png`; shut_.onclick = () => box.close(); box.onclose = () => box.remove(); box.setAttribute("aria-label", shot.shows)
    box.append(big, el("div", "acts", get, shut_)); document.body.append(box); box.showModal()
  }
  return b
}
const code = q => { const s = svg("svg", { viewBox: `0 0 ${q.size} ${q.size}`, class: "qr", role: "img", "aria-label": "QR code with this link", "shape-rendering": "crispEdges" }); s.append(svg("rect", { width: q.size, height: q.size, fill: "#fff" }), svg("path", { d: q.path, fill: "#000" })); return s }
function theDemo(d) {
  const s = d.start, r = d.demo, on = d.online, out = [], edit = d.own && (ev.edit === "start" || !s)
  const about = el("p", "", "A fresh copy of what is committed is set up and started, like on the day. Then its pages are opened, also on a phone and without internet, and you see what a judge would see. No model is needed for that.")
  const known = s && el("dl", "", ...[["Set it up", s.setup], ["Start it", s.start], ["Opens at", s.address], ["Pages", s.pages.map(p => p.path + (p.shows ? `: ${p.shows}` : "")).join("\n")]].flatMap(([k, v]) => v ? [el("dt", "", k), el("dd", "", el("code", "", v))] : []))
  if (edit) {
    const f = { setup: text_("start.setup", s?.setup, "Set it up", "npm install"), start: text_("start.start", s?.start, "Start it", "npm run dev"), address: text_("start.address", s?.address, "Opens at", "http://localhost:3000"), pages: area("start.pages", s?.pages.map(p => p.path + (p.shows ? `: ${p.shows}` : "")).join("\n"), "Pages to look at", 2, "/: the first page\n/map: the map with three routes") }
    const save = async () => { const ok = await event_({ op: "start", start: Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.value]).concat([["needs", s?.needs || []]])) }); if (ok) { ev.edit = ""; forget("start.") } return ok }
    out.push(card("Rehearse the demo", "", about, el("div", "acts", long(d, "Find out how it starts", async () => { forget("start."); ev.edit = ""; await event_({ op: "how" }) }, "btn go")), el("h3", "", "Or say it yourself"),
      el("div", "lines", row_("Set it up", f.setup, "What has to run once. Can be empty."), row_("Start it", f.start), row_("Opens at", f.address, "Leave it empty if it isn't a web page, but a command that shows something."), row_("Pages to look at", f.pages, "One per line, the first one first")),
      el("div", "acts", long(d, "Save and rehearse", async () => { if (await save()) await event_({ op: "rehearse" }) }), s && button("Cancel", () => { ev.edit = ""; forget("start."); board.key = ""; boardDraw() }))))
  } else if (!s) out.push(card("Rehearse the demo", "", about, el("p", "facts", "The host has to say first how the project is started, because that runs on their computer.")))
  else {
    const go = long(d, s.ok ? r ? "Rehearse again" : "Rehearse" : "Run this", async () => { if (s.ok || await event_({ op: "start", start: s })) await event_({ op: "rehearse" }) }, "btn go"); go.disabled ||= !s.ok && !d.own
    out.push(card("Rehearse the demo", r ? `last ${day(r.t)}` : "", !r && about, known, s.needs.length > 0 && el("p", "", `It needs: ${s.needs.join("; ")}`), !s.ok && el("p", "hold", d.own ? "A model found these commands in the project. They run on this computer and not in a container, so have a look at them first." : "The host has to look at these commands first."),
      el("div", "acts", go, d.own && button("Change the commands", () => { ev.edit = "start"; board.key = ""; boardDraw() }))))
  }
  if (r) {
    const row = i => el("li", i.state, el("b", "", i.title), el("i", "", i.seconds >= 1 ? `${i.seconds} s` : STANDS[i.state]), el("span", "", i.says), i.detail && el("details", "", el("summary", "", "Details"), el("pre", "", i.detail)))
    out.push(el("div", "cols", card(r.ok ? "It went well" : "It went wrong", r.now ? "with what is there now" : "the project has changed since", el("ul", "checks", ...r.steps.map(row)), el("div", "acts", r.goal && may("chat") && button("Have the team put this right", () => forTeam(r.goal), "btn go"))),
      r.shots.length ? card("What a judge sees", "", el("div", "shots", ...r.shots.map(x => picture(r.id, x)))) : null))
  }
  if (s?.ok || on) {
    const off = text => d.own && button(text, () => event_({ op: "offline" }))
    out.push(card("Put it online", "", el("p", "", `The project runs on ${d.own ? "this" : "the host's"} computer, at an address anyone can open. For judges who want to try it themselves. It's gone when ${d.own ? "you stop it or close" : "the host stops it or closes"} AgentOS.`),
      !on ? d.own ? el("div", "acts", button("Put it online", () => event_({ op: "online" }))) : el("p", "facts", "Only the host can do this.")
        : !on.url ? el("div", "acts", el("span", "facts", on.says ? on.says[0].toUpperCase() + on.says.slice(1) : "Starting"), off("Stop"))
          : el("div", "online", on.qr && code(on.qr), el("div", "", Object.assign(el("a", "", on.url), { href: on.url, target: "_blank", rel: "noopener noreferrer" }), el("p", "facts", "Judges can point their phone's camera at the code."), el("div", "acts", button("Copy the link", b => copy(on.url, b)), off("Take it off"))))))
  }
  return out
}

/* ---- what to say ---- */
function thePitch(d) {
  const k = d.kit, out = [card("The pitch and the text to hand in", k ? `written ${day(k.t)}` : "", el("p", "", "A model reads the project and writes what to hand in, what to say while you show what, and what they may ask. Make it your own: people hear when you read something out."),
    k && el("p", "facts", `${k.now ? "" : "The project has changed since. "}Both are kept on ${d.own ? "this" : "the host's"} computer, as pitch.md and submission.md in the project's folder .agentos. Git ignores that folder, so they aren't in your repository.`), el("div", "acts", k && button("Practise", () => practise(k), "btn go"), long(d, k ? "Write it again" : "Write it", () => (!k || confirm("Write it again? What you changed in it is lost.")) && event_({ op: "kit" }), k ? "btn" : "btn go")))]
  if (!k) return out
  if (k.missing.length) out.push(card("Only you can fill this in", "", el("ul", "plain", ...k.missing.map(m => el("li", "", m)))))
  let at = 0; const editing = ev.edit === "kit", total = k.script.reduce((s, p) => s + p.seconds, 0)
  if (editing) {
    const title = text_("kit.title", k.title, "Title"), tag = text_("kit.tagline", k.tagline, "In one line"), story = area("kit.story", k.story, "The text", 12), backup = area("kit.backup", k.backup, "If something fails", 2)
    const parts = k.script.map((p, n) => { const s = text_(`kit.${n}.seconds`, p.seconds, "Seconds", "", "number"); s.min = 1; return { seconds: s, say: area(`kit.${n}.say`, p.say, "Say", 3), show: text_(`kit.${n}.show`, p.show, "Show") } })
    out.push(card("Change it", "", el("div", "lines", row_("Title", title), row_("In one line", tag), row_("The text", story, "Markdown works on most sites"), ...parts.flatMap((p, n) => [el("h3", "", `Part ${n + 1}`), row_("Say", p.say), row_("Show", p.show), row_("Seconds", p.seconds)]), row_("If something fails", backup)),
      el("div", "acts", button("Save", async () => { if (await event_({ op: "keep", kit: { title: title.value, tagline: tag.value, story: story.value, backup: backup.value, script: parts.filter(p => p.say.value.trim()).map(p => ({ seconds: p.seconds.value, say: p.say.value, show: p.show.value })) } })) { ev.edit = ""; forget("kit."); board.key = ""; boardDraw() } }, "btn go"),
        button("Cancel", () => { ev.edit = ""; forget("kit."); board.key = ""; boardDraw() }))))
    return out
  }
  out.push(el("div", "cols",
    card("What to say", `${clock_(total)} of ${clock_(Math.round(d.event.demo * 60))}`, el("ol", "script", ...k.script.map(p => { const li = el("li", "", el("time", "", clock_(at)), el("div", "", el("p", "", p.say), el("small", "", "Show: " + p.show))); at += p.seconds; return li })), k.backup && el("p", "facts", "If something fails: " + k.backup),
      el("div", "acts", may("chat") && button("Change it", () => { ev.edit = "kit"; board.key = ""; boardDraw() }), button("Copy the script", b => copy(k.pitch, b)))),
    card("What to hand in", k.title, k.tagline && el("p", "", el("b", "", k.tagline)), el("div", "story", ...paragraphs(k.story)), k.built_with.length > 0 && el("p", "facts", "Built with " + k.built_with.join(", ")),
      el("div", "acts", button("Copy the text", b => copy(k.submission, b)), button("Download it", () => save_("submission.md", k.submission))))))
  if (k.asked.length) out.push(card("What they may ask", "think of your answer first, then open theirs", ...k.asked.map(q => el("details", "asked", el("summary", "", q.question), el("p", "", q.answer)))))
  return out
}
/** Large text and a clock, one part after the other. */
function practise(k) {
  const box = el("dialog", "stage"), say = el("p", "say"), show = el("p", "show"), left = el("b", ""), all = el("span", ""), step = el("span", ""), go = el("button", "btn go", "Start"), back = el("button", "btn", "Back"), next = el("button", "btn", "Next"), end = el("button", "btn last", "Close")
  const total = k.script.reduce((s, p) => s + p.seconds, 0); let n = 0, spent = 0, gone = 0, since = 0  // seconds in all, and in this part, before it last went on
  const live_ = () => since ? (performance.now() - since) / 1000 : 0
  const draw_ = () => {
    const p = k.script[n], here_ = Math.round(p.seconds - gone - live_()), rest = Math.round(total - spent - live_())
    set(say, p.say); set(show, p.show ? "Show: " + p.show : ""); set(left, clock_(here_)); box.classList.toggle("late", here_ < 0); set(step, `Part ${n + 1} of ${k.script.length}`); set(all, rest < 0 ? `${clock_(-rest)} over` : `${clock_(rest)} left in all`)
    set(go, since ? "Pause" : spent + gone ? "Go on" : "Start"); back.disabled = !n; next.disabled = n === k.script.length - 1
  }
  const hold = () => { const t = live_(); spent += t; gone += t; since = 0 }, to = m => { if (m < 0 || m >= k.script.length) return; const on = !!since; hold(); n = m; gone = 0; if (on) since = performance.now(); draw_() }
  go.onclick = () => { if (since) hold(); else since = performance.now(); draw_() }; back.onclick = () => to(n - 1); next.onclick = () => to(n + 1); end.onclick = () => box.close()
  const timer = setInterval(draw_, 250); box.onclose = () => { clearInterval(timer); box.remove() }
  box.onkeydown = e => { if (e.key === " " && e.target === box || e.key === "p") { e.preventDefault(); go.click() } else if (e.key === "ArrowRight") to(n + 1); else if (e.key === "ArrowLeft") to(n - 1) }
  box.setAttribute("aria-label", "Practise the pitch"); box.append(el("header", "", left, step, all), say, show, el("div", "acts", go, back, next, end), el("p", "facts", "The arrow keys go from part to part.")); document.body.append(box); draw_(); box.showModal(); go.focus()
}

/* ---- handing it in ---- */
function handIn(d) {
  const row = i => el("li", i.state, el("b", "", i.title), el("i", "", i.state === "good" ? "OK" : ""), el("span", "", i.says), i.detail && el("details", "", el("summary", "", "Which"), el("pre", "", i.detail)), i.fix && may("chat") && el("div", "", button("Have the team do this", () => forTeam(i.fix))))
  const wanted = d.event.submit.length ? d.event.submit : ["The text about the project", "A link to the repository", "Pictures of it", `A video of the demo, ${d.event.demo} minutes at most`], tick = x => { const c = el("input"); c.type = "checkbox"; c.checked = d.handed.includes(x); c.disabled = !may("chat"); c.dataset.k = "tick" + x; c.onchange = () => event_({ op: "tick", text: x, on: c.checked }); return el("label", "hold", c, x) }
  return [el("div", "cols", card("Before you hand it in", "checked just now", d.list ? el("ul", "checks", ...d.list.map(row)) : empty("Checking...")),
    card("What they want", d.event.submit.length ? "from the event's page" : "what most events ask for", ...wanted.map(tick), d.event.url && el("p", "facts", Object.assign(el("a", "", "The event's page"), { href: d.event.url, target: "_blank", rel: "noopener noreferrer" })),
      d.kit ? el("div", "acts", button("Copy the text", b => copy(d.kit.submission, b))) : el("p", "facts", "The text and the pitch are written under Pitch, and the pictures come from a rehearsal.")))]
}

/** How much time is left, for everyone who has the page open. */
function countdown(e) {
  const box = $("ends"), left = e ? e.ends - clock() : -1; box.hidden = left <= 0; if (left <= 0) return
  const next = e.marks.find(m => m.at > clock()); stat("ends", span(left), "to hand in"); box.classList.toggle("soon", left < 3600)
  box.title = [e.name, `It has to be handed in by ${weekday(e.ends)}.`, next && `${weekday(next.at)}: ${next.title}.`].filter(Boolean).join("\n")
}
