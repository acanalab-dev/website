// Renders TikTok photo-carousel slides (1080x1920) from a JSON job file: node render.js <jobs.json>
// Each job: {out, kind: "cover"|"card"|"cta", bg?: theme from ../pins/themes/themes.json, hook?, sub?, text?, n?, of?}
// Text stays inside TikTok's safe zone: clear of the top bar, the right-hand buttons and the caption at the bottom.
const { chromium } = require("playwright");
const fs = require("fs");
const os = require("os");
const path = require("path");

const here = __dirname;
const pins = path.resolve(here, "..", "pins");
const root = path.resolve(here, "..", "..");
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const css = `
@font-face { font-family: Lora; src: url(file://${pins}/fonts/Lora.ttf); font-weight: 400 700; }
@font-face { font-family: Lora; src: url(file://${pins}/fonts/Lora-Italic.ttf); font-weight: 400 700; font-style: italic; }
@font-face { font-family: Nunito; src: url(file://${pins}/fonts/Nunito.ttf); font-weight: 200 1000; }
* { box-sizing: border-box; margin: 0; }
body { width: 1080px; height: 1920px; font-family: Nunito, sans-serif; -webkit-font-smoothing: antialiased; }
.s { width: 1080px; height: 1920px; position: relative; overflow: hidden; background-size: cover; background-position: center; }
.dim { position: absolute; inset: 0; }
/* safe zone: 120px side margins (160 on the right for TikTok's buttons), top 260, bottom 520 */
.safe { position: absolute; left: 110px; right: 170px; top: 260px; bottom: 520px; display: flex; flex-direction: column; justify-content: center; text-align: center; }
.q { font-family: Lora, serif; font-weight: 500; font-size: 84px; line-height: 1.22; letter-spacing: -.01em; }
.q.long { font-size: 72px; }
.q.serifItalic { font-style: italic; }
.q.rounded { font-family: Nunito, sans-serif; font-weight: 700; letter-spacing: -.02em; }
.light .q, .light .hook, .light .sub, .light .num, .light .mark { text-shadow: 0 2px 6px rgba(0,0,0,.35), 0 4px 34px rgba(0,0,0,.55); }
.num { position: absolute; top: 300px; left: 0; right: 60px; text-align: center; font-size: 34px; font-weight: 700; letter-spacing: .18em; opacity: .8; }
.mark { position: absolute; bottom: 560px; left: 0; right: 60px; text-align: center; font-size: 30px; font-weight: 700; letter-spacing: .06em; opacity: .7; }
.hook { font-family: Lora, serif; font-weight: 600; font-size: 104px; line-height: 1.1; letter-spacing: -.015em; }
.sub { margin-top: 56px; font-size: 44px; font-weight: 700; opacity: .92; }
.pill { display: inline-block; white-space: nowrap; margin: 60px auto 0; padding: 26px 40px; border-radius: 80px; font-size: 36px; font-weight: 800; background: rgba(255,255,255,.88); color: #4b3a8f; }
.brand { background: linear-gradient(160deg, #667eea 0%, #764ba2 100%); color: #fff; }
.cta img { width: 260px; height: 260px; border-radius: 58px; margin: 0 auto 60px; box-shadow: 0 24px 60px rgba(0,0,0,.3); }
.cta .hook { font-size: 92px; }
.cta .sub { font-size: 46px; }
/* before/after reframe card */
.old { font-family: Nunito, sans-serif; font-size: 50px; font-weight: 800; opacity: .85; text-decoration: line-through; text-decoration-thickness: 4px; margin-bottom: 30px; }
.lbl { font-size: 32px; font-weight: 800; letter-spacing: .16em; text-transform: uppercase; opacity: .7; margin-bottom: 18px; }
.instead { font-size: 32px; font-weight: 800; letter-spacing: .16em; text-transform: uppercase; opacity: .7; margin: 50px 0 22px; }
/* lock screen slide (full-bleed phone screenshot look) */
.lock { color: #fff; text-align: center; }
.lock .date { position: absolute; top: 250px; left: 0; right: 0; font-size: 46px; font-weight: 700; opacity: .9; }
.lock .time { position: absolute; top: 290px; left: 0; right: 0; font-family: Nunito, sans-serif; font-size: 300px; font-weight: 300; line-height: 1; letter-spacing: -.02em; opacity: .9; }
.lock .widget { position: absolute; top: 700px; left: 150px; right: 150px; text-align: left; }
.lock .widget .cat { font-size: 36px; font-weight: 800; opacity: .75; margin-bottom: 10px; }
.lock .widget .t { font-size: 56px; font-weight: 700; line-height: 1.22; }
.lock .note { position: absolute; top: 1080px; left: 70px; right: 70px; display: flex; gap: 26px; align-items: center; text-align: left; padding: 28px 30px; border-radius: 44px; background: rgba(255,255,255,.2); backdrop-filter: blur(20px); }
.lock .note img { width: 92px; height: 92px; border-radius: 22px; }
.lock .note b { display: block; font-size: 36px; } .lock .note span { font-size: 34px; opacity: .9; }
.lock .note i { position: absolute; right: 34px; top: 28px; font-style: normal; font-size: 28px; opacity: .7; }
.lock .bubble { position: absolute; top: 1290px; left: 0; right: 60px; text-align: center; }
.lock .bubble span { display: inline-block; background: #fff; color: #111; font-size: 44px; font-weight: 800; padding: 16px 28px; border-radius: 16px; }
.lock .num { top: 200px; }
`;

