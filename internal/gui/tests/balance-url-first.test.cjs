// Run with Node's test runner and Playwright on the module path; see README.md.
// A custom provider's main form keeps the essentials in view: Name, Base URL,
// API key, Upstream, Access token, Key & quota and Models. Balance URL and
// Balance field live under Advanced, folded on open even when a Balance URL
// is saved, with the Balance URL above its field. The token's hint says to
// leave it empty for the key's own balance and what an account token reads.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { test } = require("node:test");
const { chromium, webkit } = require("playwright");

const assets = path.resolve(__dirname, "../assets");
const relay = {
  id: "relay", name: "Relay", icon: "generic", chat: "https://relay.example.com/v1", responses: "", anthropic: "", catalog: "",
  models: [{ id: "model-a", name: "Model A", on: true }], agents: [], fallback: [], headers: {},
  key: { set: true, masked: "sk-…one" }, keyList: [],
  balanceURL: "https://relay.example.com/v1/usage", balancePath: "",
  balanceToken: { takes: true, set: false },
};
const plain = { ...relay, id: "plain", name: "Plain", balanceURL: "" };

function server(lang, list) {
  const providers = { providers: list, presets: [], excluded: [], gateway: { running: true, window: true } };
  return async (route) => {
    const url = new URL(route.request().url());
    const json = (data) => route.fulfill({ json: data });
    if (url.pathname === "/boot.js") return route.fulfill({ contentType: "text/javascript", body: `window.bootPrefs = ${JSON.stringify({ lang, theme: "light", web: true })};` });
    if (url.pathname === "/wails/runtime.js") return route.fulfill({ contentType: "text/javascript", body: "export const Window = {};" });
    if (url.pathname === "/api/state") return json({ agents: [], profiles: [], settings: { lang, theme: "light" } });
    if (url.pathname === "/api/providers") return json(providers);
    if (url.pathname === "/api/groups") return json({ groups: [] });
    if (url.pathname === "/api/provider/balance") return json({ ok: true, amount: "$10472.14" });
    if (url.pathname.startsWith("/api/")) return json({});
    const file = path.join(assets, url.pathname === "/" ? "index.html" : url.pathname);
    const contentType = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" }[path.extname(file)];
    await route.fulfill({ body: await fs.readFile(file), contentType });
  };
}

// the order the rows of Advanced come in, by their labels
const order = (page, labels) => page.locator(".editor details.advanced").evaluate((adv, labels) => {
  const all = [...adv.querySelectorAll("*")].filter((e) => !e.children.length && labels.includes(e.textContent.trim()));
  return labels.map((l) => all.findIndex((e) => e.textContent.trim() === l));
}, labels);

const TOKEN_HINT = "Optional. Leave it empty to query the key itself; New API's System Access Token or Sub2API's login token (a JWT) queries the whole account's balance instead. One Balance URL is queried at a time, so clear it to switch back.";

