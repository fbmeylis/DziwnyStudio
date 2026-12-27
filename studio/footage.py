"""Finds a clip for every scene: the person's own clips first, then licensed stock from Pixabay."""
import hashlib
import json
import re
import time
import config
from config import Problem
from net import call

AGENT = {"User-Agent": "Mozilla/5.0 (Macintosh) DziwnyStudio/1.0"}


def search(query, key, clip_id=""):
    """Pixabay asks apps to keep answers for 24 hours, so the same search isn't sent twice in a day."""
    saved = config.CACHE / (hashlib.sha1(("2 %s %s" % (query.lower(), clip_id)).encode()).hexdigest() + ".json")
    if saved.exists() and time.time() - saved.stat().st_mtime < 86400:
        return json.loads(saved.read_text("utf-8"))
    ask = {"id": clip_id} if clip_id else {"q": query[:100], "video_type": "film", "safesearch": "true", "per_page": 60}
    hits = call("Pixabay", "GET", config.PIXABAY_URL, headers=AGENT, timeout=40,
                params=dict(ask, key=key)).json().get("hits", [])
    hits = [{k: v.get(k) for k in ("id", "pageURL", "duration", "user", "tags", "videos")} for v in hits]
    config.write_json(saved, hits)
    return hits


def tall(v):
    m = v["videos"].get("medium") or {}
    return (m.get("height") or 0) > (m.get("width") or 0)


def best_file(video):
    """The smallest file that is still sharp at 1080 wide, so downloads stay quick."""
    files = [f for f in (video.get("videos") or {}).values() if f.get("url") and f.get("width")]
    good = [f for f in files if min(f["width"], f["height"]) >= 1000]
    if good:
        return min(good, key=lambda f: f["width"] * f["height"])
    return max(files, key=lambda f: f["width"] * f["height"]) if files else None


def find(scene, used, here, wanted):
    """Up to `wanted` stock clips, best match first. `used` holds clips from earlier videos, `here` those already in
    this one or turned down. If everything fitting was used before, an older clip may come back."""
    return look(scene, used | here, wanted) or look(scene, here, wanted)


def pick(v):
    f = best_file(v)
    return {"id": v["id"], "link": f["url"], "page": v.get("pageURL") or "", "by": v.get("user") or "",
            "seconds": v.get("duration") or 0} if f else None


def look(scene, avoid, wanted):
    """A search can hold +words that must be among a clip's tags, or #numbers of exact clips on Pixabay.
    #123@30 means that the subject is 30% from the left edge."""
    key = config.need("pixabay_key", "Pixabay")
    exact = re.findall(r"#(\d+)(?:@(\d+))?", scene["search"])[:6]
    if exact:
        found = [(pick(v), at) for n, at in exact for v in search("", key, n)]
        return [dict(p, focus=min(100, int(at)) / 100 if at else 0.5) for p, at in found if p]
    for query in (scene["search"], scene["search_backup"]):
        must = [w.lower() for w in re.findall(r"\+(\w+)", query)]
        words = " ".join(query.replace("+", " ").split())
        if not words:
            continue
        hits = [v for v in search(words, key) if all(m in (v.get("tags") or "").lower() for m in must)]
        ranked = sorted(enumerate(hits), key=lambda r: r[0] + (0 if tall(r[1]) else 4))
        picks = []
        for _, v in ranked:
            p = pick(v)
            if p and p["id"] not in avoid and p["seconds"] >= 3:
                picks.append(p)
                if len(picks) == wanted:
                    break
        if picks:
            avoid.update(p["id"] for p in picks)
            return picks
    return []


def fetch(clip, folder):
    path = folder / ("stock_%s.mp4" % clip["id"])
    if not path.exists():
        r = call("Pixabay", "GET", clip["link"], headers=AGENT, timeout=180, stream=True)
        tmp = path.with_suffix(".part")
        with open(tmp, "wb") as f:
            for block in r.iter_content(1 << 18):
                f.write(block)
        tmp.replace(path)
    return path


def own(name):
    path = (config.CLIPS / name).resolve()
    if path.parent != config.CLIPS.resolve() or not path.exists():
        raise Problem("The clip \"%s\" is no longer in My clips." % name)
    return path
