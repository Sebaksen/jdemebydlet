// Rychlá zkouška dashboardu v opravdovém prohlížeči. Do ostré databáze nesahá: všechny dotazy na Supabase
// se zachytí a odpoví se na ně vymyšlenými daty.
//   npm i --no-save playwright && npx playwright install chromium && node tests/dashboard_smoke.cjs
const http = require("http"), fs = require("fs"), path = require("path");
const { chromium } = require("playwright");

const DOCS = path.join(__dirname, "..", "docs");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".webmanifest": "application/manifest+json" };
const server = http.createServer((req, res) => {
  const file = path.join(DOCS, decodeURIComponent(req.url.split("?")[0]).replace(/\/$/, "/index.html"));
  if (!file.startsWith(DOCS) || !fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] || "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});

const ME = "sebikend@gmail.com", REF = "zwffzxypfeusrhnrojpv";
const now = Date.now(), iso = ms => new Date(now - ms).toISOString();
const flat = (n, extra = {}) => ({
  id: `sreality:${n}`, source: "sreality", dup_of: null, url: `https://www.sreality.cz/detail/${n}`, title: "Byt",
  disposition: "3+kk", area_m2: 70 + n, rent: 22000 + n * 500, fees: 4000, fees_status: "znamé", fees_note: "poplatky 4 000 Kč",
  total: 26000 + n * 500, deposit: 22000, deposit_note: null, commission: "bez", commission_amount: null, commission_note: null,
  seller_type: "soukromník", seller_name: null, locality: "Korunní, Praha - Vinohrady", lat: 50.075, lon: 14.45,
  balcony: true, furnished: "ano", floor: "3. patro", images: [`https://fotky.test/${n}.jpg`], description: "Hezký byt <b>po rekonstrukci</b>.",
  first_seen: iso(n * 3600e3), last_seen: iso(60e3), active: true, status: "nový", rent_note: null, portal_rent: null, price_drop: null, ...extra });
const LISTINGS = [1, 2, 3, 4, 5].map(n => flat(n));
const session = { access_token: "x.y.z", refresh_token: "r", token_type: "bearer", expires_in: 3600,
  expires_at: Math.floor(now / 1000) + 3600, user: { id: "u1", email: ME, aud: "authenticated", role: "authenticated" } };
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

let failed = 0;
const check = (name, ok) => { console.log(`${ok ? "OK" : "XX"} ${name}`); if (!ok) failed++; };

(async () => {
  await new Promise(r => server.listen(0, r));
  const url = `http://localhost:${server.address().port}/`;
  const browser = await chromium.launch();
  const mode = { db: "ok", save: "ok" };   // přepíná se během zkoušky: co má „databáze“ odpovídat

  async function open({ signedIn }) {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await ctx.newPage(), errors = [], foreign = [];
    page.on("pageerror", e => errors.push(e.message));
    await ctx.route(/^https?:\/\/(?!localhost)/, route => {
      const u = new URL(route.request().url()), method = route.request().method();
      const json = (status, body) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (u.hostname === `${REF}.supabase.co`) {
        if (u.pathname.startsWith("/auth/v1/token")) return json(400, { code: 400, error_code: "invalid_credentials", msg: "Invalid login credentials" });
        if (u.pathname.startsWith("/auth/")) return json(200, {});
        if (method !== "GET") return mode.save === "ok" ? json(201, []) : route.abort();
        if (mode.db !== "ok") return route.abort();
        return json(200, u.pathname.endsWith("/listings") ? LISTINGS : []);
      }
      if (u.hostname === "fotky.test") return route.fulfill({ status: 200, contentType: "image/png", body: PIXEL });
      // písma a mapové dlaždice jsou jen na ozdobu; cokoli jiného cizího je chyba (knihovny mají být u nás)
      if (!/fonts\.(googleapis|gstatic)\.com|tile\.openstreetmap\.org/.test(u.hostname)) foreign.push(u.href);
      return route.abort();
    });
    if (signedIn) await ctx.addInitScript(([k, v]) => localStorage.setItem(k, v), [`sb-${REF}-auth-token`, JSON.stringify(session)]);
    await page.goto(url);
    return { page, errors, foreign, ctx };
  }

  // 1) nepřihlášený: přihlašovací obrazovka a srozumitelná chyba
  let t = await open({ signedIn: false });
  await t.page.waitForSelector("#login", { state: "visible" });
  check("nepřihlášený vidí přihlášení", await t.page.isHidden("#app"));
  await t.page.fill("#em", "nekdo@example.com"); await t.page.fill("#pw", "spatne"); await t.page.press("#pw", "Enter");
  await t.page.waitForFunction(() => document.querySelector("#loginErr").textContent);
  check("špatné heslo: česká hláška", (await t.page.textContent("#loginErr")) === "Nesedí e-mail nebo heslo.");
  check("přihlášení: bez chyb ve skriptu", !t.errors.length); if (t.errors.length) console.log(t.errors);
  await t.ctx.close();

  // 2) přihlášený: karty, hlas, mapa, swipe
  t = await open({ signedIn: true });
  await t.page.waitForSelector(".card");
  check("vykreslí se všechny byty", (await t.page.locator(".card").count()) === LISTINGS.length);
  check("počet v hlavičce", (await t.page.textContent("#count")) === `${LISTINGS.length} bytů`);
  check("popis inzerátu se nevykoná jako HTML", (await t.page.locator(".desc b").count()) === 0);
  await t.page.locator(".card .vote.up").first().click();
  await t.page.waitForSelector(".card .vote.up.on");
  check("hlas se uloží a zvýrazní", (await t.page.textContent('#tabs [data-tab="mine"] i')) === "1");
  mode.save = "fail";
  await t.page.locator(".card .vote.down").nth(1).click();
  await t.page.waitForSelector("#toast:not([hidden])");
  check("neuložený hlas: upozornění a hlas se nezapočítá",
    /Neuložilo se/.test(await t.page.textContent("#toast span")) && (await t.page.locator(".card .vote.down.on").count()) === 0);
  mode.save = "ok";
  await t.page.click("#newBtn");
  check("„Nové“ zapne nové byty a ukáže volbu období", (await t.page.isVisible("#age")) && (await t.page.locator(".card").count()) === LISTINGS.length - 1);
  await t.page.click("#newBtn");
  check("druhé ťuknutí „Nové“ vypne", (await t.page.isHidden("#age")) && (await t.page.locator(".card").count()) === LISTINGS.length);
  await t.page.click('[data-view="map"]');
  await t.page.waitForSelector("#map .leaflet-interactive");
  check("mapa ukáže byty", (await t.page.locator("#map .leaflet-interactive").count()) === LISTINGS.length);
  await t.page.click('[data-view="swipe"]');
  await t.page.waitForSelector("#deck .sw");
  check("swipe ukáže kartu", /Zbývá ohodnotit 4/.test(await t.page.textContent("#swHint")));
  // 3) obnova dat selže → zůstane, co na obrazovce je, a přijde upozornění
  await t.page.click('[data-view="list"]');
  mode.db = "fail";
  await t.page.click("#refresh");
  await t.page.waitForFunction(() => /nenačetla/.test(document.querySelector("#toast span").textContent));
  check("nepovedená obnova nesmaže seznam", (await t.page.locator(".card").count()) === LISTINGS.length);
  check("přihlášený: bez chyb ve skriptu", !t.errors.length); if (t.errors.length) console.log(t.errors);
  check("žádné knihovny z cizích serverů", !t.foreign.length); if (t.foreign.length) console.log(t.foreign);
  await t.ctx.close();

  // 4) první načtení selže → hláška s tlačítkem, které to zkusí znovu
  t = await open({ signedIn: true });
  await t.page.waitForSelector("#retryLoad");
  check("první načtení selže: hláška s tlačítkem", /Nenačetlo se to/.test(await t.page.textContent("#list")));
  mode.db = "ok";
  await t.page.click("#retryLoad");
  await t.page.waitForSelector(".card");
  check("Zkusit znovu načte byty", (await t.page.locator(".card").count()) === LISTINGS.length);
  check("po výpadku: bez chyb ve skriptu", !t.errors.length); if (t.errors.length) console.log(t.errors);
  if (process.argv[2]) { await t.page.screenshot({ path: process.argv[2] }); }
  await t.ctx.close();

  await browser.close(); server.close();
  console.log(failed ? `\n${failed} zkoušek neprošlo` : "\nvšechno v pořádku");
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
