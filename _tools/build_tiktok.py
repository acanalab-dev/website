#!/usr/bin/env python3
"""Build daily TikTok photo carousels for Daily Affirmations.

  python3 _tools/build_tiktok.py            # make sure a post exists for today and the next 6 days
  python3 _tools/build_tiktok.py --days 1   # only today

Each post is 7 slides (1080x1920): a hook cover, 5 affirmations from one guide on the
app's own card themes, and an App Store slide. Slides go to
dailyaffirmationsapp/tiktok/<YYYY-MM-DD>/<n>.jpg, the post list (caption, hashtags,
slide urls) to dailyaffirmationsapp/tiktok/posts.json, and a phone-friendly page to
dailyaffirmationsapp/tiktok/index.html (noindex, blocked in robots.txt) where Jurica
saves the slides to Photos and copies the caption. State lives in _tools/seo/tiktok.json.

Guides are used least recently first, never twice in a row, and an affirmation is never
used twice on TikTok. Existing posts are never changed.
"""

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dailyaffirmationsapp"
SRC = APP / "guides" / "_src"
OUT = APP / "tiktok"
STATE = ROOT / "_tools" / "seo" / "tiktok.json"
SITE = "https://acanalab.com"
THEMES = json.loads((ROOT / "_tools" / "pins" / "themes" / "themes.json").read_text())
DARK = [t for t in THEMES if t["text"].lower() == "#ffffff" and t["dim"] >= 0.1]
SLIDES = 5

# Per guide: cover hooks (rotated per use) and topic hashtags. Guides not listed are skipped.
HOOKS = {
    "morning-affirmations": (["5 affirmations to read before you check your phone", "say these before your coffee", "your morning reset in 5 sentences"], ["morningaffirmations", "morningroutine"]),
    "self-love-affirmations": (["5 things you need to hear today", "read this if you've been hard on yourself", "say these to yourself like you mean it"], ["selflove", "selfloveaffirmations"]),
    "affirmations-for-anxiety": (["for when your mind won't slow down", "5 affirmations for anxious days", "read these slowly. breathe between each one."], ["anxietyrelief", "calm"]),
    "affirmations-for-stress": (["for the days that feel like too much", "5 affirmations for a stressful week", "read this when everything is loud"], ["stressrelief", "calm"]),
    "affirmations-for-confidence": (["5 affirmations for your confidence era", "read these before the big moment", "you are more capable than you think"], ["confidence", "selfbelief"]),
    "affirmations-for-success": (["5 affirmations for the goals you keep quiet about", "say these while you work on your dreams", "affirmations for your next chapter"], ["success", "goals"]),
    "gratitude-affirmations": (["5 affirmations to notice the good again", "for when you forget how far you've come", "a tiny gratitude reset"], ["gratitude", "grateful"]),
    "affirmations-for-sleep": (["read these before you sleep tonight", "5 affirmations to quiet your mind at night", "for the nights your brain won't switch off"], ["sleep", "nightroutine"]),
    "affirmations-for-work": (["5 affirmations for a hard day at work", "read this before your next meeting", "for Monday you"], ["worklife", "worklifebalance"]),
    "positive-affirmations-for-kids": (["5 affirmations to say with your kids", "what I want my kids to hear every day", "bedtime words for little ones"], ["momlife", "parenting"]),
    "affirmations-for-healing": (["for the days you're still healing", "5 gentle affirmations for hard times", "healing isn't linear. read this."], ["healing", "healingjourney"]),
    "short-positive-affirmations": (["5 short affirmations you can actually remember", "tiny sentences, big difference", "pick one for today"], ["positivevibes", "mindset"]),
    "affirmations-for-relationships": (["5 affirmations for love and connection", "read this if you want a calmer relationship", "affirmations for the love you deserve"], ["relationships", "love"]),
    "abundance-affirmations": (["5 abundance affirmations for this month", "say these and notice what shows up", "affirmations for an abundant mindset"], ["abundance", "manifestation"]),
    "affirmations-for-depression": (["for the heavy days", "5 gentle affirmations for when it's hard", "you don't have to feel better all at once"], ["gentlereminder", "selfcompassion"]),
    "affirmations-for-self-esteem": (["5 affirmations that actually feel true", "read this if you don't feel enough", "affirmations for your self-worth"], ["selfesteem", "selfworth"]),
    "money-affirmations": (["5 money affirmations that feel realistic", "affirmations for a calmer money mindset", "say these before you check your bank app"], ["moneymindset", "financialfreedom"]),
    "affirmations-for-women": (["5 affirmations every woman needs to hear", "for the woman who does it all", "a reminder for you, sis"], ["womenempowerment", "selfworth"]),
    "affirmations-for-motivation": (["read this when you can't get started", "5 affirmations to get you moving", "for the days motivation won't show up"], ["motivation", "mindset"]),
    "do-affirmations-work": (["5 affirmations your brain will actually believe", "affirmations that don't feel fake", "if affirmations feel cringe, try these"], ["mindset", "selfgrowth"]),
    "how-to-make-affirmations-a-habit": (["5 affirmations to say every single day", "start your daily affirmation habit with these", "one minute a day, 5 sentences"], ["dailyhabits", "morningroutine"]),
    "affirmations-for-new-beginnings": (["5 affirmations for a fresh start", "read this before your new chapter", "it's not too late to begin again"], ["newbeginnings", "freshstart"]),
}
SUBS = ["save this for later", "which one do you need today?", "swipe slowly", "screenshot your favorite"]
BASE_TAGS = ["affirmations", "dailyaffirmations", "positiveaffirmations", "selfcare"]


