// A custom provider's upstream type: Auto-detect, New API or Sub2API.
// The backend has no upstream field, so the choice is kept in the Balance
// URL's path: New API uses …/api/usage/token for a key and …/api/user/self
// with an access token; Sub2API uses …/v1/usage for a key and
// …/api/v1/user/profile with a login token. A URL the user typed under
// Advanced is never overwritten. The Key & quota check asks the balance
// endpoint with the form as it stands and refreshes the saved provider's
// quota cards. Loaded after the editor draws, so it weighs nothing on the
// core.
window.relayTypeField = function ({ ed, draft, p, box, query }) {
  const AUTO = "auto", NEW = "newapi", SUB = "sub2api";
  const TYPES = [[AUTO, "Auto-detect"], [NEW, "New API"], [SUB, "Sub2API"]];
  const PATHS = {
    newapi: { key: "/api/usage/token", account: "/api/user/self" },
    sub2api: { key: "/v1/usage", account: "/api/v1/user/profile" },
  };
  const originOf = (u) => {
    try {
      const x = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(u) ? u : "https://" + u);
      return /^https?:$/.test(x.protocol) ? x.origin : "";
    } catch { return ""; }
  };
  const pathOf = (u) => {
    try { return new URL(String(u || "").trim()).pathname.replace(/\/+$/, ""); } catch { return ""; }
  };
  const baseOrigin = () => {
    const order = [apiField[draft.api] || "chat", "chat", "responses", "anthropic", "gemini", "decide"];
    for (const k of order) {
      const o = originOf(String(draft[k] || "").trim());
      if (o) return o;
    }
    return "";
  };
  const tokenOn = () => !!String(draft.balanceToken || "").trim() || (!!p?.balanceToken?.set && !draft.clearBalanceToken);
  const urlFor = (type) => {
    if (!type || type === AUTO) return "";
    const origin = baseOrigin();
    if (!origin) return "";
    const paths = PATHS[type];
    return origin + (tokenOn() ? paths.account : paths.key);
  };
  const typeOfUrl = (u) => {
    if (!String(u || "").trim()) return AUTO;
    const path = pathOf(u);
    if (path === PATHS.newapi.key || path === PATHS.newapi.account) return NEW;
    if (path === PATHS.sub2api.key || path === PATHS.sub2api.account) return SUB;
    return "";
  };

  let type = typeOfUrl(draft.balanceURL);
  let managed = false;
  if (type === AUTO) managed = true;
  else if (type) {
    const expect = urlFor(type);
    managed = !expect || String(draft.balanceURL || "").trim() === expect;
  }
  let syncing = false;

  const head = el("div", "relay-head");
  const seg = el("div", "segs relay-segs");
  for (const [v, label] of TYPES) {
    const b = el("button", "opt", t(label));
    b.type = "button";
    b.dataset.type = v;
    b.onclick = () => {
      type = v;
      managed = true;
      writeURL(type === AUTO ? "" : urlFor(type), true);
      refresh();
    };
    seg.append(b);
  }
  const tag = el("span", "relay-custom-tag", t("Custom Balance URL"));
  head.append(seg, tag);
  const hint = el("div", "hint relay-hint");
  box.append(head, hint);

  const refresh = () => {
    for (const b of seg.querySelectorAll(".opt")) b.classList.toggle("on", b.dataset.type === type);
    tag.style.display = type === "" ? "" : "none";
    if (type === AUTO) hint.textContent = t("Auto-detect asks the relay where it reports a key's balance and quota; the Balance URL stays empty.");
    else if (type && managed) {
      const u = urlFor(type);
      hint.textContent = u ? t("Uses {url} as the Balance URL; you can still edit it under Advanced.", { url: u })
        : t("Enter a Base URL to fill in the Balance URL.");
    } else hint.textContent = t("A custom Balance URL is set under Advanced; picking a type replaces it.");
  };

  const writeURL = (u, clearPath) => {
    syncing = true;
    draft.balanceURL = u;
    const bal = ed.querySelector(".bal-url");
    if (bal) {
      bal.value = u;
      bal.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (clearPath) {
      draft.balancePath = "";
      const path = ed.querySelector(".bal-path");
      if (path) {
        path.value = "";
        path.placeholder = balanceFieldOf(u);
        path.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    syncing = false;
  };

  const syncURL = () => {
    if (syncing || !type || type === AUTO || !managed) return;
    const u = urlFor(type);
    if (!u) return;
    const cur = String(draft.balanceURL || "").trim();
    if (cur === u) return;
    writeURL(u, pathOf(cur) !== pathOf(u));
    refresh();
  };

  const infer = () => {
    const v = String(draft.balanceURL || "").trim();
    if (!v) { type = AUTO; managed = true; }
    else {
      const inf = typeOfUrl(v);
      type = inf;
      managed = false;
    }
    refresh();
  };

  const editor = box.closest(".editor") || ed;
  editor.addEventListener("input", (e) => {
    if (syncing) return;
    const tgt = e.target;
    if (tgt?.matches?.("input.base-url")) syncURL();
    else if (tgt?.matches?.("input.bal-token")) syncURL();
    else if (tgt?.matches?.("input.bal-url")) infer();
  });
  editor.addEventListener("click", (e) => {
    if (e.target.closest?.(".base-apis .opt")) syncURL();
    else if (e.target.closest?.(".bal-fix .text.action, .bal-found .text.action")) infer();
  });

  refresh();

  // Key & quota check
  const btn = el("button", "text action relay-check", t("Check key & quota"));
  btn.type = "button";
  const res = el("div", "bal-res relay-res");
  res.setAttribute("role", "status");
  res.setAttribute("aria-live", "polite");
  const row = el("div", "relay-query-row");
  row.append(btn);
  if (!p) {
    btn.disabled = true;
    btn.title = t("Save the provider first to check its key and quota");
    row.append(el("span", "hint relay-save-first", t("Save the provider first to check its key and quota")));
  }
  query.append(row, res);

  const render = (bal, q) => {
    const out = el("div", "relay-out");
    const addErr = (msg) => { if (msg) out.append(el("div", "relay-err", msg)); };
    const br = bal.status === "fulfilled" ? bal.value : null;
    if (bal.status === "rejected") addErr(bal.reason?.message || String(bal.reason));
    if (br?.error) addErr(balanceError(br.error) || br.error);
    const cards = q.status === "fulfilled" && Array.isArray(q.value) ? q.value.filter((c) => c && c.provider === p.id) : [];
    if (q.status === "rejected") addErr(q.reason?.message || String(q.reason));
    const keys = (p.keyList?.length ? p.keyList : p.key?.masked ? [{ masked: p.key.masked }] : []).filter((k) => k.masked || k.name || k.id);
    if (keys.length) {
      const kline = el("div", "relay-keys");
      kline.append(el("b", "", t("Key") + ": "), el("span", "", keys.map((k) => k.name && k.masked ? `${k.name} · ${k.masked}` : k.name || k.masked || k.id).join(" · ")));
      out.append(kline);
    }
    let got = false;
    if (br?.ok && String(br.amount || "").trim()) {
      out.append(el("div", "relay-balance", t("Balance") + ": " + br.amount));
      got = true;
    }
    for (const c of cards) {
      got = true;
      const card = el("div", "relay-card");
      const chead = el("div", "relay-card-h");
      const who = [c.name || p.name, c.user].filter((x, i, a) => x && a.indexOf(x) === i).join(" · ");
      chead.append(el("b", "", who));
      if (c.plan || c.until) chead.append(planSpan(c));
      card.append(chead);
      const parts = c.balanceParts?.length ? c.balanceParts.map((x) => [x.label, x.text].filter(Boolean).join(" ")).filter(Boolean).join(" · ") : "";
      const split = c.balanceSplit?.length ? c.balanceSplit.map((x) => [x.label ? t(x.label) : "", x.text].filter(Boolean).join(" ")).join(" · ") : "";
      const balanceText = [c.balance && !parts ? c.balance : "", parts, split].filter(Boolean).join(" · ");
      if (balanceText) card.append(el("div", "relay-balance", t("Balance") + ": " + balanceText));
      if (c.windows?.length) {
        const wins = el("div", "relay-wins");
        for (const w of c.windows) {
          const item = el("span", "relay-win", winName(w) + " " + quotaText(w));
          if (w.resetsAt) item.title = resetTip(new Date(w.resetsAt));
          wins.append(item);
        }
        card.append(wins);
      }
      if (c.error) card.append(el("div", "relay-err", balanceError(c.error) || c.error));
      out.append(card);
    }
    if (!got && !out.querySelector(".relay-err")) out.append(el("div", "hint", t("No balance or quota reported")));
    res.className = "bal-res relay-res";
    res.replaceChildren(out);
  };

  let running = false;
  btn.onclick = async () => {
    if (!p || running) return;
    running = true;
    btn.disabled = true;
    btn.classList.add("busy");
    res.className = "bal-res relay-res wait";
    res.textContent = t("Checking…");
    const body = {
      id: p.id,
      balanceURL: String(draft.balanceURL || "").trim(),
      balancePath: String(draft.balancePath || "").trim(),
      balanceMethod: draft.balanceMethod || "",
      noBalanceProbe: !!draft.noBalanceProbe,
      headers: headersOf(draft.headers),
    };
    if (draft.balanceToken) body.balanceToken = draft.balanceToken;
    else if (draft.clearBalanceToken) body.clearBalanceToken = true;
    if (draft.quotaGroups) body.quotaGroups = draft.quotaGroups;
    const [bal, q] = await Promise.allSettled([
      api("provider/balance", body),
      api("usage/quotas/refresh?provider=" + encodeURIComponent(p.id), {}),
    ]);
    running = false;
    btn.disabled = false;
    btn.classList.remove("busy");
    if (!res.isConnected) return;
    render(bal, q);
  };
};