for (const engine of (process.env.BROWSER ? [process.env.BROWSER] : ["chromium", "webkit"])) {
  test(engine + ": a custom provider's main form keeps the essentials and Advanced holds the Balance URL", async (t) => {
    const browser = await (engine === "webkit" ? webkit.launch() : chromium.launch({ channel: "chromium" }));
    t.after(() => browser.close());
    for (const width of [900, 420]) {
      for (const lang of ["en", "zh", "zh-TW", "ja", "de"]) {
        await t.test(`${width}px ${lang}`, async () => {
          const context = await browser.newContext({ viewport: { width, height: 760 }, reducedMotion: "reduce" });
          const page = await context.newPage();
          page.setDefaultTimeout(5000);
          page.setDefaultNavigationTimeout(60000);
          const errors = [];
          page.on("pageerror", (e) => errors.push(e.message));
          await page.route("**/*", server(lang, [relay, plain]));
          await page.goto("http://magpie.test/?view=providers");
          const tr = (k, v) => page.evaluate(([k, v]) => t(k, v), [k, v]);
          const labels = [await tr("Balance URL"), await tr("Balance field")];
          const hint = await tr(TOKEN_HINT);
          if (lang !== "en") assert.notEqual(hint, TOKEN_HINT, "the hint is translated");

          // the reporter's case: a saved relay whose /v1/usage is Sub2API
          await page.locator(".row.provider", { hasText: "Relay" }).click();
          const adv = page.locator(".editor details.advanced");
          await adv.waitFor({ state: "attached" });
          assert.equal(await adv.evaluate((d) => d.open), false, "a saved custom Balance URL keeps Advanced folded");
          assert.equal(await page.locator(".editor details.advanced .bal-url").count(), 1, "the Balance URL is in Advanced");
          assert.equal(await page.locator(".editor details.more:not(.advanced) .bal-url").count(), 0, "not under More endpoints");
          // the token moved to the main form, above Advanced
          const tok = page.locator(".editor .bal-token");
          assert.equal(await tok.isVisible(), true, "the Access token field is in view");
          assert.equal(await page.locator(".editor details.advanced .bal-token").count(), 0, "not inside Advanced");
          const mainLabels = await page.locator(".editor .ebody > label").allTextContents();
          const wantMain = [await tr("Name"), "Base URL", await tr("API key"), await tr("Upstream"), await tr("Access token"), await tr("Key & quota"), await tr("Models")];
          const at = wantMain.map((label) => mainLabels.indexOf(label));
          assert(at.every((i) => i >= 0), "main form labels: " + JSON.stringify(mainLabels));
          assert.deepEqual(at, [...at].sort((a, b) => a - b), "main form keeps its order");
          assert.equal(await page.locator(".editor").getByText(hint, { exact: true }).count(), 1, "the Access token hint says what an account token reads");
          // Upstream recognizes the saved URL as Sub2API
          assert.equal(await page.locator(".editor .relay-segs .opt.on").textContent(), await tr("Sub2API"));
          assert.equal(await page.locator(".editor .relay-check").isDisabled(), false, "a saved provider can be checked");

          await adv.locator(":scope > summary").click();
          const [u, f] = await order(page, labels);
          assert(u >= 0 && f > u, `Balance URL, then its field: ${[u, f]}`);
          assert.equal(await page.locator(".editor .bal-url").isVisible(), true);
          assert.equal(await page.locator(".editor .bal-path").isVisible(), true);
          await page.locator(".editor .bal-url").scrollIntoViewIfNeeded();
          await page.locator(".editor .relay-check").click();
          await page.locator(".editor .relay-res .relay-balance").waitFor();
          assert.match(await page.locator(".editor .relay-res").textContent(), /\$10472\.14/);
          // the balance rows fit at a narrow width, the URL wide enough to read
          const fit = await adv.evaluate((adv) => {
            const a = adv.getBoundingClientRect();
            const rows = [adv.querySelector(".bal-ask"), adv.querySelector(".bal-path")];
            return { inside: rows.every((e) => { const r = e.getBoundingClientRect(); return r.right <= a.right + 1; }), url: adv.querySelector(".bal-url").getBoundingClientRect().width >= 120 };
          });
          assert.deepEqual(fit, { inside: true, url: true });

          // one with no Balance URL keeps Advanced shut, on Auto-detect
          await page.locator(".editor .bar .ed-cancel").click();
          await page.locator(".row.provider", { hasText: "Plain" }).click();
          await page.locator(".editor .relay-segs").waitFor();
          assert.equal(await page.locator(".editor details.advanced").evaluate((d) => d.open), false, "nothing set, nothing opened");
          assert.equal(await page.locator(".editor .relay-segs .opt.on").textContent(), await tr("Auto-detect"));

          // a new custom provider: the same minimal main form, Advanced folded
          await page.evaluate(() => { adding = true; editing = { custom: true }; draft = null; renderProviders(); });
          await page.locator(".editor.new").waitFor();
          const newAdv = page.locator(".editor details.advanced");
          assert.equal(await newAdv.evaluate((d) => d.open), false, "a new custom provider starts folded");
          assert.equal(await page.locator(".editor .relay-check").isDisabled(), true, "a new custom provider can't be checked before saving");
          assert.equal(await page.getByText(await tr("Save the provider first to check its key and quota")).count() >= 1, true);
          const newLabels = await page.locator(".editor .ebody > label").allTextContents();
          assert.deepEqual(newLabels.filter((l) => wantMain.includes(l)), wantMain, "the new custom form's main labels");
          const [nu, nf] = await order(page, labels);
          assert(nu >= 0 && nf > nu, `new: ${[nu, nf]}`);
          assert.deepEqual(errors, []);
          await context.close();
        });
      }
    }
  });
}
