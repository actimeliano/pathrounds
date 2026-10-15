/* Browser smoke test of the demo page (Playwright, Chromium).

   node tests/e2e/smoke.cjs http://127.0.0.1:8765/ [screenshot dir]

   The demo must be served by server/pathrounds_server.py (the rest checks use its API).
   Env: PW_CHROMIUM = path to a Chromium / headless-shell binary (optional), NODE_PATH = where playwright is. */
"use strict";
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = (process.argv[2] || "http://127.0.0.1:8765/").replace(/\/?$/, "/");
const SHOTS = process.argv[3] || "";
const results = [];
function ok(name, cond, extra) {
  results.push({ name, ok: !!cond, extra: extra === undefined ? "" : String(extra) });
  if (!cond) throw new Error("FAILED: " + name + (extra !== undefined ? " (" + extra + ")" : ""));
}
/* page.waitForFunction polls through eval, which the server's Content-Security-Policy forbids; poll with evaluate instead */
async function until(page, fn, arg, timeout = 10000) {
  const t0 = Date.now();
  for (;;) {
    let v = false;
    try { v = await page.evaluate(fn, arg); } catch (_) { v = false; }
    if (v) return v;
    if (Date.now() - t0 > timeout) throw new Error("timeout waiting for " + String(fn).slice(0, 120));
    await page.waitForTimeout(50);
  }
}
async function shot(page, name) { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name) }); }
async function storeDoc(page) {
  return page.evaluate(() => {
    const k = Object.keys(localStorage).find((x) => x.endsWith(".store.v1"));
    return k ? JSON.parse(localStorage.getItem(k)) : null;
  });
}
async function cropReady(page) {
  await page.waitForSelector("#stage:not([hidden])");
  await until(page, () => document.getElementById("loading").hidden && /s00\.jpg/.test(document.getElementById("img").style.backgroundImage));
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PW_CHROMIUM || undefined, headless: true });
  const errors = [];
  try {
    // ---------------------------------------------------------------- local backend
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, acceptDownloads: true });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error" && !/fonts\.(googleapis|gstatic)/.test(m.text())) errors.push(m.text()); });
    await page.goto(BASE + "?backend=local");
    await page.waitForSelector("#readerDlg:not([hidden])");
    ok("reader prompt shown in local mode", await page.isVisible("#readerName"));
    await page.fill("#readerName", "Test Reader");
    await page.click("#readerForm button[type=submit]");
    await cropReady(page);
    ok("crop displayed", true, await page.$eval("#img", (e) => e.style.backgroundImage));
    ok("reader shown", (await page.textContent("#sbReader")) === "Test Reader");
    ok("export button visible", await page.isVisible("#sbExport"));
    ok("ring visible", await page.isVisible("#ring"));
    await shot(page, "review-desktop.png");
    const first = await page.$eval("#meta", (e) => e.textContent);
    await page.click("#decide .d.eos");
    await until(page, () => document.getElementById("cDone").textContent === "1");
    let st = await storeDoc(page);
    const doc = st && st.labels && st.labels["demo~test-reader"];
    ok("decision stored in localStorage", doc && Object.values(doc.items).some((r) => r.l === "eos"), JSON.stringify(doc && doc.items));
    ok("doc schema by/round", doc.by === "test-reader" && doc.round === "demo");
    const rec = Object.values(doc.items)[0];
    ok("record has t, ms, ctx", typeof rec.t === "number" && typeof rec.ms === "number" && rec.ctx === 0);
    ok("next crop shown", (await page.$eval("#meta", (e) => e.textContent)) !== first);
    // "not" opens the optional subtype question
    await page.click("#decide .d.not");
    await page.waitForSelector("#subBar:not([hidden])");
    await page.click('#subGrid .s[data-s="rbc"]');
    await until(page, () => document.getElementById("cDone").textContent === "2");
    st = await storeDoc(page);
    ok("subtype stored", Object.values(st.labels["demo~test-reader"].items).some((r) => r.l === "not" && r.sub === "rbc"));
    // undo
    await page.keyboard.press("z");
    await until(page, () => document.getElementById("cDone").textContent === "1");
    st = await storeDoc(page);
    ok("undo stored as 'undone'", Object.values(st.labels["demo~test-reader"].items).some((r) => r.l === "undone"));
    // keyboard through the remaining crops to the yes/no items
    for (let i = 0; i < 11; i++) {
      await page.keyboard.press(i % 2 ? "1" : "4");
      if (await page.isVisible("#qBar")) break;
    }
    await page.waitForSelector("#qBar:not([hidden])");
    ok("yes/no question shown", ((await page.textContent("#qText")) || "").length > 5, await page.textContent("#qText"));
    // find a line item: answer yes until a line is drawn
    for (let i = 0; i < 4 && !(await page.$("#qLine polyline")); i++) await page.keyboard.press("1");
    ok("line item drawn as SVG", !!(await page.$("#qLine polyline")));
    await shot(page, "yesno-line.png");
    await page.keyboard.press("d");
    const box = await page.$eval("#stage", (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
    await page.mouse.move(box.x + box.w * 0.2, box.y + box.h * 0.5);
    await page.mouse.down();
    for (let k = 1; k <= 10; k++) await page.mouse.move(box.x + box.w * (0.2 + 0.06 * k), box.y + box.h * (0.5 + 0.02 * k));
    await page.mouse.up();
    await page.waitForSelector("#qSave:not([hidden])");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(150);
    st = await storeDoc(page);
    const fixRec = Object.values(st.labels["demo~test-reader"].items).find((r) => r.l === "fix");
    ok("redrawn line stored as fix", fixRec && Array.isArray(fixRec.fix) && fixRec.fix.length > 3 && fixRec.q === "line" && !!fixRec.lk);
    // export / import
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#sbExport")]);
    const expPath = await dl.path();
    const exp = JSON.parse(fs.readFileSync(expPath, "utf8"));
    ok("export format", exp.format === "pathrounds-export" && exp.docs.labels["demo~test-reader"]);
    // fields tab
    await page.click("#tabFields");
    await until(page, () => document.getElementById("fImg").complete && document.getElementById("fImg").naturalWidth > 0);
    const fb = await page.$eval("#fWrap", (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
    await page.mouse.click(fb.x + fb.w * 0.3, fb.y + fb.h * 0.3);
    await page.mouse.click(fb.x + fb.w * 0.7, fb.y + fb.h * 0.6);
    ok("two blind marks", (await page.$$("#fSvg circle")).length === 4);
    await shot(page, "fields-blind.png");
    await page.click("#fDone");
    await until(page, () => /Seguinte|Next/.test(document.getElementById("fDone").textContent));
    await shot(page, "fields-second-look.png");
    await page.click("#fDone");
    await page.waitForTimeout(150);
    st = await storeDoc(page);
    const fdoc = st.fields && st.fields["fdemo~test-reader"];
    ok("field stored", fdoc && Object.values(fdoc.items).some((r) => r.st === "done" && r.pts0.length === 2));
    // tissue tab: draw a surface line, give a grade, finish the region
    await page.click("#tabTissue");
    await until(page, () => document.getElementById("tImg").complete && document.getElementById("tImg").naturalWidth > 0);
    await page.$eval("#tWrap", (e) => e.scrollIntoView({ block: "center" }));
    const tb = await page.$eval("#tWrap", (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
    for (const [fx, fy] of [[0.2, 0.3], [0.4, 0.32], [0.6, 0.35]]) await page.mouse.click(tb.x + tb.w * fx, tb.y + tb.h * fy);
    await page.keyboard.press("Enter");
    await until(page, () => /1 (superfície|surface)/.test(document.getElementById("tMeasure").textContent));
    ok("surface line drawn", true, await page.textContent("#tMeasure"));
    await page.click('#tGrades .seg[data-g="disG"] button[data-v="1"]');
    await page.click("#tDone");
    ok("missing basement membrane is flagged", /Falta|Missing/.test(await page.textContent("#tStatus")), await page.textContent("#tStatus"));
    await page.$eval("#tStage", (e) => e.scrollIntoView({ block: "start" }));
    await shot(page, "tissue.png");
    await page.$eval("#tDone", (e) => e.scrollIntoView({ block: "center" }));
    await page.click("#tDone");
    await page.waitForTimeout(150);
    st = await storeDoc(page);
    const tdoc = st.tissue && st.tissue["tdemo~test-reader"];
    ok("tissue region stored", tdoc && Object.values(tdoc.items).some((r) => r.st === "done" && r.lines.some((l) => l.k === "surf") && r.g.disG === 1),
       JSON.stringify(tdoc && Object.values(tdoc.items).map((r) => [r.st, r.lines.length, r.g])));
    // slides tab
    await page.click("#tabSlides");
    await page.waitForTimeout(400);
    ok("slide cards", (await page.$$(".scard")).length === 2);
    await shot(page, "slides.png");

    // import into a fresh browser profile
    const ctx2 = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    const p2 = await ctx2.newPage();
    p2.on("pageerror", (e) => errors.push(String(e)));
    await p2.goto(BASE + "?backend=local&reader=Test%20Reader");
    await cropReady(p2);
    ok("fresh profile starts empty", (await p2.textContent("#cDone")) === "0");
    await p2.setInputFiles("#sbFile", expPath);
    await until(p2, () => +document.getElementById("cDone").textContent >= 10);
    ok("import restores decisions", +(await p2.textContent("#cDone")) >= 10, await p2.textContent("#cDone"));
    await ctx2.close();

    // phone layout, English
    const ctx3 = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    const p3 = await ctx3.newPage();
    p3.on("pageerror", (e) => errors.push(String(e)));
    await p3.goto(BASE + "?backend=local&reader=phone&lang=en");
    await cropReady(p3);
    ok("English UI", (await p3.textContent("#tabReview")) === "Review" && /Eosinophil/.test(await p3.textContent("#decide .d.eos")));
    const sw = await p3.evaluate(() => document.documentElement.scrollWidth);
    ok("no horizontal scroll at 390 px", sw <= 390, sw);
    await shot(p3, "review-phone-en.png");
    await Promise.all([p3.waitForNavigation(), p3.click("#sbLang")]);
    await cropReady(p3);
    ok("language toggle switches back to Portuguese", (await p3.textContent("#tabReview")) === "Rever");
    await ctx3.close();

    // ---------------------------------------------------------------- claude backend, with a stand-in runtime
    const ctx5 = await browser.newContext({ viewport: { width: 1100, height: 900 } });
    await ctx5.addInitScript(() => {
      window.claude = { use: async (name) => (name === "db" ? window.PathRoundsStore.local({ key: "fake.claude.db" })
                                              : name === "user" ? { id: async () => "user-123" } : null) };
    });
    const p5 = await ctx5.newPage();
    p5.on("pageerror", (e) => errors.push(String(e)));
    await p5.goto(BASE);
    await cropReady(p5);
    ok("claude backend auto-detected, no reader prompt", (await p5.isHidden("#readerDlg")) && /Claude/.test(await p5.textContent("#sbWhere")));
    ok("no export buttons in claude mode", await p5.isHidden("#sbExport"));
    await p5.click("#decide .d.eos");
    await until(p5, () => /Guardado|Ligado/.test(document.getElementById("status").textContent));
    const cdoc = await p5.evaluate(() => JSON.parse(localStorage.getItem("fake.claude.db") || "{}"));
    ok("decision written through the runtime db as <round>~<user id>", cdoc.labels && cdoc.labels["demo~user-123"] && cdoc.labels["demo~user-123"].by === "user-123");
    await ctx5.close();

    // ---------------------------------------------------------------- rest backend (auto-detected)
    const ctx4 = await browser.newContext({ viewport: { width: 1100, height: 900 } });
    const p4 = await ctx4.newPage();
    p4.on("pageerror", (e) => errors.push(String(e)));
    await p4.goto(BASE + "?reader=rest-smoke");
    await cropReady(p4);
    ok("rest backend auto-detected", /servidor|server/.test(await p4.textContent("#sbWhere")));
    await p4.click("#decide .d.eos");
    await until(p4, () => /Guardado|Saved|Ligado|Connected/.test(document.getElementById("status").textContent));
    let apiDoc = null;
    for (let i = 0; i < 20 && !apiDoc; i++) {
      const j = await (await p4.request.get(BASE + "api/docs/labels/demo~rest-smoke")).json().catch(() => null);
      if (j && j.data) apiDoc = j.data; else await p4.waitForTimeout(150);
    }
    ok("decision stored on the server", apiDoc && Object.values(apiDoc.items).some((r) => r.l === "eos"), JSON.stringify(apiDoc));
    await ctx4.close();
    await ctx.close();
    ok("no page errors", errors.length === 0, errors.join(" | "));
  } catch (e) {
    console.log(JSON.stringify({ results, errors }, null, 1));
    console.error(String(e && e.stack || e));
    await browser.close();
    process.exit(1);
  }
  await browser.close();
  console.log(JSON.stringify({ passed: results.length, results }, null, 1));
})();