def affirmations(slug):
    p = SRC / f"{slug}.html"
    if not p.exists():
        return []
    text = p.read_text()
    return [html.unescape(re.sub(r"<[^>]+>", "", li)).strip()
            for block in re.findall(r'<ol class="list">(.*?)</ol>', text, re.S)
            for li in re.findall(r"<li>(.*?)</li>", block, re.S)]


def words(t):
    return set(re.findall(r"[a-z']+", t.lower())) - {"i", "am", "a", "the", "to", "my", "and", "is", "of", "it", "i'm", "me"}


def near_dup(t, others):
    w = words(t)
    return any(len(w & words(o)) / max(1, len(w | words(o))) > 0.6 for o in others)


def pick(seed, pool, n):
    """n items spread through pool, starting at a seed-dependent offset."""
    if len(pool) <= n:
        return pool
    off = int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(pool)
    step = len(pool) / n
    return [pool[(off + int(i * step)) % len(pool)] for i in range(n)]


def themes_for(seed, n):
    off = int(hashlib.md5(seed.encode()).hexdigest(), 16)
    out, i = [], 0
    while len(out) < n:
        t = THEMES[(off + i * 7) % len(THEMES)]
        if t not in out:
            out.append(t)
        i += 1
    return out


def make_post(date, state):
    used_texts = {t for p in state for t in p["texts"]}
    last_used = {}
    for p in state:
        last_used[p["slug"]] = max(last_used.get(p["slug"], ""), p["date"])
    prev = max(state, key=lambda p: p["date"])["slug"] if state else None
    order = sorted(HOOKS, key=lambda s: (last_used.get(s, ""), list(HOOKS).index(s)))
    for slug in order:
        if slug == prev:
            continue
        pool = []
        for t in affirmations(slug):
            if t not in used_texts and 14 <= len(t) <= 80 and not near_dup(t, pool):
                pool.append(t)
        if len(pool) < SLIDES:
            continue
        texts = pick(date + slug, pool, SLIDES)
        uses = sum(1 for p in state if p["slug"] == slug)
        hooks, tags = HOOKS[slug]
        hook = hooks[uses % len(hooks)]
        sub = SUBS[(len(state)) % len(SUBS)]
        hashtags = BASE_TAGS + tags
        caption = (f"{hook[0].upper() + hook[1:]} 🤍\n\n"
                   "Which one do you need today? Save this for when you need it.\n\n"
                   "A new affirmation every morning in the Daily Affirmations app, free on the App Store (link in bio).\n\n"
                   + " ".join("#" + h for h in hashtags))
        return {"date": date, "slug": slug, "hook": hook, "sub": sub, "texts": texts,
                "caption": caption, "posted": False}
    return None


