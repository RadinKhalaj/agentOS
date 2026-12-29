/* One or several orchestrators: who they are, whom they lead, and the window to choose them. Loaded before the script in ui.html, whose
   helpers ($, el, S, lobby, ...) it uses once it runs. Mirrors leads.py. */
"use strict"
const LEAD = "orchestrator", MOST = 5, NTH = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]
const capital = s => s[0].toUpperCase() + s.slice(1)
const listed = names => names.length > 1 ? names.slice(0, -1).join(", ") + " and " + names.at(-1) : names[0] || ""
const heads = () => [LEAD, ...(S.leads || []).filter(x => !x.gone).map(x => x.id)]
const several = () => heads().length > 1
/** Who leads the others. Nothing if they are equals, or as long as the plan is still to say. */
const headOf = () => { const ids = heads(), h = S.head || "auto"; return ids.length === 1 ? LEAD : ids.includes(h) ? h : h === "none" || ["idle", "planning"].includes(S.status) ? "" : LEAD }
const chair = () => headOf() || LEAD
const isLead = id => id === LEAD || !!(S.leads || []).some(x => x.id === id)
const leadOf = id => id === LEAD ? { ...S.lead, agent: S.orchestrator || S.lead?.agent } : (S.leads || []).find(x => x.id === id) || {}
const modelOf = id => id === LEAD ? S.orchestrator : leadOf(id).on || leadOf(id).agent
const nth = id => { const n = +(/-(\d+)$/.exec(id)?.[1] || 1); return NTH[n] || n + "th" }
/** "orchestrator", or for one of several "Backend orchestrator". */
const called = id => !several() && id === LEAD ? LEAD : id === headOf() ? "lead orchestrator" : `${leadOf(id).area || nth(id)} orchestrator`
const titled = id => capital(called(id))
const bossOf = t => { const w = t?.lead || LEAD; return heads().includes(w) ? w : chair() }
/** Who has agents: everyone but the lead orchestrator, which has the others. It gets some only from the user. */
const workers = () => { const w = heads().filter(i => i !== headOf()); return w.length ? w : heads() }
const ledBy = m => { const w = heads().filter(i => m.leads?.includes(i)); return w.length ? w : workers().slice(0, 1) }
const crewOf = id => crew().filter(m => ledBy(m).includes(id))
/** Agents that an orchestrator would like to have. They join once somebody says yes. */
const hoped = () => several() && !S.ended ? S.team.filter(m => m.asked === "open") : []
const seat = id => id === LEAD ? "lead" : id, who_ = seat => seat === "lead" ? LEAD : seat  // in the picture the first one is called "lead"
/** With whom one of them also talks directly, although a lead orchestrator leads them all. */
const direct = id => headOf() ? (S.lines || []).filter(p => p.includes(id)).map(p => p.find(i => i !== id)).filter(i => heads().includes(i) && i !== headOf()) : []
/** Whoever leads the others first. */
const lineup = () => { const h = headOf(); return [...h ? [h] : [], ...heads().filter(i => i !== h)] }

/* ---- how hard they think ---- */
const EFFORTS = ["low", "medium", "high", "xhigh", "max"]
const spoken = e => (e === "xhigh" ? "extra high" : e || "usual") + " effort"
const nearest = (e, levels) => levels.filter(l => EFFORTS.indexOf(l) <= EFFORTS.indexOf(e)).at(-1) || levels[0]
/** What was said about one of them, unless it's up to the model. What you said about its model counts more than what the plan says. */
const ownEffort = (x, n, where = S) => x?.effort && (x.effort_by === "you" || !where.efforts?.[n]) ? x.effort : ""
/** How hard one of them thinks on a model. Nothing if it's as usual. */
const effortOf = (x, n) => { const want = ownEffort(x, n) || S.efforts?.[n] || "", l = S.thinks?.[n]?.levels; return !want || !l ? want : l.length ? nearest(want, l) : "" }
const onModel = (x, n) => effortOf(x, n) ? `${n} at ${spoken(effortOf(x, n))}` : n || ""
const setup = () => lobby || S  // what can be chosen. After a run that's for the next one
const thinks = n => (setup().thinks || {})[n] || { usual: "", levels: EFFORTS }
/** How hard a model thinks if nobody says anything about whoever runs on it. `set` = without what you said about the model, too. */
const usualOf = (n, set = false) => { const t = thinks(n), e = !set && setup().efforts?.[n] || t.usual; return EFFORTS.includes(e) && t.levels.length ? nearest(e, t.levels) : e }
/** Fills a list with how hard a model can think. `now` is what was said so far, and nothing means as usual. `alone` if nothing next to it says "Effort". */
function effortList(s, n, now, usual = usualOf(n), alone = false) {
  const { levels } = thinks(n), fits = now && levels.length ? nearest(now, levels) : "", says = e => alone ? spoken(e) : spoken(e).slice(0, -7)
  s.replaceChildren(...!levels.length ? [new Option(alone ? "effort can't be set" : "can't be set", "")] : [...levels.includes(usual) ? [] : [new Option(says(usual) + (usual ? " (usual)" : ""), "")], ...levels.map(e => new Option(says(e) + (e === usual ? " (usual)" : ""), e === usual ? "" : e))])
  s.disabled = !levels.length; s.title = levels.length ? "How hard it thinks. More takes longer and costs more" : `The program that runs ${n} has no setting for this`
  s.value = s.dataset.was = fits === usual ? "" : fits
}
/** What the list says now, if someone changed it. */
const newEffort = s => s.value === s.dataset.was ? undefined : s.value

