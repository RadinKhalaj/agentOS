// The phone app's screens. The session's own page comes from the host's computer and is shown inside ours, from another address, so it can't
// see anything here. API keys are only entered and used outside it.
import "./store.js"
import { Failed, Host, KNOWN, Lender, PROVIDERS, Refused, account, modelOf, models, provider, titleOf } from "./work.js"

const $ = id => document.getElementById(id), page = $("page")
const el = (tag, set = {}, ...kids) => { const e = Object.assign(document.createElement(tag), set); e.append(...kids.filter(Boolean)); return e }
const button = (text, onclick, cls = "") => el("button", { type: "button", className: "wide " + cls, textContent: text, onclick })
const p = (text, className = "") => el("p", { textContent: text, className })
const field = (placeholder, more = {}) => {
  const e = el("input", { placeholder, ariaLabel: placeholder, autocomplete: "off", spellcheck: false, ...more })
  e.setAttribute("autocapitalize", "off")
  return e
}
const show = (...what) => { page.replaceChildren(...what.filter(Boolean)); page.scrollTop = 0 }
const apple = /iPhone|iPad/.test(navigator.userAgent) || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1
const installed = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true

let accounts = [], sessions = [], name = "", install = null
const mine = () => accounts.flatMap(a => a.models.map(id => modelOf(a.provider, id).title)).join(", ")
const linkOf = s => sessions.find(x => x.shared === s || x.own === s)
const saveSessions = () => Kept.put("sessions", sessions = sessions.slice(0, 20))

// ---- being in a session ---------------------------------------------------------------------------------------------

/** Our place in a session: whether we are connected, and the work done here with our own keys. A phone stops both soon after another app
 *  is opened, so the host is ready for us to go quiet at any time, and we pick up again when the app is back. */
const work = {
  host: null, lender: null, over: null, lock: null, left: null,

  start(host) {
    this.stop()
    this.host = host
    const over = this.over = new AbortController(), say = text => { if (!over.signal.aborted) $("status").textContent = text }
    say("Connecting...")
    this.watch(host, over.signal, say)
    push()
    if (!accounts.length) return
    const l = this.lender = new Lender(host, accounts, say)
    Promise.race([this.left, new Promise(done => setTimeout(done, 3000))]).then(() => l.run()).catch(e => {  // not before the host knows that the last one left
      this.lender = this.lender === l ? null : this.lender
      this.awake()
      say(e instanceof Refused ? "Connected. The host's agents work for you: " + e.message : "Your models stopped: " + e.message)
    })
    this.awake()
  },

  stop() {
    this.over?.abort()
    if (this.lender) { this.lender.stop(); this.left = this.lender.leave() }
    this.host = this.lender = this.over = null
    this.awake()
  },

  /** With the screen off nothing here goes on, so it stays on while our models are in use. */
  async awake() {
    if (!this.lender) { this.lock?.release().catch(() => {}); this.lock = null; return }
    if (document.hidden || this.lock && !this.lock.released) return
    try {
      this.lock = await navigator.wakeLock?.request("screen")
      if (!this.lender) this.awake()
    } catch { /* low battery */ }
  },

  async watch(host, over, say) {
    let state = ""
    while (!over.aborted) {
      try {
        const d = await host.call("/api/state?since=1000000000", null, over), s = linkOf(host.url)
        if (over.aborted) return
        if (s && s.host !== d.host) { s.host = d.host; saveSessions() }
        if (state !== "in" && !this.lender) say(`Connected to ${d.host}'s session`)
        state = "in"
        if (d.version) missed(host)
      } catch (e) {
        if (over.aborted) return
        if (e instanceof Refused) {
          const s = linkOf(host.url)
          if (s) { s.own = ""; saveSessions() }
          this.stop()
          return sorry("You are out of the session", e.message)
        }
        if (state !== "lost" && !this.lender) say("Reconnecting...")
        state = "lost"
      }
      await new Promise(done => setTimeout(done, 5000))
    }
  },
}
addEventListener("visibilitychange", () => work.awake())
addEventListener("pagehide", e => { if (!e.persisted) work.lender?.leave() })

/** Lets the host reach this phone while the app is closed. */
let ask = false  // whether there is something to ask about notifications
const asking = () => { $("notify").hidden = !ask || history.state?.at !== "session" }
async function push(asked = false) {
  const host = work.host, reg = await navigator.serviceWorker?.ready
  if (!host || !reg?.pushManager || !("Notification" in window)) return
  if (asked) await Notification.requestPermission()
  ask = Notification.permission === "default"
  asking()
  if (Notification.permission !== "granted") return
  try {
    const { key } = await host.call("/api/push", { address: "" })
    const raw = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0))
    let have = await reg.pushManager.getSubscription()
    const old = have?.options.applicationServerKey
    if (have && !(old && new Uint8Array(old).every((x, i) => x === raw[i]))) { await have.unsubscribe(); have = null }  // each session has its own key
    have ||= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: raw })
    if (work.host === host) await host.call("/api/push", { address: have.endpoint })
  } catch (e) {
        if (asked) $("status").textContent = "Notifications don't work here: " + e.message
  }
}
$("notify").onclick = () => push(true)

