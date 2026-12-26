// What the app remembers: API keys and session links. Both are secrets, so they are encrypted with a key that the browser keeps and won't
// give out, not even to us. The page and sw.js both use this.
self.Kept = (() => {
  const done = r => new Promise((yes, no) => { r.onsuccess = () => yes(r.result); r.onerror = () => no(r.error) })
  let opened
  const db = () => opened ||= (() => {
    const r = indexedDB.open("agentos", 1)
    r.onupgradeneeded = () => r.result.createObjectStore("kept")
    return done(r).catch(e => { opened = null; throw e })
  })()
  const read = async name => done((await db()).transaction("kept").objectStore("kept").get(name))
  const write = async (name, value, how = "put") => {
    const t = (await db()).transaction("kept", "readwrite")
    t.objectStore("kept")[how](value, name)
    return new Promise((yes, no) => { t.oncomplete = () => yes(); t.onerror = t.onabort = () => no(t.error) })
  }
  const secret = async () => {
    const have = await read("secret")
    if (have) return have
    const made = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"])
    await write("secret", made, "add").catch(() => {})  // another tab was first
    return read("secret")
  }
  return {
    async get(name) {
      const d = await read(name)
      return d ? JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: d.iv }, await secret(), d.data))) : null
    },
    async put(name, value) {
      const iv = crypto.getRandomValues(new Uint8Array(12))
      await write(name, { iv, data: await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await secret(), new TextEncoder().encode(JSON.stringify(value))) })
    },
  }
})()
