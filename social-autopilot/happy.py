"""Happy customer photos: keeps them in a queue and gives each one a sensible day and time.

Stories: one a day at 10:00, or a second at 16:00 while more than 14 are waiting.
Posts (only ticked photos): at 12:30 on a Saturday or Sunday with no other post, so they don't crowd the weekly plan.
"""
import hashlib, io
from datetime import datetime, time, timedelta
from PIL import Image, ImageOps, UnidentifiedImageError
import maker

STORE = "customers.json"
WORDS = "Happy customer"
OPEN = ("draft", "making", "review", "approved", "missed", "failed")  # not sent yet
Image.MAX_IMAGE_PIXELS = 120_000_000


def used(c, but=None):
    """Days and times that are already taken."""
    everything = [p for p in maker.posts(c) if p["id"] != but]
    return {(p["date"], p["time"]) for p in everything if p["type"] == "story"}, {p["date"] for p in everything if p["type"] != "story"}


def slot(c, kind, but=None, now=None):
    soon = (now or datetime.now()) + timedelta(minutes=30)
    stories, busy_days = used(c, but)
    waiting = sum(p["type"] == "story" and p["status"] in OPEN for p in maker.posts(c))
    hours = [time(12, 30)] if kind == "image" else [time(10)] + ([time(16)] if waiting > 14 else [])
    for n in range(3650):
        day = soon.date() + timedelta(days=n)
        for h in hours:
            free = (day.isoformat(), h.strftime("%H:%M")) not in stories if kind == "story" else day.weekday() >= 5 and day.isoformat() not in busy_days
            if free and datetime.combine(day, h) >= soon:
                return {"date": day.isoformat(), "time": h.strftime("%H:%M")}
    raise ValueError("No free day was found.")


def entry(c, code, kind, words):
    name = maker.load(c, "settings.json")["page_name"]
    return {"id": f"happy-{code}-{'story' if kind == 'story' else 'post'}", "type": kind, "photo": f"{code}.jpg", **slot(c, kind),
            "platforms": ["facebook", "instagram"], "status": "draft", "hashtags": "",
            "caption": "" if kind == "story" else f"Thank you for choosing {name}.", "scenes": [{"kind": "photo", "headline": words}]}


def add(c, raw, words, as_post):
    """Saves one uploaded photo. Returns False if this photo was added before."""
    code = hashlib.sha256(raw).hexdigest()[:12]
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("This picture could not be opened. Use a JPG, PNG or WEBP photo.") from None
    if min(img.size) < 400:
        raise ValueError("This picture is too small and would look blurry. Use the original photo.")
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
    img = img.convert("RGB")
    img.thumbnail((2400, 2400))
    with maker.lock:
        store = maker.load(c, STORE)
        if code in store["seen"]:
            return False
        folder = maker.folder(c) / "customers"
        folder.mkdir(exist_ok=True)
        img.save(folder / f"{code}.jpg", quality=93)  # a fresh file: phone location data is not kept
        store["seen"].append(code)
        maker.save(c, STORE, store)
        for kind in ("story", "image") if as_post else ("story",):
            store["posts"].append(entry(c, code, kind, words))
            maker.save(c, STORE, store)
    return True


def tick(c, code, on):
    """Adds or removes the page post that goes with a story."""
    with maker.lock:
        store = maker.load(c, STORE)
        story = next((p for p in store["posts"] if p["id"] == f"happy-{code}-story"), None)
        post = next((p for p in store["posts"] if p["id"] == f"happy-{code}-post"), None)
        if on and not post:
            if not story:
                raise ValueError("That photo was not found.")
            store["posts"].append(entry(c, code, "image", story["scenes"][0]["headline"]))
        elif post and not on:
            if post["status"] not in OPEN or post["status"] == "making":
                raise ValueError("That post is being made or has already been sent.")
            store["posts"].remove(post)
            (maker.folder(c) / "output" / f"{post['id']}.jpg").unlink(missing_ok=True)
        maker.save(c, STORE, store)


def remove(c, code):
    """Deletes a photo from this computer. It cannot take down what is already online."""
    with maker.lock:
        store = maker.load(c, STORE)
        mine = [p for p in store["posts"] if p["photo"] == f"{code}.jpg"]
        if not mine:
            raise ValueError("That photo was not found.")
        if any(p["status"] in ("making", "posting") for p in mine):
            raise ValueError("This photo is being used right now. Try again in a minute.")
        store["posts"] = [p for p in store["posts"] if p not in mine]
        store["seen"] = [s for s in store["seen"] if s != code]
        maker.save(c, STORE, store)
        for p in mine:
            (maker.folder(c) / "output" / f"{p['id']}.jpg").unlink(missing_ok=True)
        (maker.folder(c) / "customers" / f"{code}.jpg").unlink(missing_ok=True)


def approve(c, post_id):
    """Approves one photo. If its time has passed, it moves to the next free time."""
    with maker.lock:
        p = next(p for p in maker.posts(c) if p["id"] == post_id)
        late = datetime.fromisoformat(f"{p['date']}T{p['time']}") <= datetime.now()
        maker.patch(c, post_id, status="approved", **(slot(c, p["type"], but=post_id) if late else {}))


def approve_all(c):
    with maker.lock:
        ready = [p["id"] for p in maker.load(c, STORE)["posts"] if p["status"] in ("review", "missed")]
        for i in ready:
            approve(c, i)
    return len(ready)
