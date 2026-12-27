"""Posts approved work to Facebook Pages and Instagram through Meta's official API.

Rules that keep this safe:
- nothing is sent unless the post is approved and posting is turned on for that company
- a send whose result is unclear is marked "unknown" and never repeated without the owner
- the Meta key is encrypted for this Windows user and is never logged or shown again
"""
import base64, ctypes, sys, time
from ctypes import wintypes
from datetime import datetime, timedelta
import requests
import maker

GRAPH, RUPLOAD = "https://graph.facebook.com", "https://rupload.facebook.com"
VERSION = "v27.0"
KEY = maker.ROOT / "meta.key"
LATE = timedelta(hours=6)  # older than this is marked missed instead of posted late
POLL, TRIES = 20, 15       # wait up to 5 minutes for Meta to process a video
TARGETS = ("facebook", "instagram")


class Refused(Exception):
    """Meta clearly said no, or we never reached the publish step. Safe to try again."""


class Unclear(Exception):
    """The post may or may not be online."""


# ---- key storage (Windows encrypts it for this user account) ----
class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(name, raw):
    buf = ctypes.create_string_buffer(raw, len(raw))
    src, out = _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise Refused("Windows could not read the saved Meta key. Paste it again.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(out.data)


def save_key(text):
    KEY.write_bytes(base64.b64encode(_dpapi("CryptProtectData", text.encode())))


def key():
    if not KEY.is_file():
        raise Refused("No Meta key is saved yet.")
    return _dpapi("CryptUnprotectData", base64.b64decode(KEY.read_bytes())).decode()


# ---- talking to Meta ----
def call(method, path, token, publishing=False, base=None, **kw):
    headers = {"Authorization": f"OAuth {token}", **kw.pop("headers", {})}
    try:
        r = requests.request(method, f"{base or GRAPH + '/' + VERSION}/{path}", headers=headers,
                             timeout=(15, 300), allow_redirects=False, **kw)
    except requests.RequestException as e:
        never_sent = isinstance(e, requests.ConnectTimeout)
        raise (Unclear if publishing and not never_sent else Refused)("Could not get an answer from Meta. Check the internet connection.") from None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.ok and isinstance(body, dict) and "error" not in body and body.get("success") is not False:
        return body
    err = body.get("error") if isinstance(body, dict) else None
    err = err if isinstance(err, dict) else {}
    if publishing and (r.status_code >= 500 or not err):
        raise Unclear("Meta had a problem while publishing.")
    if err.get("code") == 190:
        raise Refused("The Meta key has expired or was removed. Paste a new one.")
    raise Refused(f"Meta said: {err.get('error_user_msg') or err.get('message') or 'error ' + str(r.status_code)}"[:300].replace(token, "[key]"))


def pages(token=None):
    """Every Facebook Page this key can use, with its linked Instagram account."""
    token, out, after = token or key(), [], None
    while True:
        r = call("GET", "me/accounts", token, params={"fields": "id,name,instagram_business_account{id,username}", "limit": 100, **({"after": after} if after else {})})
        for p in r.get("data", []):
            ig = p.get("instagram_business_account") or {}
            out.append({"id": p["id"], "name": p["name"], "ig_id": ig.get("id", ""), "ig_name": ig.get("username", "")})
        paging = r.get("paging", {})
        after = paging.get("cursors", {}).get("after")
        if not paging.get("next") or not after:
            return out


def page_token(page_id, token):
    t = call("GET", page_id, token, params={"fields": "access_token"}).get("access_token")
    if not t:
        raise Refused("This key is not allowed to post to that Facebook Page.")
    return t


def upload(base_path, token, path):
    with open(path, "rb") as f:
        call("POST", base_path, token, base=RUPLOAD, data=f,
             headers={"offset": "0", "file_size": str(path.stat().st_size), "Content-Type": "application/octet-stream"})


def hidden_photo(page, pt, path, **more):
    """Puts a picture on Facebook without showing it to anyone."""
    with open(path, "rb") as f:
        return call("POST", f"{page}/photos", pt, data={"published": "false", **more}, files={"source": (path.name, f, "image/jpeg")})["id"]


def facebook(meta, post, path, text, token, mark):
    pt, page = page_token(meta["page_id"], token), meta["page_id"]
    if post["type"] == "story":
        photo = hidden_photo(page, pt, path)
        mark()
        return call("POST", f"{page}/photo_stories", pt, publishing=True, data={"photo_id": photo}).get("post_id", "")
    if post["type"] == "image":
        with open(path, "rb") as f:
            mark()
            r = call("POST", f"{page}/photos", pt, publishing=True, data={"caption": text}, files={"source": (path.name, f, "image/jpeg")})
        return r.get("post_id") or r.get("id", "")
    vid = call("POST", f"{page}/video_reels", pt, data={"upload_phase": "start"})["video_id"]
    upload(f"video-upload/{VERSION}/{vid}", pt, path)
    mark()
    call("POST", f"{page}/video_reels", pt, publishing=True, data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": text, **ai(post)})
    for _ in range(TRIES):
        try:
            s = call("GET", vid, pt, params={"fields": "status"}).get("status", {})
        except Refused:
            s = {}
        if s.get("publishing_phase", {}).get("publish_status") == "published" or s.get("video_status") == "ready":
            return vid
        if s.get("video_status") in ("error", "expired", "upload_failed"):
            raise Refused("Facebook could not process this video.")
        time.sleep(POLL)
    raise Unclear("Facebook accepted the reel but has not confirmed that it is online.")


def instagram(meta, post, path, text, token, mark):
    ig = meta["ig_id"]
    if post["type"] in ("image", "story"):
        # Instagram only takes pictures from a web address, so Facebook holds a hidden temporary copy for it
        pt = page_token(meta["page_id"], token)
        photo = hidden_photo(meta["page_id"], pt, path, temporary="true")
        sizes = call("GET", photo, pt, params={"fields": "images"}).get("images") or []
        if not sizes:
            raise Refused("Facebook did not give Instagram a copy of the picture.")
        box = call("POST", f"{ig}/media", token, data={"image_url": max(sizes, key=lambda i: i.get("width", 0))["source"], **({"media_type": "STORIES"} if post["type"] == "story" else {"caption": text})})["id"]
    else:
        box = call("POST", f"{ig}/media", token, data={"media_type": "REELS", "upload_type": "resumable", "caption": text, "share_to_feed": "true", **ai(post)})["id"]
        upload(f"ig-api-upload/{VERSION}/{box}", token, path)
    for _ in range(TRIES):
        state = call("GET", box, token, params={"fields": "status_code"}).get("status_code")
        if state == "FINISHED":
            break
        if state in ("ERROR", "EXPIRED"):
            raise Refused("Instagram could not process this file.")
        time.sleep(POLL)
    else:
        raise Refused("Instagram took too long to process this file.")
    mark()
    try:
        return call("POST", f"{ig}/media_publish", token, publishing=True, data={"creation_id": box}).get("id", "")
    except Unclear:
        try:  # Instagram can tell us whether it went online after all
            if call("GET", box, token, params={"fields": "status_code"}).get("status_code") == "PUBLISHED":
                return box
        except Refused:
            pass
        raise


def ai(post):
    """Meta asks for realistic AI video to be labelled."""
    return {"is_ai_generated": "true"} if any(s.get("prompt") and s.get("clip") for s in post["scenes"]) else {}


# ---- sending one post ----
def when(post):
    return datetime.fromisoformat(f"{post['date']}T{post['time']}")


def get(c, post_id):
    return next(p for p in maker.posts(c) if p["id"] == post_id)


def note(c, post_id, target, **info):
    with maker.lock:
        sent = get(c, post_id).get("sent", {})
        sent[target] = {**sent.get(target, {}), "error": "", **info, "at": datetime.now().isoformat(timespec="minutes")}
        maker.patch(c, post_id, sent=sent)


def finish(c, post_id):
    with maker.lock:
        p = get(c, post_id)
        ok = all(p.get("sent", {}).get(t, {}).get("state") == "done" for t in p["platforms"] if t in TARGETS)
        maker.patch(c, post_id, status="posted" if ok else "problem")


def send(c, post_id):
    try:
        post, meta = get(c, post_id), maker.load(c, "settings.json").get("meta", {})
        path = maker.folder(c) / "output" / post["file"]
        text = "\n\n".join(x for x in (post["caption"].strip(), post.get("hashtags", "").strip()) if x)
        for target, fn in (("facebook", facebook), ("instagram", instagram)):
            if target not in post["platforms"] or post.get("sent", {}).get(target, {}).get("state") == "done":
                continue
            started = []
            def mark():
                started.append(1)
                note(c, post_id, target, state="sending")
            try:
                if not meta.get("page_id" if target == "facebook" else "ig_id"):
                    raise Refused("No Facebook Page is chosen." if target == "facebook" else "No Instagram account is linked to this Facebook Page.")
                note(c, post_id, target, state="done", id=fn(meta, post, path, text, key(), mark))
            except Refused as e:
                note(c, post_id, target, state="failed", error=str(e))
            except Unclear as e:
                note(c, post_id, target, state="unknown", error=str(e))
            except Exception as e:  # after publishing began, never assume it failed
                note(c, post_id, target, state="unknown" if started else "failed", error=f"Unexpected problem ({type(e).__name__}).")
    finally:
        finish(c, post_id)


def claim_due(c, now=None):
    """Takes the posts that are due. Each can be taken only once."""
    now, taken = now or datetime.now(), []
    with maker.lock:
        if not maker.load(c, "settings.json").get("posting"):
            return taken
        for p in maker.posts(c):
            if p["status"] != "approved" or when(p) > now:
                continue
            if now - when(p) > LATE:
                maker.patch(c, p["id"], status="missed")
            else:
                maker.patch(c, p["id"], status="posting")
                taken.append(p["id"])
    return taken


def recover(c):
    """After a crash or power cut: anything half sent waits for the owner."""
    for p in maker.posts(c):
        if p["status"] == "posting":
            for t in TARGETS:
                state = p.get("sent", {}).get(t, {}).get("state")
                if t in p["platforms"] and state not in ("done", "unknown"):
                    note(c, p["id"], t, state="unknown" if state == "sending" else "failed", error="The app was closed while posting.")
            finish(c, p["id"])


def loop(pool):
    while True:
        for c in maker.companies():
            try:
                for post_id in claim_due(c):
                    pool.submit(send, c, post_id)
            except Exception as e:
                print(f"Could not check posts for {c}: {type(e).__name__}", file=sys.stderr)
        time.sleep(20)
