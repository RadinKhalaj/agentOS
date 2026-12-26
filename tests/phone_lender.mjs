// Runs the phone app's worker without a screen: link, provider, API address, key, models. In Node, or with AGENTOS_BROWSER=chromium or webkit
// in a real browser, from an address of its own like the real one. With only "check", asks every service what it says to a wrong key; with "headers" and an address, what it lets browsers do.
import { createServer } from "node:http"
import { createRequire } from "node:module"
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"

const args = process.argv.slice(2), browser = process.env.AGENTOS_BROWSER

async function go(work, args, say) {
  const { settings, PROVIDERS, KNOWN, modelOf, account, models, Host, Lender, Refused, Failed } = work
  settings.slow = 0.01
  if (args[0] === "check") {
    for (const p of PROVIDERS.filter(p => p.base)) {
      try {
        say(`${p.id} took it: ${await models(account(p.id, "", "sk-wrong"))}`)
      } catch (e) {
        say(`${p.id} ${e.kind || "NOT FROM A BROWSER"}: ${e.message}`)
      }
      const id = KNOWN[p.id]?.[0].id || "some-model", job = { id: "1", agent: modelOf(p.id, id).name, prompt: "Hi", files: [], readonly: true, timeout: 30 }  // and to work, which is another request
      await new Lender({ call: async (path, d) => { if (d.result) say(`${p.id} work ${d.result.kind}: ${d.result.error}`); return {} } }, [account(p.id, "", "sk-wrong", [id])], () => {}).work(job)
    }
    return
  }
  const [link, from, base, key, ids] = args, mine = account(from, base, key, ids.split(","))
  try {
    say("MODELS " + (await models(mine)).join(","))
    await new Lender(new Host(link), [mine], say).run()
  } catch (e) {
    say((e instanceof Refused || e instanceof Failed ? "REFUSED " : "IO ") + e.message)
  }
}

const say = text => process.stdout.write(text + "\n")
if (args[0] === "headers") {  // what a service lets a browser do: address, key
  const show = async (method, headers, body) => {
    const r = await fetch(args[1], { method, headers: { Origin: "https://example.com", ...headers }, body })
    say(`${method} ${r.status} ${JSON.stringify([...r.headers].filter(([k]) => k.startsWith("access-control")))} ${(await r.text()).slice(0, 200).replace(/\s+/g, " ")}`)
  }
  await show("OPTIONS", { "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type" })
  await show("POST", { "Content-Type": "application/json", ...args[2] && { Authorization: "Bearer " + args[2] } }, "{}")
  process.exit(0)
}
if (!browser) {
  await go(await import("../docs/work.js"), args, say)
} else {
  const { [browser]: engine } = createRequire(import.meta.url)("playwright")
  const app = createServer((q, r) => {
    const js = q.url === "/work.js"
    r.writeHead(200, { "Content-Type": js ? "text/javascript" : "text/html" }).end(js ? readFileSync(fileURLToPath(new URL("../docs/work.js", import.meta.url))) : "<!doctype html>")
  })
  await new Promise(up => app.listen(Number(new URL(process.env.AGENTOS_APP).port), "127.0.0.1", up))
  const running = await engine.launch(), page = await (await running.newContext({ ignoreHTTPSErrors: true })).newPage()
  await page.exposeFunction("say", say)
  await page.goto(process.env.AGENTOS_APP)
  await page.evaluate(`(async args => { await (${go})(await import("/work.js"), args, window.say) })(${JSON.stringify(args)})`)
  await running.close()
}
process.exit(0)