def render(post):
    d = OUT / post["date"]
    d.mkdir(parents=True, exist_ok=True)
    seed = post["date"] + post["slug"]
    cover_bg = DARK[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(DARK)]
    cards = themes_for(seed, SLIDES + 1)
    cards = [t for t in cards if t != cover_bg][:SLIDES]
    jobs = [{"out": str(d / "1.jpg"), "kind": "cover", "bg": cover_bg, "hook": post["hook"], "sub": post["sub"]}]
    for i, (t, bg) in enumerate(zip(post["texts"], cards)):
        jobs.append({"out": str(d / f"{i + 2}.jpg"), "kind": "card", "bg": bg, "text": t, "n": i + 1, "of": SLIDES})
    jobs.append({"out": str(d / f"{SLIDES + 2}.jpg"), "kind": "cta",
                 "hook": "Get one like this every morning", "sub": "Daily Affirmations · free on the App Store"})
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(jobs, f)
    env = dict(os.environ, NODE_PATH=subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip())
    r = subprocess.run(["node", str(ROOT / "_tools" / "tiktok" / "render.js"), f.name], env=env)
    os.unlink(f.name)
    if r.returncode:
        sys.exit(f"render failed for {post['date']} (exit {r.returncode})")
    post["slides"] = [f"{SITE}/dailyaffirmationsapp/tiktok/{post['date']}/{i}.jpg" for i in range(1, SLIDES + 3)]


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>TikTok posts | Daily Affirmations</title>
<link rel="icon" href="/favicon.svg">
<style>
:root { color-scheme: light dark; --bg:#f6f4fb; --card:#fff; --ink:#1f1a33; --mute:#6b6584; --brand:#6a5acd; }
@media (prefers-color-scheme: dark) { :root { --bg:#111018; --card:#1c1a26; --ink:#eeeaf8; --mute:#9a94b2; } }
* { box-sizing: border-box; }
body { margin:0; font: 16px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); }
main { max-width: 760px; margin: 0 auto; padding: 20px 16px 60px; }
h1 { font-size: 24px; margin: 4px 0 4px; } .lead { color:var(--mute); margin:0 0 18px; font-size:14px; }
.post { background:var(--card); border-radius:18px; padding:16px; margin:0 0 18px; box-shadow:0 2px 10px rgba(0,0,0,.05); }
.post.done { opacity:.55; }
.head { display:flex; justify-content:space-between; align-items:baseline; gap:10px; }
.head h2 { font-size:17px; margin:0; } .tag { font-size:12px; font-weight:700; padding:3px 9px; border-radius:20px; background:#ece8ff; color:var(--brand); white-space:nowrap; }
.today .tag { background:var(--brand); color:#fff; }
.strip { display:flex; gap:8px; overflow-x:auto; margin:12px -16px; padding:0 16px; scroll-snap-type:x mandatory; }
.strip a { flex:0 0 31%; max-width:150px; scroll-snap-align:start; } .strip img { width:100%; border-radius:10px; display:block; aspect-ratio:9/16; object-fit:cover; background:#ddd; }
pre { white-space:pre-wrap; font:inherit; font-size:14px; background:var(--bg); border-radius:12px; padding:12px; margin:0 0 12px; }
.btns { display:flex; flex-wrap:wrap; gap:8px; }
button { font:inherit; font-weight:650; border:0; border-radius:24px; padding:10px 16px; background:var(--brand); color:#fff; cursor:pointer; }
button.alt { background:transparent; color:var(--brand); box-shadow: inset 0 0 0 1.5px var(--brand); }
details { margin-top: 26px; color:var(--mute); font-size:14px; } details li { margin: 4px 0; }
</style></head><body><main>
<h1>TikTok posts</h1>
<p class="lead">One photo carousel a day. On your phone: tap <b>Save slides</b> (then "Save Images"), tap <b>Copy caption</b>, then in TikTok tap + › Photo, pick the 7 slides in order, add a trending sound, paste the caption and post.</p>
<div id="posts"></div>
<details><summary>Tips</summary><ul>
<li>Post between 18:00 and 21:00 Zagreb time (morning in the US).</li>
<li>Pick a calm trending sound from TikTok's suggestions, low volume is fine.</li>
<li>On a computer you can schedule several days at once in TikTok Studio (tiktok.com/tiktokstudio › Upload › Schedule).</li>
</ul></details>
</main>
<script>
const POSTS = __POSTS__;
const today = new Date().toLocaleDateString("en-CA", { timeZone: "Europe/Zagreb" });
const done = JSON.parse(localStorage.getItem("ttDone") || "{}");
const el = document.getElementById("posts");
const fmt = (d) => new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const list = POSTS.filter(p => p.date >= today).concat(POSTS.filter(p => p.date < today).reverse());
list.forEach(p => {
  const s = document.createElement("section");
  s.className = "post" + (p.date === today ? " today" : "") + (done[p.date] ? " done" : "");
  const label = p.date === today ? "Today" : p.date < today ? "Past" : "Upcoming";
  s.innerHTML = `<div class="head"><h2>${fmt(p.date)} · ${p.hook}</h2><span class="tag">${done[p.date] ? "Posted" : label}</span></div>
    <div class="strip">${p.slides.map((u, i) => `<a href="${u}" target="_blank"><img loading="lazy" src="${u}" alt="Slide ${i + 1}"></a>`).join("")}</div>
    <pre></pre><div class="btns"><button data-a="save">Save slides</button><button data-a="copy">Copy caption</button><button class="alt" data-a="done">${done[p.date] ? "Not posted" : "Mark posted"}</button></div>`;
  s.querySelector("pre").textContent = p.caption;
  s.querySelector(".btns").addEventListener("click", async (e) => {
    const a = e.target.dataset.a, b = e.target;
    if (a === "copy") { await navigator.clipboard.writeText(p.caption); b.textContent = "Copied"; setTimeout(() => b.textContent = "Copy caption", 1500); }
    if (a === "done") { done[p.date] = !done[p.date]; localStorage.setItem("ttDone", JSON.stringify(done)); location.reload(); }
    if (a === "save") {
      b.textContent = "Preparing…";
      try {
        const files = await Promise.all(p.slides.map(async (u, i) => new File([await (await fetch(u)).blob()], `${p.date}-${i + 1}.jpg`, { type: "image/jpeg" })));
        if (navigator.canShare && navigator.canShare({ files })) await navigator.share({ files });
        else files.forEach(f => { const a = document.createElement("a"); a.href = URL.createObjectURL(f); a.download = f.name; a.click(); });
      } catch (err) {}
      b.textContent = "Save slides";
    }
  });
  el.appendChild(s);
});
</script></body></html>
"""


def write_outputs(state):
    public = [{k: p[k] for k in ("date", "hook", "caption", "slides")} for p in sorted(state, key=lambda p: p["date"])]
    (OUT / "posts.json").write_text(json.dumps(public, indent=2, ensure_ascii=False) + "\n")
    # The page uses relative slide paths so it also works on a local preview.
    recent = [dict(p, slides=[u.split("/tiktok/", 1)[1] for u in p["slides"]]) for p in public[-30:]]
    (OUT / "index.html").write_text(PAGE.replace("__POSTS__", json.dumps(recent, ensure_ascii=False).replace("</", "<\\/")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="make sure posts exist for today and the next N-1 days")
    args = ap.parse_args()
    state = json.loads(STATE.read_text()) if STATE.exists() else []
    have = {p["date"] for p in state}
    today = dt.datetime.now(ZoneInfo("Europe/Zagreb")).date()
    made = []
    for k in range(args.days):
        date = (today + dt.timedelta(days=k)).isoformat()
        if date in have:
            continue
        post = make_post(date, state)
        if not post:
            print(f"No guide has {SLIDES} unused affirmations left for {date}")
            break
        render(post)
        state.append(post)
        made.append(post)
        STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    OUT.mkdir(exist_ok=True)
    write_outputs(state)
    if not made:
        print("No new posts")
    for p in made:
        print(f"{p['date']}  {p['slug']}  \"{p['hook']}\"")


if __name__ == "__main__":
    main()
