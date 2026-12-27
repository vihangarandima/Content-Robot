"""Approval page. Runs only on this computer: http://127.0.0.1:5055"""
import json, msvcrt, re, sys, threading, time, webbrowser
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, abort, jsonify, render_template, request, send_from_directory
import happy, maker, poster

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
pool = ThreadPoolExecutor(2)
senders = ThreadPoolExecutor(4)
BUSY = {"making": "This post is still being made.", "posting": "This post is being sent right now.",
        "posted": "This post is already online.", "problem": "Part of this post may be online. Sort that out first."}
PORT = 5055
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


@app.before_request
def only_this_page():
    # stops other websites open in the browser from controlling the app
    if request.host not in HOSTS:
        abort(403)
    if request.method == "POST" and request.headers.get("Origin", "") not in {"http://" + h for h in HOSTS}:
        abort(403)


def find(c, post_id):
    return next((p for p in maker.posts(c) if p["id"] == post_id), None) or abort(404)


def queue(c, post_id):
    maker.patch(c, post_id, status="making", error="")
    pool.submit(maker.make_and_record, c, post_id)


def watch():
    """Picks up new plans saved while the app is running."""
    while True:
        for c in maker.companies():
            try:
                with maker.lock:
                    for p in maker.posts(c):
                        if p["status"] == "draft":
                            queue(c, p["id"])
            except Exception as e:  # one broken plan must not stop the other companies
                print(f"Could not read the plan for {c}: {e}", file=sys.stderr)
        time.sleep(20)


@app.get("/")
def home():
    return render_template("app.html")


@app.get("/api/companies")
def companies():
    out = []
    for c in maker.companies():
        posts = maker.posts(c)
        out.append({"id": c, "name": maker.load(c, "settings.json")["page_name"],
                    "review": sum(p["status"] == "review" for p in posts), "failed": sum(p["status"] in ("failed", "problem", "missed") for p in posts)})
    return jsonify(sorted(out, key=lambda x: x["name"].casefold()))


@app.post("/api/companies")
def add_company():
    name = str(request.get_json().get("name", "")).strip()[:100]
    if not name:
        abort(400, "Type the company name first.")
    with maker.lock:
        if any(maker.load(c, "settings.json")["page_name"].casefold() == name.casefold() for c in maker.companies()):
            abort(409, "You already have a company with that name.")
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-") or "company"
        slug, n = base, 2
        while (maker.COMPANIES / slug).exists():
            slug, n = f"{base}-{n}", n + 1
        d = maker.COMPANIES / slug
        d.mkdir(parents=True)
        start = {"page_name": name, "handle": "", "topic": "", "audience": "", "language": "English",
                 "colors": {"dark": "#0B3B36", "light": "#EAF4EE", "accent": "#FF6B35", "highlight": "#FFD166"}}
        (d / "week.json").write_text(json.dumps({"label": "First week", "posts": []}), encoding="utf-8")
        (d / "settings.json").write_text(json.dumps(start, ensure_ascii=False, indent=2), encoding="utf-8")
    return jsonify(id=slug)


@app.get("/api/calendar")
def calendar():
    """Every company's current week and saved old weeks."""
    out = []
    for c in maker.companies():
        try:
            name, d, seen = maker.load(c, "settings.json")["page_name"], maker.folder(c), set()
            weeks = [(True, {"posts": maker.posts(c)})] + [(False, json.loads(f.read_text(encoding="utf-8"))) for f in sorted(d.glob("history/*.json"))]
            for current, week in weeks:
                for p in week["posts"]:
                    if p["id"] not in seen:
                        seen.add(p["id"])
                        out.append({**{k: p[k] for k in ("id", "type", "date", "time", "status")}, "company": c, "name": name, "current": current,
                                    "title": p["scenes"][0]["headline"].replace("*", ""), "picture": (d / "output" / f"{p['id']}.jpg").is_file()})
        except (OSError, ValueError, KeyError, IndexError) as e:
            print(f"Could not read the calendar for {c}: {type(e).__name__}", file=sys.stderr)
    return jsonify(out)


@app.get("/api/<c>/data")
def data(c):
    return jsonify(week=maker.load(c, "week.json"), settings=maker.load(c, "settings.json"),
                   happy=maker.load(c, happy.STORE)["posts"])


@app.get("/output/<c>/<path:name>")
def output(c, name):
    return send_from_directory(maker.folder(c) / "output", name, max_age=0)


