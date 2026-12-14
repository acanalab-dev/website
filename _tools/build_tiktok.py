#!/usr/bin/env python3
"""Build daily TikTok photo carousels for Daily Affirmations.

  python3 _tools/build_tiktok.py            # make sure posts exist for today and the next 6 days
  python3 _tools/build_tiktok.py --days 1   # only today

Each post is 7 slides (1080x1920): a hook cover, 5 affirmations (or before/after
reframes) on the app's own card themes, with slide 3 shown on a lock screen so the app
appears inside the content, and a soft App Store slide. Slides go to
dailyaffirmationsapp/tiktok/<id>/<n>.jpg, the post list (caption, slide urls) to
dailyaffirmationsapp/tiktok/posts.json, and a phone-friendly page to
dailyaffirmationsapp/tiktok/index.html (noindex, blocked in robots.txt) where Jurica
saves the slides to Photos, copies the caption, marks posts as posted or skips weak ones.
State lives in _tools/seo/tiktok.json.

Topics, hooks and reframes live in _tools/tiktok/angles.json. Each post takes the least
recently used topic (never twice in a row) and the next angle in ROTATION. One post a
day until TWO_A_DAY_FROM, then two (ids <date> and <date>-2). An affirmation or reframe
is never used twice. Existing posts are never changed.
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
TOPICS = json.loads((ROOT / "_tools" / "tiktok" / "angles.json").read_text())["topics"]
# Week 1 analytics (2026-12-13): list posts got the most views (250-514), but before/after reframes got the
# best like rate (up to 7.5% vs ~1%); their low views came with grey covers, which are no longer used.
# So: 2 reframes in 8, the rest list posts.
ROTATION = ["curiosity", "reframe", "relatable", "pain", "curiosity", "question", "reframe", "relatable"]
# Night content won (top post: sleep; top search: "night affirmation before bed"), so the evening post
# (slot 2) picks a night topic first when one is free.
NIGHT = ["sleep", "anxiety", "hard-days"]
# Warm, colourful photo covers beat grey/black-and-white ones (top 5 covers: lavender, mist, blossoms).
COVER_IDS = ["lavenderSunset", "mistyField", "vintageBloom", "pastelPeaks", "milkyWay", "blueHour", "starlight"]
TWO_A_DAY_FROM = "2026-12-08"  # 2 a day (Jurica posts twice a day since 2026-12-08)
REFRAME_HOOKS = ["things I stopped saying to myself", "what I say to myself instead now",
                 "5 thoughts I replaced and it changed everything", "stop saying these to yourself. say this instead",
                 "my self-talk glow up in 5 sentences", "if you say any of these to yourself, read this",
                 "the 5 sentences I had to unlearn", "say this instead of that",
                 "5 thoughts that kept me small, and what I say now", "the way you talk to yourself matters. try this"]
SUBS = {"relatable": "comment the one you needed", "pain": "read till the end", "curiosity": "save this for later",
        "question": "comment your number", "reframe": "which one do you say?"}
QUESTIONS = {
    "relatable": "Which one hit you the hardest? Tell me the number.",
    "pain": "Which one do you need to hear the most right now?",
    "curiosity": "Which one are you keeping? Comment the number.",
    "question": "Comment the number you picked.",
    "reframe": "Which one do you catch yourself saying the most?",
}
# Personal TikTok account (Jurica, 2026-12-06): no clickable bio link without business
# verification or 1,000 followers, so posts point to an App Store search instead.
STORE_CTA = "Daily Affirmations: Self Worth"
STORE_SUB = "Search on the App Store"
CAPTION_CTA = 'search "Daily Affirmations: Self Worth" on the App Store'
# Pinned comment for every post (Jurica's wording, 2026-12-06). No URL: TikTok hides link comments.
COMMENT = "The app is Daily Affirmations: Self Worth on the App Store \u2764\ufe0f a new affirmation every day on your phone"
BASE_TAGS = ["affirmations", "dailyaffirmations", "positiveaffirmations", "selfcare"]
SLUG_TOPIC = {g: t for t, d in TOPICS.items() for g in d["guides"]}


def pid_of(p):
    return p.get("id", p["date"])


def topic_of(p):
    return p.get("topic") or SLUG_TOPIC.get(p.get("slug"), p.get("slug"))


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


def content_for(topic, angle, state, seed):
    """5 slide items: affirmation strings, or [old, new] reframe pairs. None if too few are left."""
    if angle == "reframe":
        used = {tuple(x) for p in state for x in p.get("reframes", [])}
        pool = [r for r in TOPICS[topic]["reframes"] if tuple(r) not in used]
        return pool[:SLIDES] if len(pool) >= SLIDES else None
    used = {t for p in state for t in p.get("texts", [])}
    pool = []
    for slug in TOPICS[topic]["guides"]:
        for t in affirmations(slug):
            if t not in used and 14 <= len(t) <= 80 and not near_dup(t, pool):
                pool.append(t)
    return pick(seed, pool, SLIDES) if len(pool) >= SLIDES else None


def choose_hook(topic, angle, state):
    if angle == "reframe":
        count = {h: sum(1 for p in state if p.get("hook") == h) for h in REFRAME_HOOKS}
        return min(REFRAME_HOOKS, key=lambda h: (count[h], REFRAME_HOOKS.index(h)))
    options = TOPICS[topic]["hooks"].get(angle) or TOPICS[topic]["hooks"]["relatable"]
    count = {h: sum(1 for p in state if p.get("hook") == h) for h in options}
    return min(options, key=lambda h: (count[h], options.index(h)))


def make_post(pid, date, state):
    # Least recently created topic first; never the topic of a post on the same or a neighboring day.
    last = {topic_of(p): i for i, p in enumerate(state)}
    d = dt.date.fromisoformat(date)
    near = {(d + dt.timedelta(days=k)).isoformat() for k in (-1, 0, 1)}
    blocked = {topic_of(p) for p in state if p["date"] in near}
    evening = pid.endswith("-2")
    topics = sorted(TOPICS, key=lambda t: (t in blocked, not (evening and t in NIGHT), last.get(t, -1), list(TOPICS).index(t)))
    prev = None
    want = ROTATION[len(state) % len(ROTATION)]
    for angle in dict.fromkeys([want, "relatable"]):
        for topic in topics:
            if topic == prev:
                continue
            items = content_for(topic, angle, state, pid + topic)
            if not items:
                continue
            hook = choose_hook(topic, angle, state)
            caption = (f"{hook[0].upper() + hook[1:]} 🤍\n\n{QUESTIONS[angle]}\n\n"
                       f"I get a new one every day on my lock screen from the Daily Affirmations app ({CAPTION_CTA}).\n\n"
                       + " ".join("#" + h for h in BASE_TAGS + TOPICS[topic]["tags"]))
            post = {"id": pid, "date": date, "topic": topic, "angle": angle, "hook": hook,
                    "sub": SUBS[angle], "caption": caption, "texts": [], "posted": False}
            post["reframes" if angle == "reframe" else "texts"] = items
            return post
    return None


def render(post):
    d = OUT / post["id"]
    d.mkdir(parents=True, exist_ok=True)
    seed = post["id"] + post["topic"]
    h = int(hashlib.md5(seed.encode()).hexdigest(), 16)
    covers = [next(t for t in THEMES if t["id"] == i) for i in COVER_IDS]
    n = dt.date.fromisoformat(post["date"]).toordinal() * 2 + (1 if post["id"].endswith("-2") else 0)
    cover_bg = covers[(n * 3) % len(covers)]  # steps through every cover, two posts a day never share one
    lock_bg = DARK[(h // 7) % len(DARK)]
    if lock_bg == cover_bg:
        lock_bg = DARK[(DARK.index(cover_bg) + 1) % len(DARK)]
    cards = [t for t in themes_for(seed, SLIDES + 2) if t not in (cover_bg, lock_bg)][:SLIDES]
    jobs = [{"out": str(d / "1.jpg"), "kind": "cover", "bg": cover_bg, "hook": sentence_case(post["hook"]), "sub": sentence_case(post["sub"])}]
    items = post.get("reframes") or post["texts"]
    for i, (item, bg) in enumerate(zip(items, cards)):
        old, new = item if post.get("reframes") else (None, item)
        new = sentence_case(new)
        old = old and sentence_case(old)
        job = {"out": str(d / f"{i + 2}.jpg"), "n": i + 1, "of": SLIDES, "bg": bg, "text": new, "old": old,
               "kind": "reframe" if old else "card"}
        if i == 1:  # slide 3: the affirmation on a lock screen widget
            night = post["topic"] == "sleep" or re.search(r"\b(tonight|sleep|night|bed|dream)", new, re.I)
            job.update(kind="lock", bg=lock_bg, time="22:41" if night else "7:41", bubble="This one lives on my lock screen now",
                       day=dt.date.fromisoformat(post["date"]).strftime("%A %-d %B"))
        jobs.append(job)
    jobs.append({"out": str(d / f"{SLIDES + 2}.jpg"), "kind": "cta",
                 "hook": "Get one like this every day", "sub": STORE_SUB, "pill": STORE_CTA})
    check_case(jobs)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(jobs, f)
    env = dict(os.environ, NODE_PATH=subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip())
    r = subprocess.run(["node", str(ROOT / "_tools" / "tiktok" / "render.js"), f.name], env=env)
    os.unlink(f.name)
    if r.returncode:
        sys.exit(f"render failed for {post['id']} (exit {r.returncode})")
    post["slides"] = [f"{SITE}/dailyaffirmationsapp/tiktok/{post['id']}/{i}.jpg" for i in range(1, SLIDES + 3)]


def sentence_case(text):
    """Text on the images (Jurica, 2026-12-14): every sentence starts with a capital letter and "i" is "I".
    Hooks and reframes stay lowercase in angles.json (TikTok style for captions); the slides fix them here."""
    text = re.sub(r"\bi\b", "I", text.strip())
    text = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


def check_case(jobs):
    """Fail the run if any image text has a sentence that starts with a lowercase letter."""
    for j in jobs:
        for k in ("hook", "sub", "text", "old", "bubble", "pill"):
            t = j.get(k)
            if t and (re.search(r"(^|[.!?]\s+)[a-z]", t) or re.search(r"\bi\b", t)):
                sys.exit(f"CASE ERROR in {j['out']} ({k}): {t!r}")


PAGE = (Path(__file__).resolve().parent / "tiktok" / "page.html")


def write_outputs(state):
    public = []
    for p in sorted(state, key=lambda p: (p["date"], pid_of(p))):
        public.append({"id": pid_of(p), "date": p["date"], "slot": 2 if pid_of(p).endswith("-2") else 1,
                       "hook": p["hook"], "angle": p.get("angle", "relatable"), "caption": p["caption"], "comment": COMMENT,
                       "slides": p["slides"]})
    (OUT / "posts.json").write_text(json.dumps(public, indent=2, ensure_ascii=False) + "\n")
    # The page uses relative slide paths so it also works on a local preview.
    recent = [dict(p, slides=[u.split("/tiktok/", 1)[1] for u in p["slides"]]) for p in public[-40:]]
    (OUT / "index.html").write_text(PAGE.read_text().replace("__POSTS__", json.dumps(recent, ensure_ascii=False).replace("</", "<\\/")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="make sure posts exist for today and the next N-1 days")
    ap.add_argument("--rerender", nargs="*", default=[], help="render these existing post ids again (same text)")
    args = ap.parse_args()
    state = json.loads(STATE.read_text()) if STATE.exists() else []
    for p in state:
        if pid_of(p) in args.rerender:
            render(p)
            print(f"re-rendered {pid_of(p)}")
    have = {pid_of(p) for p in state}
    today = dt.datetime.now(ZoneInfo("Europe/Zagreb")).date()
    made = []
    for k in range(args.days):
        date = (today + dt.timedelta(days=k)).isoformat()
        for pid in [date] + ([date + "-2"] if date >= TWO_A_DAY_FROM else []):
            if pid in have:
                continue
            post = make_post(pid, date, state)
            if not post:
                print(f"No topic has {SLIDES} unused affirmations or reframes left for {pid}")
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
        print(f"{p['id']:<13} {p['topic']:<11} {p['angle']:<10} \"{p['hook']}\"")


if __name__ == "__main__":
    main()
