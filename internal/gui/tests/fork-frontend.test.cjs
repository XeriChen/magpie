// Run with Node's test runner and Playwright on the module path; see README.md.
// A compact smoke test for this fork's front-end changes: the simplified
// custom provider form and its defaults, Base64 key decode, upstream type and
// quota check, and no sponsor UI. The API is faked.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { test } = require("node:test");
const { chromium } = require("playwright");

const assets = path.resolve(__dirname, "../assets");
const relay = {
  id: "relay", name: "Relay", icon: "generic", chat: "https://relay.example.com/v1", responses: "", anthropic: "", catalog: "",
  models: [{ id: "m", name: "m", on: true }], chosen: ["m"], agents: [], fallback: [], headers: {},
  key: { set: true, masked: "sk-…one" }, keyList: [], balanceToken: { takes: false, set: false }, balanceURL: "", proxy: "",
};
const presets = [
  { id: "partner", name: "Sponsor Co", kind: "partner", sponsored: true, new: true, chat: "https://partner.example.com/v1" },
];

function serve(api) {
  const providers = { providers: api.list || [relay], presets, excluded: [], gateway: { running: true, window: true }, pluginPartners: [{ id: "p", name: "Partner Plugin", new: true }] };
  const state = { agents: [], profiles: [], settings: { lang: "en", theme: "light" } };
  return async (route) => {
    const req = route.request(), url = new URL(req.url());
    const json = (data) => route.fulfill({ json: data });
    if (url.pathname === "/boot.js") return route.fulfill({ contentType: "text/javascript", body: 'window.bootPrefs = {lang:"en",theme:"light",web:true};' });
    if (url.pathname === "/wails/runtime.js") return route.fulfill({ contentType: "text/javascript", body: "export const Window = {};" });
    if (req.method() === "POST" && url.pathname.startsWith("/api/")) api.posts.push({ path: url.pathname, query: Object.fromEntries(url.searchParams), body: req.postDataJSON?.() ?? req.postData() });
    if (url.pathname === "/api/state") return json(state);
    if (url.pathname === "/api/providers" || url.pathname === "/api/provider/save") return json(providers);
    if (url.pathname === "/api/plugins") return json({ plugins: [] });
    if (url.pathname === "/api/groups") return json({ groups: [] });
    if (url.pathname === "/api/provider/balance") return json({ ok: true, amount: "$42.50" });
    if (url.pathname === "/api/usage/quotas/refresh") return json([{
      provider: "relay", name: "Relay", user: "alice", plan: "Pro", renew: "auto",
      balanceParts: [{ label: "Credit", text: "$42.50" }],
      windows: [
        { name: "Daily", group: true, balance: 5.5, balanceText: "$5.50 left" },
        { name: "Monthly", group: true, unlimited: true },
      ],
    }]);
    if (url.pathname.startsWith("/api/")) return json({});
    const file = path.join(assets, url.pathname === "/" ? "index.html" : url.pathname);
    const contentType = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" }[path.extname(file)];
    try { await route.fulfill({ body: await fs.readFile(file), contentType }); } catch { await route.fulfill({ status: 404, body: "" }); }
  };
}

