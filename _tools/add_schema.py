#!/usr/bin/env python3
"""Add/refresh JSON-LD on the homepage (creator offer) and the Daily Affirmations app page.

Idempotent: replaces the block between <!-- schema:start --> and <!-- schema:end -->.
The homepage FAQ schema is generated from its <details><summary> FAQ, so rerun after editing it.
"""
import html, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://acanalab.com"
ORG = {"@type": "Organization", "@id": f"{SITE}/#org", "name": "acanalab", "url": f"{SITE}/",
       "logo": f"{SITE}/app-icon.png", "email": "support@acanalab.com"}


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def inject(path, graph):
    p = ROOT / path
    t = p.read_text()
    block = ('<!-- schema:start -->\n<script type="application/ld+json">\n'
             + json.dumps({"@context": "https://schema.org", "@graph": graph}, indent=1, ensure_ascii=False)
             + "\n</script>\n<!-- schema:end -->\n")
    if "<!-- schema:start -->" in t:
        t = re.sub(r"<!-- schema:start -->.*?<!-- schema:end -->\n", lambda m: block, t, flags=re.S)
    else:
        t = t.replace("</head>", block + "</head>", 1)
    p.write_text(t)


home = (ROOT / "index.html").read_text()
faq = [{"@type": "Question", "name": text(q), "acceptedAnswer": {"@type": "Answer", "text": text(a)}}
       for q, a in re.findall(r"<details>\s*<summary>(.*?)</summary>\s*(.*?)</details>", home, re.S)]
inject("index.html", [
    ORG,
    {"@type": "Service", "@id": f"{SITE}/#service", "name": "White-label affirmations app for creators",
     "serviceType": "White-label iPhone app for creators and influencers",
     "description": ("acanalab builds and publishes a fully branded daily affirmations iPhone app for "
                     "creators and influencers, under the creator's own Apple developer account. Two options: Pay once, "
                     "a one-time fee ($1,999 until February 28 for the first 5 creators, then $2,999), where the creator keeps 100% of sales; "
                     "or Partner, with no setup fee, where the creator keeps 70% of net subscription sales, paid by Apple monthly. "
                     "A passive income stream that fits wellness, mindset and lifestyle audiences."),
     "provider": {"@id": f"{SITE}/#org"}, "url": f"{SITE}/", "areaServed": "Worldwide",
     "audience": {"@type": "Audience", "audienceType": "Content creators, influencers, coaches"},
     "offers": [
         {"@type": "Offer", "name": "Pay once", "price": "2999", "priceCurrency": "USD",
          "description": "One-time fee; the creator keeps 100% of sales. $1,999 until February 28 for the first 5 creators, then $2,999. Paid only once the app is live on the App Store. Includes the app, the App Store launch and 3 months of fixes; new features and new apps quoted separately. The creator pays Apple's developer account, $99 a year."},
         {"@type": "Offer", "name": "Partner", "price": "0", "priceCurrency": "USD",
          "description": "No setup fee; revenue share on subscription sales. The creator pays Apple's developer account, $99 a year."}]},
    {"@type": "WebPage", "@id": f"{SITE}/#webpage", "url": f"{SITE}/", "name": "Branded Affirmations App for Creators and Influencers",
     "about": {"@id": f"{SITE}/#service"}, "publisher": {"@id": f"{SITE}/#org"}},
    {"@type": "FAQPage", "mainEntity": faq},
])

inject("dailyaffirmationsapp/index.html", [
    ORG,
    {"@type": "MobileApplication", "@id": f"{SITE}/dailyaffirmationsapp/#app", "name": "Daily Affirmations",
     "operatingSystem": "iOS", "applicationCategory": "LifestyleApplication",
     "url": f"{SITE}/dailyaffirmationsapp/",
     "installUrl": "https://apps.apple.com/app/id6809586170",
     "sameAs": ["https://apps.apple.com/app/id6809586170", "https://www.pinterest.com/getdailyaffirmationsapp/", "https://www.tiktok.com/@getaffirmationsapp"],
     "image": f"{SITE}/dailyaffirmationsapp/og-image.jpg",
     "description": ("Daily Affirmations is a free iPhone app with fresh positive affirmations every day, "
                     "streaks, gentle reminders, Home Screen and Lock Screen widgets and shareable cards. "
                     "Free with no time limit; Premium adds widgets, up to 30 affirmations a day, every category, every photo style and unlimited favorites."),
     "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
     "publisher": {"@id": f"{SITE}/#org"}},
])
print(f"homepage FAQ items: {len(faq)}")