@app.post("/api/<c>/settings")
def settings(c):
    with maker.lock:
        s, new = maker.load(c, "settings.json"), request.get_json()
        for k in ("page_name", "handle", "topic", "audience", "language"):
            if k in new:
                s[k] = str(new[k]).strip()[:300]
        for k in ("videos", "photos"):  # posts per week, used for the next plan
            if k in new:
                if type(new[k]) is not int or not 0 <= new[k] <= 7:
                    abort(400, "Choose a number from 0 to 7.")
                s[k] = new[k]
        if s.get("videos", 3) + s.get("photos", 2) == 0:
            abort(400, "Keep at least one video or photo a week.")
        for k in s["colors"]:
            v = str(new.get("colors", {}).get(k, ""))
            if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                s["colors"][k] = v
        maker.save(c, "settings.json", s)
    return jsonify(ok=True)


@app.post("/api/<c>/post/<post_id>")
def edit(c, post_id):
    """Saves edits. Wording inside the picture or video only shows after a remake."""
    new = request.get_json()
    with maker.lock:
        old = find(c, post_id)
        if old["status"] in BUSY:
            abort(409, BUSY[old["status"]])
        ch = {k: str(new[k])[:3000] for k in ("caption", "hashtags", "date", "time") if k in new}
        for s, n in zip(old["scenes"], new.get("scenes", [])):
            for k in ("headline", "text"):
                if k in n and n[k] != s.get(k, ""):
                    s[k] = str(n[k])[:200]
                    ch["scenes"] = old["scenes"]
        try:
            due = poster.when({**old, **ch})
        except ValueError:
            abort(400, "Choose a real date and time.")
        moved = (ch.get("date", old["date"]), ch.get("time", old["time"])) != (old["date"], old["time"])
        if old["status"] == "approved" and moved and due <= datetime.now():
            abort(400, "That time has already passed. Choose a later time.")
        maker.patch(c, post_id, **ch)
        if "scenes" in ch:
            queue(c, post_id)
    return jsonify(ok=True)


@app.post("/api/<c>/post/<post_id>/<action>")
def act(c, post_id, action):
    with maker.lock:
        p = find(c, post_id)
        if p["status"] == "problem" and action in ("retry", "online"):
            sent = p.get("sent", {})
            for t in poster.TARGETS:
                if t in p["platforms"] and sent.get(t, {}).get("state") != "done":
                    sent[t] = {"state": "done", "error": "", "id": ""} if action == "online" else {"state": "waiting", "error": ""}
            maker.patch(c, post_id, sent=sent, status="posted" if action == "online" else "posting")
            if action == "retry":
                senders.submit(poster.send, c, post_id)
            return jsonify(ok=True)
        if p["status"] in BUSY:
            abort(409, BUSY[p["status"]])
        if action == "remake":
            queue(c, post_id)
        elif action == "approve" and p.get("photo") and p["status"] in ("review", "missed"):
            happy.approve(c, post_id)
        elif action == "approve" and p["status"] in ("review", "missed"):
            if maker.load(c, "settings.json").get("posting") and poster.when(p) <= datetime.now():
                abort(400, "That time has already passed. Choose a later date or time first.")
            maker.patch(c, post_id, status="approved")
        elif action == "unapprove" and p["status"] == "approved":
            maker.patch(c, post_id, status="review")
        else:
            abort(400, "That can't be done to this post right now.")
    return jsonify(ok=True)


@app.post("/api/<c>/post/<post_id>/clip/<int:n>")
def clip(c, post_id, n):
    f = request.files.get("file") or abort(400, "No file was chosen.")
    ext = "." + f.filename.rsplit(".", 1)[-1].lower()
    if ext not in maker.IMAGES | maker.VIDEOS:
        abort(400, "Use an MP4, MOV, WEBM, JPG or PNG file.")
    p = find(c, post_id)
    if n >= len(p["scenes"]) or p["status"] in BUSY:
        abort(409, BUSY.get(p["status"], "That clip does not belong to this post."))
    clips = maker.folder(c) / "clips"
    clips.mkdir(exist_ok=True)
    name = f"{p['id']}-{n}{ext}"
    f.save(clips / name)
    with maker.lock:
        scenes = find(c, post_id)["scenes"]
        scenes[n]["clip"] = name
        maker.patch(c, post_id, scenes=scenes)
        queue(c, post_id)
    return jsonify(ok=True)