const launch = async (t, api) => {
  const browser = await chromium.launch({ channel: "chromium" });
  t.after(() => browser.close());
  const page = await (await browser.newContext({ viewport: { width: 900, height: 800 }, reducedMotion: "reduce" })).newPage();
  page.setDefaultTimeout(10000);
  page.setDefaultNavigationTimeout(60000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", serve(api));
  await page.goto("http://magpie.test/?view=providers");
  return { page, errors };
};

test("a new custom provider keeps the main form short, uses pass-through defaults, decodes its key, and has no sponsor UI", async (t) => {
  const api = { posts: [] };
  const { page, errors } = await launch(t, api);
  const tr = (k) => page.evaluate((k) => t(k), k);

  assert.equal(await page.locator(".sponsor-me").count(), 0, "no sponsor button");
  await page.locator("#addProvider").click();
  const sheet = page.locator("#addSheet");
  await sheet.waitFor();
  assert.equal(await sheet.getByText("Sponsor Co", { exact: true }).count(), 0, "no partner tile");
  await page.locator("#addSheet .row-head .custom").click();
  const ed = page.locator(".editor.new");
  await ed.waitFor();

  assert.equal(await ed.locator("details.advanced").evaluate((d) => d.open), false, "Advanced starts folded");
  const main = await ed.locator(".ebody > label").allTextContents();
  for (const k of ["Name", "API key", "Upstream", "Access token", "Key & quota", "Models"]) assert.ok(main.includes(await tr(k)), `${k} outside Advanced`);
  assert.equal(await ed.locator(".ebody > label", { hasText: await tr("Proxy") }).count(), 0, "Proxy stays under Advanced");
  assert.deepEqual(await page.evaluate(() => ({ passErrors: draft.passErrors, unredacted: draft.unredacted })), { passErrors: true, unredacted: true });

  await ed.getByLabel(await tr("Name"), { exact: true }).fill("Compact Test");
  await ed.locator("input.base-url").fill("https://relay.example.com/v1");
  const key = ed.getByPlaceholder(await tr("paste an API key"), { exact: true });
  const plain = "sk-decoded-compact";
  await key.fill(Buffer.from(plain, "utf8").toString("base64"));
  await ed.locator(".ebody .key-decode").click();
  await page.waitForFunction((v) => document.querySelector(".editor.new input[type=password]:not(.bal-token)")?.value === v, plain);

  const saved = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/provider/save");
  await ed.locator(".bar button.primary").click();
  await saved;
  const body = api.posts.find((p) => p.path === "/api/provider/save").body;
  assert.equal(body.key, plain, "Save sends the decoded key");
  assert.equal(body.passErrors, true);
  assert.equal(body.unredacted, true);
  assert.equal(body.balanceURL, "");
  assert.deepEqual(errors, []);
});

test("upstream type syncs the Balance URL and Check key & quota shows balance and windows", async (t) => {
  const api = { posts: [] };
  const { page, errors } = await launch(t, api);
  const tr = (k) => page.evaluate((k) => t(k), k);

  await page.locator(".row.provider", { hasText: "Relay" }).click();
  const ed = page.locator(".editor");
  await ed.locator(".relay-segs").waitFor();
  const url = ed.locator(".bal-url");
  const tok = ed.locator(".bal-token");
  await ed.locator(".relay-segs .opt", { hasText: await tr("New API") }).click();
  await page.waitForFunction(() => document.querySelector(".editor .bal-url")?.value.endsWith("/api/usage/token"));
  await tok.fill("tok-access");
  await page.waitForFunction(() => document.querySelector(".editor .bal-url")?.value.endsWith("/api/user/self"));

  await ed.locator(".relay-check").click();
  const card = ed.locator(".relay-res .relay-card");
  await card.waitFor();
  const result = await ed.locator(".relay-res").textContent();
  assert.ok(result.includes("$42.50"), "balance shown");
  assert.ok(result.includes("Relay · alice"), "quota card shown");
  assert.ok(result.includes("$5.50 left"), "window shown");
  assert.ok(result.includes(await tr("Unlimited")), "unlimited window shown");

  const bal = api.posts.find((p) => p.path === "/api/provider/balance").body;
  assert.equal(bal.id, "relay");
  assert.ok(bal.balanceURL.endsWith("/api/user/self"));
  assert.equal(bal.balanceToken, "tok-access");
  assert.ok(api.posts.some((p) => p.path === "/api/usage/quotas/refresh" && p.query.provider === "relay"));

  const saved = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/provider/save");
  await ed.locator(".bar button.primary").click();
  await saved;
  assert.ok(api.posts.find((p) => p.path === "/api/provider/save" && p.body).body.balanceURL.endsWith("/api/user/self"));
  assert.deepEqual(errors, []);
});
