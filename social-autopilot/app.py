"""Approval page. Runs only on this computer: http://127.0.0.1:5055"""
import re, threading, webbrowser, sys
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, abort, jsonify, render_template, request, send_from_directory
import maker

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
pool = ThreadPoolExecutor(2)
PORT = 5055
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


@app.before_request
def only_this_page():
    # stops other websites open in the browser from controlling the app
    if request.host not in HOSTS:
        abort(403)
    if request.method == "POST" and request.headers.get("Origin", "") not in {"http://" + h for h in HOSTS}:
        abort(403)


def find(post_id):
    return next((p for p in maker.load("week.json")["posts"] if p["id"] == post_id), None) or abort(404)


def queue(post_id):
    maker.patch(post_id, status="making", error="")
    pool.submit(maker.make_and_record, post_id)


@app.get("/")
def home():
    return render_template("app.html")


@app.get("/api/data")
def data():
    return jsonify(week=maker.load("week.json"), settings=maker.load("settings.json"))


@app.get("/output/<path:name>")
def output(name):
    return send_from_directory(maker.OUT, name, max_age=0)


@app.post("/api/settings")
def settings():
    with maker.lock:
        s, new = maker.load("settings.json"), request.get_json()
        for k in ("page_name", "handle", "topic", "audience", "language"):
            if k in new:
                s[k] = str(new[k]).strip()[:300]
        for k in s["colors"]:
            v = str(new.get("colors", {}).get(k, ""))
            if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                s["colors"][k] = v
        maker.save("settings.json", s)
    return jsonify(ok=True)


@app.post("/api/post/<post_id>")
def edit(post_id):
    """Saves edits. Wording inside the picture or video only shows after a remake."""
    new = request.get_json()
    with maker.lock:
        old = find(post_id)
        if old["status"] == "making":
            abort(409, "This post is still being made.")
        ch = {k: str(new[k])[:3000] for k in ("caption", "hashtags", "date", "time") if k in new}
        for s, n in zip(old["scenes"], new.get("scenes", [])):
            for k in ("headline", "text"):
                if k in n and n[k] != s.get(k, ""):
                    s[k] = str(n[k])[:200]
                    ch["scenes"] = old["scenes"]
        maker.patch(post_id, **ch)
        if "scenes" in ch:
            queue(post_id)
    return jsonify(ok=True)


@app.post("/api/post/<post_id>/<action>")
def act(post_id, action):
    with maker.lock:
        p = find(post_id)
        if p["status"] == "making":
            abort(409, "This post is still being made.")
        if action == "remake":
            queue(post_id)
        elif action == "approve" and p["status"] == "review":
            maker.patch(post_id, status="approved")
        elif action == "unapprove" and p["status"] == "approved":
            maker.patch(post_id, status="review")
        else:
            abort(400, "That can't be done to this post right now.")
    return jsonify(ok=True)


@app.post("/api/post/<post_id>/clip/<int:n>")
def clip(post_id, n):
    f = request.files.get("file") or abort(400, "No file was chosen.")
    ext = "." + f.filename.rsplit(".", 1)[-1].lower()
    if ext not in maker.IMAGES | maker.VIDEOS:
        abort(400, "Use an MP4, MOV, WEBM, JPG or PNG file.")
    p = find(post_id)
    if n >= len(p["scenes"]) or p["status"] == "making":
        abort(409, "This post is still being made.")
    maker.CLIPS.mkdir(exist_ok=True)
    name = f"{p['id']}-{n}{ext}"
    f.save(maker.CLIPS / name)
    with maker.lock:
        scenes = find(post_id)["scenes"]
        scenes[n]["clip"] = name
        maker.patch(post_id, scenes=scenes)
        queue(post_id)
    return jsonify(ok=True)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
def problem(e):
    return jsonify(error="That file is too big (limit 500 MB)." if e.code == 413 else e.description), e.code


if __name__ == "__main__":
    for p in maker.load("week.json")["posts"]:  # make anything new, interrupted or missing
        if p["status"] in ("draft", "making") or (p.get("file") and not (maker.OUT / p["file"]).exists()):
            queue(p["id"])
    if "--no-browser" not in sys.argv:
        threading.Timer(1, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    app.run("127.0.0.1", PORT, threaded=True)