@app.post("/api/<c>/happy")
def happy_add(c):
    f = request.files.get("file") or abort(400, "No photo was chosen.")
    words = " ".join(request.form.get("words", "").split())[:60] or happy.WORDS
    try:
        return jsonify(ok=True, new=happy.add(c, f.read(), words, request.form.get("post") == "1"))
    except ValueError as e:
        abort(400, str(e))


@app.post("/api/<c>/happy/<action>")
def happy_act(c, action):
    new = request.get_json()
    code = str(new.get("code", ""))
    try:
        if action == "approve-all":
            return jsonify(ok=True, count=happy.approve_all(c))
        if not re.fullmatch(r"[0-9a-f]{12}", code):
            abort(400, "That photo was not found.")
        if action == "tick":
            happy.tick(c, code, bool(new.get("on")))
        elif action == "remove":
            happy.remove(c, code)
        else:
            abort(404)
    except ValueError as e:
        abort(400, str(e))
    return jsonify(ok=True)


@app.get("/api/meta/pages")
def meta_pages():
    if not poster.KEY.is_file():
        return jsonify(connected=False, pages=[])
    try:
        return jsonify(connected=True, pages=poster.pages())
    except poster.Refused as e:
        return jsonify(connected=True, pages=[], error=str(e))


@app.post("/api/meta/key")
def meta_key():
    k = str(request.get_json().get("key", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9_|.-]{20,1000}", k):
        abort(400, "That does not look like a Meta key. Copy the whole key and try again.")
    try:
        found = poster.pages(k)
        if not found:
            abort(400, "This key works, but it can't see any Facebook Pages. Give it access to your Pages first.")
        poster.save_key(k)
    except poster.Refused as e:
        abort(400, str(e))
    return jsonify(ok=True)


@app.post("/api/<c>/posting")
def posting(c):
    """Chooses the company's Facebook Page, or turns automatic posting on and off."""
    new = request.get_json()
    if "page_id" in new:
        try:
            page = next((p for p in poster.pages() if p["id"] == str(new["page_id"])), None) or abort(400, "Choose a Page from the list.")
        except poster.Refused as e:
            abort(400, str(e))
    with maker.lock:
        s = maker.load(c, "settings.json")
        if "page_id" in new:
            for other in maker.companies():
                if other != c and maker.load(other, "settings.json").get("meta", {}).get("page_id") == page["id"]:
                    abort(409, f"{page['name']} already belongs to {maker.load(other, 'settings.json')['page_name']}.")
            s["meta"] = {"page_id": page["id"], "page_name": page["name"], "ig_id": page["ig_id"], "ig_name": page["ig_name"]}
            s["posting"] = False  # a new Page always needs a fresh yes
        if "on" in new:
            if new["on"] and not (s.get("meta") and poster.KEY.is_file()):
                abort(400, "Connect Meta and choose a Facebook Page first.")
            s["posting"] = bool(new["on"])
            if s["posting"]:  # old approved posts must not all go out at once
                for p in maker.posts(c):
                    if p["status"] == "approved" and poster.when(p) <= datetime.now():
                        maker.patch(c, p["id"], status="missed")
        maker.save(c, "settings.json", s)
    return jsonify(ok=True)


@app.errorhandler(LookupError)
def missing(e):
    return jsonify(error="That company was not found."), 404


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
def problem(e):
    return jsonify(error="That file is too big (limit 500 MB)." if e.code == 413 else e.description), e.code


if __name__ == "__main__":
    # two copies of the app could post everything twice
    only = open(maker.ROOT / "app.lock", "a+")
    try:
        only.seek(0)
        msvcrt.locking(only.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("The app is already open.")
        webbrowser.open(f"http://127.0.0.1:{PORT}")
        sys.exit(1)
    for c in maker.companies():
        poster.recover(c)
    for c in maker.companies():  # make anything interrupted or missing; watch() handles new plans
        for p in maker.posts(c):
            if p["status"] == "making" or (p["status"] in ("review", "approved") and p.get("file") and not (maker.folder(c) / "output" / p["file"]).exists()):
                queue(c, p["id"])
    threading.Thread(target=watch, daemon=True).start()
    threading.Thread(target=poster.loop, args=(senders,), daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(1, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    app.run("127.0.0.1", PORT, threaded=True)