/* ---- choosing them ---- */
let chosen = null  // what the open window says: { many, head, rows: [{ id, model, effort, area }] }. In `head` a row is its number, from 1
const before = () => !!lobby  // else a run is on, and each change counts at once
function headsOpen(at) {
  const c = lobby ? lobby.crew : S, others = (c.leads || []).filter(x => !x.gone), ids = [LEAD, ...others.map(x => x.id)], first = c.lead || {}
  chosen = { many: lobby ? c.many : ids.length, head: ids.includes(c.head) ? String(ids.indexOf(c.head) + 1) : c.head === "none" ? "none" : lobby ? "auto" : "1",
    rows: [{ id: LEAD, model: lobby ? lobby.lead : S.orchestrator, area: first.area || "", had: first }, ...others.map(x => ({ id: x.id, model: x.agent || "", area: x.area || "", had: x }))] }
  while (lobby && chosen.rows.length < chosen.many) chosen.rows.push(newRow())
  headsDraw(); set($("headsnote"), ""); $("heads").showModal()
  if (at) $("headrows").querySelectorAll("select")[at]?.focus()
}
const newRow = () => ({ id: "", model: "", area: "" })
function headsDraw() {
  const c = chosen, n = c.rows.length, parts = n > 1 || !!c.rows[0].area
  $("howmany").hidden = !before(); if (before()) $("howmany").replaceChildren(el("legend", "", "How many"), ...[0, 1, 2, 3, 4, 5].map(i => { const r = el("input"); r.type = "radio"; r.name = "howmany"; r.value = i; r.checked = c.many === i
    r.onchange = () => { c.many = i; if (i) { c.rows.length = Math.min(n, i); while (c.rows.length < i) c.rows.push(newRow()) } else c.rows = c.rows.filter((x, j) => !j || x.model || x.area || x.effort); if (+c.head > c.rows.length) c.head = "auto"; headsDraw(); $("howmany").querySelector(`[value="${i}"]`).focus() }
    return el("label", "", r, el("span", "", i || "As needed")) }))
  set($("headssay"), n > 1 ? "Each leads agents of its own, tests and reviews their work, and answers you about it."
    : c.many || !before() ? "One orchestrator leads everything. That's right for most projects." : "The first one looks at the project and brings in others only if it has big parts that can be built side by side. Usually it stays alone.")
  const names = before() ? lobby.leaders : Object.keys(models())
  $("headrows").classList.toggle("alone", !parts)
  $("headrows").replaceChildren(el("div", "cols", el("span"), el("span", "", "Runs on"), el("span", "", "Effort"), parts && el("span", "", "Its part of the project")), ...c.rows.map((x, i) => {
    const on = el("select"), hard = el("select"), part = el("input", "part"), off = el("button", "btn", "\u00d7"), who = `the ${NTH[i + 1]} orchestrator`; off.type = "button"; off.title = off.ariaLabel = `Remove ${who}`; on.ariaLabel = `What ${who} runs on`; part.ariaLabel = `The part of ${who}`; hard.ariaLabel = `How hard ${who} thinks`
    const list = () => { effortList(hard, x.model, x.effort ?? ownEffort(x.had, x.model, setup())); hard.onchange = () => x.effort = hard.value }
    on.replaceChildren(...i ? [new Option("the first one chooses", "")] : [], ...(i && before() ? Object.keys(lobby.models) : names).map(m => new Option(label(m), m))); if (x.model && ![...on.options].some(o => o.value === x.model)) on.add(new Option(x.model, x.model)); on.value = x.model; on.onchange = () => { x.model = on.value; list(); leadsDraw() }; list()
    part.value = x.area; part.maxLength = 40; part.placeholder = "the plan decides"; part.autocomplete = "off"; part.oninput = () => { x.area = part.value; leadsDraw() }
    off.onclick = () => { c.rows.splice(i, 1); if (c.many) c.many = Math.max(1, c.many - 1); if (c.head === String(i + 1)) c.head = before() ? "auto" : "1"; else if (+c.head > i + 1) c.head = String(c.head - 1); headsDraw() }
    return el("fieldset", "", el("legend", "", capital(who.slice(4))), el("span", "", el("b", "", capital(NTH[i + 1])), i ? null : el("i", "", "makes the plan")), on, hard, parts ? part : null, i ? off : null)
  }))
  $("headadd").hidden = n >= MOST; set($("headadd"), n > 1 ? "Add another" : "Choose another one yourself")
  leadsDraw()
}
function leadsDraw() {
  const c = chosen, s = $("headwho"), shown = c.rows.length > 1 || before() && c.many !== 1; $("headbox").hidden = !shown
  s.replaceChildren(...before() ? [new Option("the first one decides", "auto")] : [], new Option("nobody, they are equals", "none"), ...c.rows.length > 1 || before() ? c.rows.map((x, i) => new Option(`the ${NTH[i + 1]}${x.area.trim() ? `, ${x.area.trim()}` : x.model && i ? `, on ${x.model}` : ""}`, i + 1)) : [])
  s.value = c.head; if (s.selectedIndex < 0) s.value = c.head = before() ? "auto" : "1"
  set($("headsays"), c.head === "none" ? "They talk to each other, each decides about its own part, and nothing lands before all of them say that theirs is ready." : c.head === "auto" ? "The plan says who leads, or that they are equals. From three on, usually one of them leads."
    : "It leads the others, and they lead the agents. The others talk to it and not to each other, unless you or it want them to. It has the last word.")
}
async function headsSave(e) {
  const c = chosen, rows = c.rows.map(x => ({ id: x.id, model: x.model, effort: x.effort, area: x.area.trim() }))  // an effort only if it was changed
  if (before()) return post("team", JSON.stringify({ op: "set", many: c.many, head: c.head, rows }))
  const had = [LEAD, ...(S.leads || []).filter(x => !x.gone).map(x => x.id)], send = d => post("team", JSON.stringify(d))
  if (+c.head && !rows[c.head - 1]?.id) { e.preventDefault(); return set($("headsnote"), "Add it first. Once it has joined, you can let it lead the others.") }
  for (const x of rows.filter(x => x.id)) { const was = leadOf(x.id), d = { op: "change", id: x.id }; if (x.model && x.model !== modelOf(x.id)) d.model = x.model; if (x.area !== (was.area || "")) d.area = x.area; if (x.effort !== undefined) d.effort = x.effort; if (d.model || "area" in d || "effort" in d) await send(d) }
  const now_ = headOf() || "none", want = c.head === "none" ? "none" : rows[c.head - 1]?.id
  if (rows.length > 1 && want && want !== now_) await send({ op: "head", id: want })
  for (const id of had) if (!rows.some(x => x.id === id)) await send({ op: "remove", id })
  for (const x of rows.filter(x => !x.id)) await send({ op: "add", kind: LEAD, model: x.model, effort: x.effort, area: x.area })
}
function headsStart() {
  $("headadd").onclick = () => { const c = chosen; c.rows.push(newRow()); if (before()) c.many = c.many ? Math.max(c.many, c.rows.length) : c.rows.length; headsDraw(); $("headrows").lastChild.querySelector("select").focus() }
  $("headwho").onchange = e => { chosen.head = e.target.value; leadsDraw() }
  $("headsave").onclick = headsSave; $("headsopen").onclick = $("headsnow").onclick = () => headsOpen()
}
/** What the button under the message box says. */
const headsSay = c => c.many === 1 ? "1 orchestrator" : c.many ? `${c.many} orchestrators` : c.leads.length ? `${c.leads.length + 1} orchestrators or more` : "orchestrators as needed"
