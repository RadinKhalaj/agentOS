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

/* ---- choosing them ---- */
let chosen = null  // what the open window says: { many, head, rows: [{ id, model, area }] }. In `head` a row is its number, from 1
const before = () => !!lobby  // else a run is on, and each change counts at once
function headsOpen(at) {
  const c = lobby ? lobby.crew : S, others = (c.leads || []).filter(x => !x.gone), ids = [LEAD, ...others.map(x => x.id)], first = c.lead || {}
  chosen = { many: lobby ? c.many : ids.length, head: ids.includes(c.head) ? String(ids.indexOf(c.head) + 1) : c.head === "none" ? "none" : lobby ? "auto" : "1",
    rows: [{ id: LEAD, model: lobby ? lobby.lead : S.orchestrator, area: first.area || "" }, ...others.map(x => ({ id: x.id, model: x.agent || "", area: x.area || "" }))] }
  while (lobby && chosen.rows.length < chosen.many) chosen.rows.push({ id: "", model: "", area: "" })
  headsDraw(); set($("headsnote"), ""); $("heads").showModal()
  if (at) $("headrows").querySelectorAll("select")[at]?.focus()
}
function headsDraw() {
  const c = chosen, n = c.rows.length, parts = n > 1 || !!c.rows[0].area
  $("howmany").hidden = !before(); if (before()) $("howmany").replaceChildren(el("legend", "", "How many"), ...[0, 1, 2, 3, 4, 5].map(i => { const r = el("input"); r.type = "radio"; r.name = "howmany"; r.value = i; r.checked = c.many === i
    r.onchange = () => { c.many = i; if (i) { c.rows.length = Math.min(n, i); while (c.rows.length < i) c.rows.push({ id: "", model: "", area: "" }) } else c.rows = c.rows.filter((x, j) => !j || x.model || x.area); if (+c.head > c.rows.length) c.head = "auto"; headsDraw(); $("howmany").querySelector(`[value="${i}"]`).focus() }
    return el("label", "", r, el("span", "", i || "As needed")) }))
  set($("headssay"), n > 1 ? "Each leads agents of its own, tests and reviews their work, and answers you about it."
    : c.many || !before() ? "One orchestrator leads everything. That's right for most projects." : "The first one looks at the project and brings in others only if it has big parts that can be built side by side. Usually it stays alone.")
  const names = before() ? lobby.leaders : Object.keys(models())
  $("headrows").classList.toggle("alone", !parts)
  $("headrows").replaceChildren(el("div", "cols", el("span"), el("span", "", "Runs on"), parts && el("span", "", "Its part of the project")), ...c.rows.map((x, i) => {
    const on = el("select"), part = el("input"), off = el("button", "btn", "\u00d7"), who = `the ${NTH[i + 1]} orchestrator`; off.type = "button"; off.title = off.ariaLabel = `Remove ${who}`; on.ariaLabel = `What ${who} runs on`; part.ariaLabel = `The part of ${who}`
    on.replaceChildren(...i ? [new Option("the first one chooses", "")] : [], ...(i && before() ? Object.keys(lobby.models) : names).map(m => new Option(label(m), m))); if (x.model && ![...on.options].some(o => o.value === x.model)) on.add(new Option(x.model, x.model)); on.value = x.model; on.onchange = () => { x.model = on.value; leadsDraw() }
    part.value = x.area; part.maxLength = 40; part.placeholder = "the plan decides"; part.autocomplete = "off"; part.oninput = () => { x.area = part.value; leadsDraw() }
    off.onclick = () => { c.rows.splice(i, 1); if (c.many) c.many = Math.max(1, c.many - 1); if (c.head === String(i + 1)) c.head = before() ? "auto" : "1"; else if (+c.head > i + 1) c.head = String(c.head - 1); headsDraw() }
    return el("fieldset", "", el("legend", "", capital(who.slice(4))), el("span", "", el("b", "", capital(NTH[i + 1])), i ? null : el("i", "", "makes the plan")), on, parts ? part : null, i ? off : null)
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
  const c = chosen, rows = c.rows.map(x => ({ ...x, area: x.area.trim() }))
  if (before()) return post("team", JSON.stringify({ op: "set", many: c.many, head: c.head, rows }))
  const had = [LEAD, ...(S.leads || []).filter(x => !x.gone).map(x => x.id)], send = d => post("team", JSON.stringify(d))
  if (+c.head && !rows[c.head - 1]?.id) { e.preventDefault(); return set($("headsnote"), "Add it first. Once it has joined, you can let it lead the others.") }
  for (const x of rows.filter(x => x.id)) { const was = leadOf(x.id), d = { op: "change", id: x.id }; if (x.model && x.model !== modelOf(x.id)) d.model = x.model; if (x.area !== (was.area || "")) d.area = x.area; if (d.model || "area" in d) await send(d) }
  const now_ = headOf() || "none", want = c.head === "none" ? "none" : rows[c.head - 1]?.id
  if (rows.length > 1 && want && want !== now_) await send({ op: "head", id: want })
  for (const id of had) if (!rows.some(x => x.id === id)) await send({ op: "remove", id })
  for (const x of rows.filter(x => !x.id)) await send({ op: "add", kind: LEAD, model: x.model, area: x.area })
}
function headsStart() {
  $("headadd").onclick = () => { const c = chosen; c.rows.push({ id: "", model: "", area: "" }); if (before()) c.many = c.many ? Math.max(c.many, c.rows.length) : c.rows.length; headsDraw(); $("headrows").lastChild.querySelector("select").focus() }
  $("headwho").onchange = e => { chosen.head = e.target.value; leadsDraw() }
  $("headsave").onclick = headsSave; $("headsopen").onclick = $("headsnow").onclick = () => headsOpen()
}
/** What the button under the message box says. */
const headsSay = c => c.many === 1 ? "1 orchestrator" : c.many ? `${c.many} orchestrators` : c.leads.length ? `${c.leads.length + 1} orchestrators or more` : "orchestrators as needed"
