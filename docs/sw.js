// Runs without the page: keeps the app opening on a bad connection, takes links shared to it, and shows notifications.
const FILES = ["./", "style.css", "app.js", "work.js", "store.js", "manifest.webmanifest", "icon-192.png"]
importScripts("store.js")

addEventListener("install", e => e.waitUntil(caches.open("app").then(c => c.addAll(FILES)).then(() => skipWaiting())))
addEventListener("activate", e => e.waitUntil(clients.claim()))

addEventListener("fetch", e => {
  const url = new URL(e.request.url), home = new URL("./", location.href)
  if (url.origin !== home.origin || !url.pathname.startsWith(home.pathname)) return
  if (e.request.method === "POST" && url.pathname.endsWith("/shared")) {  // the link is a secret, so it never leaves the phone here
    return e.respondWith(e.request.formData().then(d => Response.redirect(home + "#" + encodeURIComponent(["title", "text", "url"].map(f => d.get(f) || "").join(" ")), 303)))
  }
  if (e.request.method !== "GET") return
  e.respondWith((async () => {  // the newest there is, or else what we had
    const all = await caches.open("app"), what = e.request.mode === "navigate" ? home.href : e.request
    try {
      const r = await fetch(what, { cache: "no-cache", signal: AbortSignal.timeout(6000) })
      if (r.ok) all.put(what, r.clone())
      return r
    } catch (wrong) {
      const had = await all.match(what)
      if (had) return had
      throw wrong
    }
  })())
})

/** The message itself is empty. We ask the host what there is to say, so nobody in between knows. */
addEventListener("push", e => e.waitUntil((async () => {
  const at = await Kept.get("at"), open = await clients.matchAll({ type: "window" })
  if (open.some(c => c.visibilityState === "visible")) return
  let news = { title: "AgentOS", text: "Something happened in your session." }
  if (at) try {
    const r = await fetch(at.base + "/api/news", { headers: { "X-Token": at.token }, cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(15_000) })
    if (r.status === 403) news = { title: "You are out of the session", text: "The host ended your access." }
    else if (r.ok) news = { ...news, ...await r.json() }
  } catch { /* they may be offline by now */ }
  await registration.showNotification(news.title, { body: news.text, icon: "icon-192.png", tag: "news", renotify: true })
})()))

addEventListener("notificationclick", e => {
  e.notification.close()
  e.waitUntil((async () => {
    const [open] = await clients.matchAll({ type: "window" }), at = await Kept.get("at")
    if (open) return open.focus()
    return clients.openWindow("./" + (at ? "#" + encodeURIComponent(`${at.base}/#${at.token}`) : ""))
  })())
})
