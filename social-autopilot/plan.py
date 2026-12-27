"""Puts a new weekly plan into the app: checks it, keeps the old week in history, then swaps it in.
   python plan.py <company> <new-plan.json>
The running app notices the new plan by itself within about 20 seconds.
"""
import json, re, shutil, sys
from datetime import date
from pathlib import Path
import maker

KINDS = {"hook", "point", "show", "clip", "cta"}
PLATFORMS = {"facebook", "instagram", "tiktok"}


def problems(company, plan):
    bad, seen = [], set()
    if not plan.get("label") or not plan.get("posts"):
        return ["The plan needs a label and at least one post."]
    for p in plan["posts"]:
        i = str(p.get("id", ""))
        def say(text): bad.append(f"{i or 'post without id'}: {text}")
        if not re.fullmatch(r"\d{4}-\d\d-\d\d-[a-z0-9-]+", i) or not i.startswith(str(p.get("date"))):
            say("id must be the post date, a dash, then a short name, like 2027-01-04-reel")
        if i in seen: say("id is used twice")
        seen.add(i)
        try: date.fromisoformat(str(p.get("date")))
        except ValueError: say("date is not real")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(p.get("time"))): say("time must look like 19:00")
        if p.get("type") not in ("reel", "image"): say("type must be reel or image")
        if not p.get("platforms") or not set(p["platforms"]) <= PLATFORMS: say("platforms are missing or unknown")
        if p.get("status") != "draft": say("status must be draft")
        if not p.get("caption"): say("caption is missing")
        s = p.get("scenes") or []
        if not s or (p.get("type") == "image" and len(s) != 1): say("an image needs one scene; a reel needs at least one")
        for n, x in enumerate(s, 1):
            if x.get("kind") not in KINDS or not x.get("headline"): say(f"scene {n} needs a known kind and a headline")
            if x.get("kind") == "clip" and not x.get("prompt"): say(f"scene {n} needs a Gemini prompt")
            if (x.get("clip") or x.get("kind") == "show") and not (maker.folder(company) / "clips" / str(x.get("clip"))).is_file():
                say(f"scene {n}: picture or clip '{x.get('clip')}' is not in the clips folder")
    s = maker.load(company, "settings.json")
    for kind, key, word, usual in (("reel", "videos", "videos (reels)", 3), ("image", "photos", "photos (images)", 2)):
        have, want = sum(p.get("type") == kind for p in plan["posts"]), s.get(key, usual)
        if have != want: bad.append(f"The owner chose {want} {word} a week, but this plan has {have}.")
    return bad


def install(company, plan):
    bad = problems(company, plan)
    if bad: raise ValueError("\n".join(bad))
    old = maker.load(company, "week.json")
    if any(p["status"] in ("making", "posting") for p in old["posts"]):
        raise ValueError("The app is still making or sending posts for this company. Try again in a few minutes.")
    waiting = [p["id"] for p in old["posts"] if p["status"] == "approved" and p["date"] >= date.today().isoformat()]
    if waiting: raise ValueError("Approved posts are still waiting to go out: " + ", ".join(waiting))
    if old["posts"]:
        h = maker.folder(company) / "history"
        h.mkdir(exist_ok=True)
        base = min(p["date"] for p in old["posts"])
        name, n = h / f"{base}.json", 2
        while name.exists(): name, n = h / f"{base}-{n}.json", n + 1
        shutil.copy2(maker.folder(company) / "week.json", name)
    maker.save(company, "week.json", plan)


if __name__ == "__main__":
    try:
        install(sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
    except IndexError: sys.exit(__doc__)
    except (ValueError, LookupError, OSError) as e: sys.exit(f"Not saved.\n{e}")
    print("Saved. The app will make the posts.")
