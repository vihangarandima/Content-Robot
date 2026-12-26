"""Turns each company's week.json into finished reels (mp4) and images (jpg).
   python maker.py                   make every post that is not made yet, for all companies
   python maker.py sample            the same, for one company
   python maker.py sample mon-reel   remake one post
Each company has its own folder: companies/<name>/ with settings.json, week.json, clips, output.
"""
import json, os, re, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import imageio_ffmpeg
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
COMPANIES = ROOT / "companies"
FPS, FF = 30, imageio_ffmpeg.get_ffmpeg_exe()
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEOS = {".mp4", ".mov", ".webm", ".m4v"}
lock = threading.RLock()


def folder(company):
    d = COMPANIES / company
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", company) or not (d / "settings.json").is_file():
        raise LookupError("That company was not found.")
    return d


def companies():
    return sorted(d.name for d in COMPANIES.iterdir() if (d / "settings.json").is_file()) if COMPANIES.is_dir() else []


def load(company, name):
    with lock:
        return json.loads((folder(company) / name).read_text(encoding="utf-8"))


def save(company, name, data):
    with lock:
        d = folder(company)
        tmp = d / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, d / name)


def patch(company, post_id, **changes):
    with lock:
        week = load(company, "week.json")
        next(p for p in week["posts"] if p["id"] == post_id).update(changes)
        save(company, "week.json", week)


def run(args):
    r = subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError("Video tool error: " + r.stderr[-600:])


def has_audio(path):
    r = subprocess.run([FF, "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace")
    return bool(re.search(r"Stream #.*Audio:", r.stderr))


def browser(p):
    try:
        return p.chromium.launch()
    except Exception:
        return p.chromium.launch(channel="msedge")  # Edge ships with Windows


def make(company, post, settings):
    """Builds one post and returns the output file name."""
    CLIPS, OUT = folder(company) / "clips", folder(company) / "output"
    OUT.mkdir(exist_ok=True)
    reel = post["type"] == "reel"
    w, h = 1080, 1920 if reel else 1350
    with tempfile.TemporaryDirectory() as tmp:
        tmp, scenes, sounds, start = Path(tmp), [], [], 0
        for i, s in enumerate(post["scenes"]):
            s = dict(s)
            sec = s["seconds"] = float(s.get("seconds") or 3)
            src = CLIPS / Path(s["clip"]).name if s.get("clip") else None
            if src and src.exists():
                if src.suffix.lower() in IMAGES:
                    s["frames"] = [src.as_uri()]
                else:
                    d = tmp / str(i)
                    d.mkdir()
                    run(["-i", src, "-t", sec + 0.6, "-vf", f"fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", "-q:v", 2, d / "%05d.jpg"])
                    s["frames"] = [f.as_uri() for f in sorted(d.glob("*.jpg"))]
                    if not s["frames"]:
                        raise RuntimeError(f"No pictures could be read from {src.name}")
                    if reel and has_audio(src):
                        sounds.append((src, start, sec))
            scenes.append(s)
            start += sec
        look = sum(map(ord, post["id"])) % 4
        with sync_playwright() as p:
            b = browser(p)
            page = b.new_page(viewport={"width": w, "height": h})
            page.goto((ROOT / "templates" / "scene.html").as_uri())
            total = page.evaluate("d=>build(d)", {"scenes": scenes, "colors": settings["colors"], "handle": settings["handle"], "height": h, "type": post["type"], "look": look})
            page.evaluate("()=>document.fonts.ready.then(()=>1)")
            cover = OUT / f"{post['id']}.jpg"
            page.evaluate("t=>seek(t)", min(2.2, scenes[0]["seconds"] - 0.1))
            page.screenshot(path=str(cover), type="jpeg", quality=93)
            if not reel:
                b.close()
                return cover.name
            final, part = OUT / f"{post['id']}.mp4", OUT / f"{post['id']}.part.mp4"
            cmd = [FF, "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-",
                   "-f", "lavfi", "-t", str(total), "-i", "anullsrc=r=48000:cl=stereo"]
            mix = ""
            for n, (src, at, sec) in enumerate(sounds):
                cmd += ["-i", str(src)]
                mix += f"[{n+2}:a]atrim=0:{sec},aresample=48000,afade=t=out:st={max(0, sec-.4)}:d=0.4,adelay={int(at*1000)}:all=1[a{n}];"
            mix += "[1:a]" + "".join(f"[a{n}]" for n in range(len(sounds))) + f"amix=inputs={len(sounds)+1}:duration=first:normalize=0[a]"
            cmd += ["-filter_complex", mix + ";[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-c:a", "aac", "-b:a", "160k", "-t", str(total), "-movflags", "+faststart", str(part)]
            with open(tmp / "log.txt", "w+") as log:
                enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log)
                try:
                    for f in range(round(total * FPS)):
                        page.evaluate("t=>seek(t)", f / FPS)
                        enc.stdin.write(page.screenshot(type="jpeg", quality=93))
                    enc.stdin.close()
                except OSError:
                    pass
                code = enc.wait()
                log.seek(0)
                if code:
                    raise RuntimeError("Video tool error: " + log.read()[-600:])
            b.close()
            os.replace(part, final)
            return final.name


def make_and_record(company, post_id):
    post = next(p for p in load(company, "week.json")["posts"] if p["id"] == post_id)
    patch(company, post_id, status="making", error="")
    try:
        patch(company, post_id, file=make(company, post, load(company, "settings.json")), status="review")
        return True
    except Exception as e:
        patch(company, post_id, status="failed", error=str(e)[:600])
        return False


if __name__ == "__main__":
    if len(sys.argv) > 2:
        wanted = [(sys.argv[1], i) for i in sys.argv[2:]]
    else:
        wanted = [(c, p["id"]) for c in (sys.argv[1:] or companies()) for p in load(c, "week.json")["posts"]
                  if p["status"] in ("draft", "failed", "making")]
    with ThreadPoolExecutor(3) as pool:  # three at a time keeps the computer usable
        good = list(pool.map(lambda w: make_and_record(*w), wanted))
    for (c, i), ok in zip(wanted, good):
        print(c, i, "done" if ok else "FAILED")
    sys.exit(0 if all(good) else 1)