// ---- screens --------------------------------------------------------------------------------------------------------

const screens = { home, keys, key: one, join, session }
/** Every screen is a step in the browser's history, so its Back works, and after a reload we are where we were. */
function go(to, how = "push") {
  history[how + "State"](to, "")
  draw()
}
function draw() {
  const at = history.state?.at in screens ? history.state : { at: "home" }, inside = at.at === "session"
  $("bar").hidden = at.at === "home"
  $("session").hidden = !inside
  page.hidden = inside
  $("tokeys").hidden = !inside
  $("status").hidden = !inside
  asking()
  if (at.at === "home") leave()
  screens[at.at](at)
}
function leave() {
  work.stop()
  $("session").replaceChildren()
  Kept.get("at").then(at => {
    if (!at) return
    new Host(`${at.base}/#${at.token}`).call("/api/push", { address: "" }).catch(() => {})  // no more notifications
    return Kept.put("at", null)
  }).catch(() => {})
}
addEventListener("popstate", draw)
$("back").onclick = () => history.state?.deep ? history.back() : go({ at: "home" }, "replace")
$("tokeys").onclick = () => go({ at: "keys", deep: true })

function home() {
  const link = field("Session link", { type: "url", enterKeyHint: "go", onkeydown: e => { if (e.key === "Enter") open(link.value) } }), wrong = p("", "bad")
  wrong.hidden = true
  wrong.setAttribute("role", "alert")
  home.say = text => { wrong.textContent = text; wrong.hidden = !text }
  show(el("div", {}, el("img", { src: "icon-192.png", alt: "" })),
    el("h1", { textContent: "AgentOS" }), p("Take part in a session from your phone. Ask whoever runs it to press Share, then From anywhere, and send you the link."),
    link, wrong, button("Open session", () => open(link.value), "go"),
    navigator.clipboard?.readText && button("Paste the link", async () => { try { link.value = await navigator.clipboard.readText(); open(link.value) } catch { link.focus() } }),
    sessions.length && el("h2", { textContent: "Your sessions" }),
    ...sessions.map(s => {
      const title = s.host ? s.host + "'s session" : s.shared.replace(/^https?:\/\/|\/?#.*/g, "")
      return el("div", { className: "row" }, button(title, () => open(s.shared)),
        el("button", { className: "x", textContent: "✕", ariaLabel: `Remove ${title} from the list`, onclick: () => { sessions = sessions.filter(x => x !== s); saveSessions(); home() } }))
    }),
    el("h2", { textContent: "Your own models" }),
    p(accounts.length ? `What you ask for is done with ${mine()}, while the app is on your screen.`
      : "With an API key from OpenAI, Google, Anthropic, xAI or another service, its models work for you from this phone. Without one, the host's agents do what you ask for."),
    button(accounts.length ? "Change API keys or models" : "Add an API key", () => go({ at: "keys", deep: true })),
    !installed && (install || apple) && el("h2", { textContent: "On your home screen" }),
    !installed && install && button("Install the app", async () => { install.prompt(); await install.userChoice; install = null; home() }),
    !installed && apple && p("In Safari, press Share, then Add to Home Screen. Notifications only work there, and Safari may forget keys and sessions it hasn't seen for a week. The app on your home screen starts empty, so add your keys and the link there."))
}

function open(text) {
  let host
  try { host = new Host(text) } catch (e) { return home.say?.(e.message) }
  const s = linkOf(host.url)
  if (!s?.own) return go({ at: "join", link: host.url, deep: true })
  sessions = [s, ...sessions.filter(x => x !== s)]
  saveSessions()
  go({ at: "session", link: s.own, deep: true })
}

/** Always asked for a new session: whoever runs it can give work to our models, so a link alone shouldn't be enough. */
function join({ link }) {
  const host = new Host(link), who = field("Your name", { value: name, maxLength: 40, autocomplete: "name", enterKeyHint: "go" }), wrong = p("", "bad"), into = el("div", {})
  wrong.setAttribute("role", "alert")
  const enter = button("Join", async () => {
    enter.disabled = true
    wrong.textContent = ""
    into.replaceChildren()
    try {
      name = who.value.trim().replace(/\s+/g, " ").slice(0, 40)
      await Kept.put("name", name)
      const d = await host.call("/api/join", { name: name || "A teammate" }), own = `${host.base}/#${d.token}`, s = linkOf(link) || { shared: link, host: "" }
      s.own = own
      sessions = [s, ...sessions.filter(x => x !== s)]
      await saveSessions()
      if (history.state?.at === "join") go({ at: "session", link: own, deep: true }, "replace")
    } catch (e) {
      if (e instanceof Refused) wrong.textContent = e.message
      else into.replaceChildren(...unreachable(host))
    }
    enter.disabled = false
  }, "go")
  who.onkeydown = e => { if (e.key === "Enter") enter.click() }
  show(el("h1", { textContent: "Join the session" }), p(`It runs on ${host.base.replace(/^https?:\/\//, "")}. Only join if you know who sent you the link.` + (accounts.length ? `\n\nWork from this session is then done with ${mine()}, on your account.` : "")),
    who, enter, wrong, into)
  who.focus()
}

const unreachable = host => host.wifi ? [
  p("The session can't be reached. On Wi-Fi the host's computer protects the connection with its own certificate, which your browser has to accept first: open the page below, accept the warning, then come back and try again. Some browsers don't allow it. A link that works From anywhere always does.", "bad"),
  el("a", { className: "wide", href: host.base + "/", target: "_blank", rel: "noopener", textContent: "Open the host's page" })]
  : [p("The host can't be reached. If they stopped sharing, ask for a new link: each time they share, it's another one.", "bad")]

function session({ link }) {
  $("page").replaceChildren()
  if (work.host?.url === link && $("session").firstChild) return  // back from the keys
  const host = new Host(link)
  Kept.put("at", { base: host.base, token: host.token }).catch(() => {})
  $("session").replaceChildren(view(host))
  work.start(host)
}

/** The session's own page. `tries`: how often it may be loaded again. */
function view(host, tries = 6, wait = 10_000) {
  const frame = el("iframe", { src: host.url, title: "The session", allow: "clipboard-write; local-network-access", tries, wait, since: Date.now(), loads: 0, said: 0, onload() { this.loads++; this.since = Date.now() } })
  // It can't take us elsewhere. Links in it open in a new tab.
  frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox")
  return frame
}

/** The host answers. Has its page come, too? It says so itself. If it got lost on the way, because the phone was just changing to another network, the browser shows
 *  a page of its own there or nothing at all, and an app on the home screen has no button to load it again. */
function missed(host) {
  const f = $("session").firstChild
  if (f?.tries && f.said < Math.max(f.loads, 1) && Date.now() - f.since > (f.loads ? 2000 : f.wait)) f.replaceWith(view(host, f.tries - 1, f.wait * 2))
}
addEventListener("message", e => {
  const f = $("session").firstChild
  if (!work.host || e.origin !== work.host.base || e.source !== f?.contentWindow) return
  if (e.data === "here") f.said++
  if (e.data === "keys" && history.state?.at === "session") go({ at: "keys", deep: true })
})

function sorry(title, why) {
  if (history.state?.at !== "session") return
  history.replaceState({ at: "home" }, "")
  draw()
  home.say(`${title}. ${why}`)
}

/** Where API keys are entered: first who it is with, then the key and the models. */
function keys() {
  show(el("h1", { textContent: "Your own models" }),
    p("What you ask for in a session is then done from this phone, on your account with the services you add. If a teammate or the host doesn't have one of these models, theirs is done with it too.\n\n"
      + "Keys stay on this phone, encrypted. Each is only sent to its own service, never to the host.\n\nYour models only work while the app is on your screen. The host's agents take over when you leave.\n\n"
      + "A Claude or ChatGPT subscription can't be used here. For that, open the session's link in your browser and press Connect my agents."),
    accounts.length && el("h2", { textContent: "In use" }),
    ...accounts.map(a => button(`${titleOf(a)}: ${a.models.map(id => modelOf(a.provider, id).title).join(", ")}`, () => go({ at: "key", provider: a.provider, base: a.base, deep: true }))),
    el("h2", { textContent: accounts.length ? "Add another" : "Add a key from" }),
    ...PROVIDERS.filter(x => x.id === "other" || !accounts.some(a => a.provider === x.id)).map(x => button(x.title, () => go({ at: "key", provider: x.id, base: "", deep: true }))))
}

function one({ provider: id, base }) {
  const from = provider(id), have = accounts.find(a => a.provider === id && a.base === base), other = from.id === "other"
  const address = other && !have && field("Address (https://...)", { type: "url" })
  const key = field(have ? "Saved. Enter another one to replace it" : from.hint ? `API key (${from.hint})` : "API key", { type: "password" })
  const wrong = p("", "bad"), into = el("div", { className: "in" })
  wrong.setAttribute("role", "alert")
  const next = button("Continue", async () => {
    const typed = key.value.trim(), at = address ? address.value.trim().replace(/\/chat\/completions\/?$|\/+$/g, "") : have?.base ?? from.base
    wrong.textContent = ""
    if (!typed && !have) return wrong.textContent = "Enter your API key first."
    if (!/^https:\/\/[^/\s]+\S*$/.test(at)) return wrong.textContent = "The address has to start with https://"  // the key must not go over the network in the open
    if (/[^\x21-\x7e]/.test(typed)) return wrong.textContent = "That key has a character in it that keys don't have. Copy it again."
    const a = account(from.id, at, typed || have.key)
    into.replaceChildren()
    next.disabled = true
    next.textContent = "Checking the key..."
    try {
      choose(into, a, await models(a), have)
    } catch (e) {
      wrong.textContent = !(e instanceof Failed) ? "The key couldn't be checked. Look at the internet connection and try again." + (other ? " Some services don't answer web pages at all, and those can't be used here." : "")
        : e.kind === "auth" ? "That key doesn't work. Check that you copied all of it.\n\n" + e.message : e.message
    }
    next.disabled = false
    next.textContent = "Continue"
  }, "go")
  show(el("h1", { textContent: have ? titleOf(have) : from.title }),
    p(other ? "Any service with an API like OpenAI's works (Chat Completions, with tools), if it answers web pages. Its documentation gives the address, which often ends in /v1."
      : `You can make a key at ${from.site}. It is only sent to ${from.base.replace(/^https:\/\/|\/.*/g, "")}.`),
    address, key, next, wrong, into,
    have && button("Remove this key from the phone", async () => {
      accounts = accounts.filter(a => a !== have)
      await saved()
    }, "bad"))
  if (have) next.click()
}

/** The models of a key that works. */
function choose(into, a, all, before) {
  const on = new Set(before?.models), known = KNOWN[a.provider]
  if (!on.size && known && all[0] === known[0].id) on.add(all[0])
  const list = el("div"), wrong = p("", "bad")
  const find = (all.length > 8 || !all.length) && field(all.length ? `Search ${all.length} models` : "Name of the model", { oninput: () => fill() })
  const fill = () => {
    const text = find ? find.value.trim() : "", low = text.toLowerCase()
    const fit = all.filter(id => !on.has(id) && (id + modelOf(a.provider, id).title).toLowerCase().includes(low))
    const some = [...on, ...all.length || !text || on.has(text) ? fit.slice(0, 30) : [text]]  // if the service doesn't say what it has, what was typed
    list.replaceChildren(...some.map(id => {
      const m = modelOf(a.provider, id), box = el("input", { type: "checkbox", checked: on.has(id), onchange: () => box.checked ? on.add(id) : on.delete(id) })
      return el("label", { className: "pick" }, box, el("span", { textContent: m.title === m.id ? m.id : `${m.title}: ${m.about}` }))
    }), ...fit.length > 30 ? [p(`And ${fit.length - 30} more. Search to find them.`, "small")] : [])
  }
  fill()
  into.replaceChildren(el("h2", { textContent: "Models to use" }), ...find ? [find] : [], list, wrong, button("Save", async () => {
    if (!on.size) return wrong.textContent = "Choose at least one model."
    const now = { ...a, models: [...on] }, at = accounts.findIndex(x => x.provider === a.provider && x.base === a.base)
    if (at < 0) accounts.push(now); else accounts[at] = now
    try { await saved() } catch (e) { wrong.textContent = "This browser didn't keep it. A private window doesn't. " + e.message }
  }, "go"))
}

async function saved() {
  await Kept.put("accounts", accounts)
  navigator.storage?.persist?.()
  if (work.host) work.start(work.host)
  history.back()
}

// ---- start ----------------------------------------------------------------------------------------------------------

addEventListener("beforeinstallprompt", e => { e.preventDefault(); install = e; if ((history.state?.at || "home") === "home") home() })
navigator.serviceWorker?.register("sw.js").catch(() => {})
const arrive = () => {  // from the session's page or another app, with a link
  const text = decodeURIComponent(location.hash.slice(1))
  if (!text) return draw()
  history.replaceState({ at: "home" }, "", location.pathname)  // it's a secret, so it doesn't stay in the address
  draw()
  open(text)
}
if (self === top) {  // nobody else shows this page inside theirs
  try {
    accounts = await Kept.get("accounts") || []
    sessions = await Kept.get("sessions") || []
    name = await Kept.get("name") || ""
  } catch (e) {
    page.append(p("This browser doesn't let the app keep anything, so your keys and sessions are gone when you close it. " + e.message, "bad"))
  }
  addEventListener("hashchange", arrive)
  arrive()
}