function slide(j) {
  const b = j.bg;
  const bg = b ? `background-image:url('file://${pins}/themes/${b.image}');color:${b.text}` : "";
  const light = b && /^#?f{6}$/i.test(b.text.replace("#", "")) ? " light" : "";
  const dim = b ? `<div class="dim" style="background:rgba(0,0,0,${b.dim})"></div>` : "";
  if (j.kind === "cover")
    return `<div class="s${light}" style="${bg}">${dim}<div class="safe"><div class="hook">${esc(j.hook)}</div><div class="sub">${esc(j.sub)}</div></div></div>`;
  if (j.kind === "lock") {
    const words = j.text.length > 60 ? ' style="font-size:48px"' : "";
    return `<div class="s lock" style="background-image:url('file://${pins}/themes/${b.image}')"><div class="dim" style="background:rgba(0,0,0,${Math.max(b.dim, 0.25)})"></div>
      <div class="date">${esc(j.day)}</div><div class="time">${j.time}</div>
      <div class="widget"><div class="cat">&#9829; Daily Affirmations</div><div class="t"${words}>${esc(j.text)}</div></div>
      <div class="note"><img src="file://${root}/app-icon.png"><div><b>Daily Affirmations</b><span>Your affirmation for today is ready</span></div><i>now</i></div>
      <div class="bubble"><span>${esc(j.bubble)}</span></div></div>`;
  }
  if (j.kind === "reframe")
    return `<div class="s${light}" style="${bg}">${dim}<div class="num">${j.n} / ${j.of}</div><div class="safe"><div class="lbl">Instead of</div><div class="old">“${esc(j.old)}”</div><div class="instead">Try</div><div class="q ${b.font}${j.text.length > 52 ? " long" : ""}">${esc(j.text)}</div></div><div class="mark">Daily Affirmations</div></div>`;
  if (j.kind === "card")
    return `<div class="s${light}" style="${bg}">${dim}<div class="num">${j.n} / ${j.of}</div><div class="safe"><div class="q ${b.font}${j.text.length > 52 ? " long" : ""}">${esc(j.text)}</div></div><div class="mark">Daily Affirmations</div></div>`;
  return `<div class="s brand cta"><div class="safe"><img src="file://${root}/app-icon.png"><div class="hook">${esc(j.hook)}</div><div class="sub">${esc(j.sub)}</div><div><span class="pill">${esc(j.pill || "Link in bio")}</span></div></div></div>`;
}

(async () => {
  const jobs = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
  const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium" }).catch(() => chromium.launch());
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 } });
  const tmp = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "tiktok-")), "s.html");
  for (const j of jobs) {
    fs.writeFileSync(tmp, `<!doctype html><html><head><meta charset="utf-8"><style>${css}</style></head><body>${slide(j)}</body></html>`);
    await page.goto("file://" + tmp, { waitUntil: "load" });
    await page.evaluate(() => document.fonts.ready);
    const over = await page.evaluate(() => { const s = document.querySelector(".safe") || document.querySelector(".widget"); if (!s) return false; if (s.classList.contains("widget")) return s.getBoundingClientRect().bottom > 1060; return s.scrollHeight > s.clientHeight + 2; });
    if (over) { console.error("TEXT OVERFLOW: " + j.out); process.exitCode = 2; }
    await page.screenshot({ path: j.out, type: "jpeg", quality: 80 });
  }
  await browser.close();
})();
