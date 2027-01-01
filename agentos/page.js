/* AgentOS puts this into the pages of a product while it shows them in its window. It tells the window what is where, and loads the page again when there
   is a new version. It draws nothing and changes nothing in the page, and it isn't part of the project. */
(() => {
  const tag = document.currentScript, own = tag?.dataset.own || "", near = (tag?.dataset.near || "").split(",").filter(Boolean); let n = +tag?.dataset.n || 0
  tag?.remove()  // before anything else looks at the page
  if (window.__agentos) return
  Object.defineProperty(window, "__agentos", { value: Object.freeze({ map: () => map(), over: () => over() }) })
  const quietly = f => (...a) => { try { return f(...a) } catch { } }
  const inside = parent !== window && !!own && (!location.ancestorOrigins || location.ancestorOrigins[0] === own)
  const tell = quietly((kind, more) => { if (inside) parent.postMessage({ agentos: kind, n, ...more }, own) })

  /* ---- other parts of the same product, at ports of their own. They expect questions from its real address, not from ours. The first port is the page's ---- */
  const LOCAL = /^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])$/
  const through = u => { try { const a = new URL(u, document.baseURI); if (LOCAL.test(a.hostname) && near.includes(a.port)) return `${/^ws/.test(a.protocol) ? "ws" : "http"}://${location.host}${a.port === near[0] ? "" : `/__agentos/to/${a.port}`}${a.pathname}${a.search}` } catch { } return u }
  if (near.length) {
    const was = window.fetch, open = XMLHttpRequest.prototype.open
    window.fetch = function (what, how) {
      if (typeof what === "string" || what instanceof URL) what = through(what); else if (what instanceof Request && through(what.url) !== what.url) what = new Request(through(what.url), what)
      return was.call(this === undefined ? window : this, what, how)
    }
    XMLHttpRequest.prototype.open = function (how, where, ...more) { return open.call(this, how, through(where), ...more) }
    for (const k of ["WebSocket", "EventSource"]) if (window[k]) window[k] = new Proxy(window[k], { construct: (T, [where, ...more], New) => Reflect.construct(T, [through(where), ...more], New) })
  }

  /** Tools that put changed files into the page by themselves keep a line open for it. */
  const lines = []
  for (const k of ["WebSocket", "EventSource"]) if (window[k]) window[k] = new Proxy(window[k], { construct: (T, a, New) => { const l = Reflect.construct(T, a, New === window[k] ? T : New); try { const u = new URL(l.url); if (u.host === location.host && !u.pathname.startsWith("/__agentos/")) lines.push(l) } catch { } return l } })

  /* ---- what is going on ---- */
  const errors = []; let used = 0, stuck = ""
  const wrong = quietly(text => { text = String(text || "").split("\n")[0].slice(0, 300); if (text && errors.length < 30 && !errors.includes(text)) { errors.push(text); tell("wrong", { errors, stuck }) } })
  /** What the tools that build it have put over the page, because it doesn't work. */
  const over = quietly(() => {
    const all = (r, ...s) => s.map(s => r?.querySelector(s)?.textContent || "").join(" ").replace(/\s+/g, " ").trim(), tool = k => document.querySelector(k)?.shadowRoot
    return (all(tool("vite-error-overlay"), ".message-body", ".file") || all(tool("nextjs-portal")?.querySelector("[data-nextjs-dialog]"), "#nextjs__container_errors_desc") || all(document.getElementById("webpack-dev-server-client-overlay")?.contentDocument, "body"))
      .replace(/^Transform failed with \d+ errors?:\s*/, "").replace(/^\[[A-Z_]+\]\s*/, "").replace(/\s*\u256d\u2500+\[\s*(.+?)\s*\].*/, " ($1)").replace(/[\u2500-\u257f]+/g, " ").slice(0, 300)
  })
  const check = quietly(() => { const now = over() || ""; if (now !== stuck) { stuck = now; if (!now) errors.length = 0; tell("wrong", { errors, stuck }) } })
  addEventListener("error", quietly(e => { const at = e.target; wrong(at && at !== window && at.nodeType ? `${at.localName} can't load ${at.currentSrc || at.src || at.href || ""}` : e.message) }), true)
  addEventListener("unhandledrejection", quietly(e => wrong(e.reason?.message || e.reason)))
  const where = quietly(() => tell("at", { path: location.pathname + location.search + location.hash, title: document.title, errors, stuck }))
  for (const k of ["pushState", "replaceState"]) { const was = history[k]; history[k] = function (...a) { const r = was.apply(this, a); setTimeout(where, 50); return r } }
  for (const k of ["popstate", "hashchange", "load", "pageshow"]) addEventListener(k, () => setTimeout(where, 0))
  addEventListener("DOMContentLoaded", where)
  for (const k of ["pointerdown", "keydown", "input"]) addEventListener(k, () => { used = Date.now() }, { capture: true, passive: true })

  /* ---- what is there ---- */
  const KINDS = { a: "link", button: "button", img: "picture", picture: "picture", video: "video", canvas: "drawing", svg: "icon", input: "field", textarea: "field", select: "choice", label: "label", nav: "menu", header: "header", footer: "footer", form: "form",
    ul: "list", ol: "list", li: "entry", table: "table", tr: "row", td: "cell", th: "cell", h1: "heading", h2: "heading", h3: "heading", h4: "heading", p: "text", span: "text", b: "text", strong: "text", em: "text", i: "text", dialog: "window", body: "page", html: "page" }
  const ROLES = { button: "button", link: "link", checkbox: "checkbox", switch: "switch", tab: "tab", menuitem: "menu entry", dialog: "window", img: "picture", slider: "slider", navigation: "menu", alert: "message" }
  const short = (s, most) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > most ? s.slice(0, most - 1) + "…" : s }
  const words = e => short(e.getAttribute("aria-label") || e.alt || (/^(submit|button|reset)$/.test(e.type) && e.localName === "input" ? e.value : "") || e.placeholder || e.innerText || e.title || (e.labels?.[0]?.innerText) || "", 80)
  const kind = e => ROLES[e.getAttribute("role")] || (e.localName === "input" && /^(checkbox|radio)$/.test(e.type) ? "checkbox" : e.localName === "input" && /^(submit|button)$/.test(e.type) ? "button" : KINDS[e.localName] || (words(e) && !e.children.length ? "text" : "area"))
  const only = s => { try { return document.querySelectorAll(s).length === 1 } catch { return false } }
  /** A selector that finds it again. Ids that frameworks make up change each time. */
  const selector = e => {
    const parts = []
    for (; e && e.nodeType === 1 && e !== document.documentElement; e = e.parentElement) {
      const id = e.id && !/^\d|[:«»]|^(radix|headlessui|react-aria|mui)-|\d{4,}/.test(e.id) && `#${CSS.escape(e.id)}`, test = e.getAttribute("data-testid") && `[data-testid=${JSON.stringify(e.getAttribute("data-testid"))}]`
      const sure = [id, test].find(s => s && only(s)); if (sure) { parts.unshift(sure); break }
      const same = e.parentElement ? [...e.parentElement.children].filter(x => x.localName === e.localName) : []
      parts.unshift(CSS.escape(e.localName) + (same.length > 1 ? `:nth-of-type(${same.indexOf(e) + 1})` : ""))
    }
    return parts.join(" > ")
  }
  /** Which component of the source it comes from, if the framework says so while developing. */
  const source = quietly(e => {
    const names = []; let file = ""
    for (let x = e; x && x.nodeType === 1 && !file && !names.length; x = x.parentElement) {
      const vue = x.__vueParentComponent?.type || x.__vue__?.$options, k = Object.keys(x).find(k => k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")), f = k && x[k]
      file = x.getAttribute("data-astro-source-file") || x.__svelte_meta?.loc?.file && `${x.__svelte_meta.loc.file}:${x.__svelte_meta.loc.line}` || vue?.__file || (f?._debugSource ? `${f._debugSource.fileName}:${f._debugSource.lineNumber}` : written(f?._debugStack?.stack)) || ""
      if (vue?.__name || vue?.name) names.push(vue.__name || vue.name)
      for (let o = f?._debugOwner, i = 0; o && i < 20 && names.length < 3; o = o._debugOwner || o.owner, i++) { const t = o.type, name = typeof t === "function" ? t.displayName || t.name : t?.render?.name || t?.type?.name || o.name; if (name && !names.includes(name)) names.push(name) }
    }
    return { file: short(file, 300), component: names.join(" in ") }
  })
  /** The file of the project that is named first in there. Its lines are those of what was made from it, so they say nothing. */
  const written = stack => {
    for (const l of String(stack || "").split("\n").slice(0, 15)) { const u = /(?:\(|@|\bat )((?:https?|webpack-internal):\/\/.+?)(?::\d+){1,2}\)?\s*$/.exec(l)?.[1]; if (u && !/node_modules|\/@|\/_next\/|\/\.\w/.test(u)) return u.replace(/^webpack-internal:\/\/.*?\/\.\//, "").replace(/^\w+:\/\/[^/]*\//, "").replace(/[?#].*/, "") }
    return ""
  }
  const markup = e => { const c = e.cloneNode(true); for (const x of c.querySelectorAll("script, style")) x.remove(); let s = c.outerHTML; if (s.length > 900) { for (const x of c.children) if (x.innerHTML.length > 60) x.innerHTML = "…"; s = c.outerHTML } return short(s, 900) }
  const box = e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round) }
  const looks = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect(); return `${Math.round(r.width)}×${Math.round(r.height)} px, text ${s.fontSize}/${s.lineHeight} ${short(s.fontFamily, 40)} weight ${s.fontWeight}, colour ${s.color}${/, 0\)$|transparent/.test(s.backgroundColor) ? "" : `, background ${s.backgroundColor}`}` }
  const at = (x, y) => { let e = document.elementFromPoint(x, y); while (e?.shadowRoot) { const i = e.shadowRoot.elementFromPoint(x, y); if (!i || i === e) break; e = i } return e?.ownerSVGElement || e }
  const about = (e, all) => ({ box: box(e), kind: kind(e), words: words(e), more: e !== document.body && !!e.parentElement,
    ...all && { selector: selector(e), html: markup(e), looks: looks(e), ...source(e), page: location.pathname + location.search + location.hash, title: document.title, view: [innerWidth, innerHeight] } })

  /** Everything that can be seen and pointed at, for someone who only has a picture of the page. What is on top comes last. */
  const map = () => {
    const all = []
    for (const e of document.body?.querySelectorAll("*") || []) {
      if (all.length >= 500 || /^(script|style|br|source|track|path|g|defs|use|option)$/.test(e.localName) || e.ownerSVGElement) continue
      const r = e.getBoundingClientRect(); if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth || getComputedStyle(e).visibility === "hidden") continue
      if (e.parentElement && e.parentElement !== document.body && e.parentElement.children.length === 1 && Math.abs(e.parentElement.getBoundingClientRect().width - r.width) < 2 && Math.abs(e.parentElement.getBoundingClientRect().height - r.height) < 2) all.pop()
      all.push({ ...about(e, true), html: markup(e).slice(0, 400) })
    }
    return all
  }

  /* ---- pointing at it ---- */
  let chosen = null, pins = [], drawn = ""
  const found = p => { let e = null; try { e = document.querySelector(p.selector) } catch { } return e && e.getClientRects().length ? e : null }
  const marks = quietly(force => {
    const now = pins.filter(p => p.page === location.pathname).map(p => { const e = found(p); return e && [p.n, ...box(e)] }).filter(Boolean), says = JSON.stringify(now)
    if (force || says !== drawn) { drawn = says; tell("marks", { marks: now }) }
  })
  const held = quietly(() => chosen?.isConnected && tell("held", { box: box(chosen) }))
  let soon = 0; addEventListener("scroll", () => { soon ||= requestAnimationFrame(() => { soon = 0; marks(); held() }) }, { capture: true, passive: true })
  addEventListener("resize", () => { marks(); held() })
  setInterval(() => { if (!document.hidden) { if (pins.length) marks(); if (chosen) held(); check() } }, 300)

  /* ---- a new version ---- */
  const typing = () => [...document.querySelectorAll("input, textarea")].some(e => e.getClientRects().length && !/^(hidden|submit|button|checkbox|radio|range|color)$/.test(e.type) && e.value !== e.defaultValue && e.value)
  const again = async () => {
    tell("going")
    try { for (const r of await navigator.serviceWorker?.getRegistrations() || []) await r.unregister(); for (const k of await window.caches?.keys() || []) await caches.delete(k) } catch { }  // what they keep is of the version before
    location.reload()
  }
  const restyle = quietly(() => { for (const l of document.querySelectorAll('link[rel~="stylesheet"][href]')) { const u = new URL(l.href); if (u.origin !== location.origin) continue; u.searchParams.set("agentos", n); const next = l.cloneNode(); next.href = u.href; next.onload = next.onerror = () => l.remove(); l.after(next) } })
  /** `now` is for when someone asked for it. Otherwise whoever is in the middle of something isn't interrupted. `hot`: what serves the page has put it in already. */
  const fresh = (to, style, now, hot) => {
    if (to <= n && !now) return
    if (hot && !now && lines.some(l => l.readyState === 1)) { n = to; if (!stuck) errors.length = 0; where(); return tell("fresh") }
    if (style && to === n + 1 && !now) { n = to; restyle(); return tell("fresh") }
    if (!now && (Date.now() - used < 20000 || chosen || typing())) return tell("newer", { to })
    n = to; again()
  }

  addEventListener("message", quietly(e => {
    const d = e.data; if (e.source !== parent || !inside || e.origin !== own || !d?.agentos) return
    if (d.agentos === "hello") { where(); marks(true) }
    else if (d.agentos === "over") { const x = at(d.x, d.y); tell("over", { what: x ? about(x) : null }) }
    else if (d.agentos === "choose") {
      if (d.wider) chosen = chosen?.parentElement || chosen
      else if (d.to) { const [x, y, w, h] = d.to; chosen = at(x + w / 2, y + h / 2); while (chosen?.parentElement && chosen !== document.body) { const r = chosen.getBoundingClientRect(); if (r.x <= x + 4 && r.y <= y + 4 && r.right >= x + w - 4 && r.bottom >= y + h - 4) break; chosen = chosen.parentElement } }
      else if (d.selector) { const x = found(d); if (!x) return; chosen = x }
      else chosen = at(d.x, d.y)
      if (chosen === document.documentElement) chosen = document.body
      tell("chosen", { what: chosen ? about(chosen, true) : null })
    }
    else if (d.agentos === "done") chosen = null
    else if (d.agentos === "scroll") { let x = at(d.x, d.y); while (x && x !== document.body && !(x.scrollHeight > x.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(x).overflowY))) x = x.parentElement; (x && x !== document.body ? x : document.scrollingElement || document.body).scrollBy(d.dx, d.dy) }
    else if (d.agentos === "pins") { pins = d.pins; marks(true) }
    else if (d.agentos === "find") { const x = found(d); x?.scrollIntoView({ block: "center", behavior: "instant" }); marks(true) }
    else if (d.agentos === "version") fresh(d.n, d.style, d.now, d.hot)
    else if (d.agentos === "go") { if (d.by) history.go(d.by); else if (d.path) { tell("going"); location.assign(d.path) } else again() }
  }))
  tell("here"); if (document.readyState !== "loading") where()

  /* In a tab of its own there is no window around it that says when there is something new. */
  if (parent === window) setInterval(async () => {
    if (document.hidden) return
    try { const d = await (await fetch("/__agentos/now")).json(); if (d.ready && d.n !== n) { if (d.n < n) n = -1; fresh(d.n, d.style, false, d.hot) } } catch { }
  }, 2000)
})()
