"""Takes each script through voice, clips and editing, one video at a time."""
import hashlib
import json
import os
import queue
import random
import shutil
import threading
import time
import traceback
import buffer_api
import config
import cut
import footage
import look
import media
import render
import script
import voice
from config import KeyMissing, Problem, VIDEOS
from net import call

jobs = queue.Queue()
lock = threading.RLock()
BUSY = ("waiting", "working", "sending")
AT_ONCE = 5         # suggestions at every start
LOOK_EVERY = 45     # seconds between two sheets of clips, because Pixabay limits how many pictures it sends
looked = [0.0]
fed = [0.0]
choosing = [False]  # suggestions are being chosen right now
on_work = [lambda: None]    # the Android app wants to know when work begins, so that it can go on in the background


def path_of(vid):
    if not vid.isalnum():
        raise Problem("Unknown video.")
    return VIDEOS / vid


def get(vid):
    f = path_of(vid) / "draft.json"
    if not f.exists():
        raise Problem("That video no longer exists.")
    return json.loads(f.read_text("utf-8"))


def put(d, **changes):
    with lock:
        d.update(changes)
        if path_of(d["id"]).exists():
            config.write_json(path_of(d["id"]) / "draft.json", d)
    return d


def everything():
    out = []
    for f in VIDEOS.glob("*/draft.json"):
        try:
            out.append(json.loads(f.read_text("utf-8")))
        except ValueError:
            continue
    return sorted(out, key=lambda d: d["created"], reverse=True)


def split(text):
    """Several links on their own lines become several videos. Anything else is one source."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    if len(lines) > 1 and all(l.startswith(("http://", "https://")) and " " not in l for l in lines):
        return lines
    return [text.strip()] if text.strip() else []


def new(source, notes="", clips=()):
    vid = hashlib.sha1(("%s%s" % (time.time(), source)).encode()).hexdigest()[:10]
    (VIDEOS / vid).mkdir()
    return put({"id": vid, "created": time.time(), "source": source, "notes": notes, "own_clips": list(clips),
                "status": "script", "step": "", "error": "", "title": "", "scenes": [], "rejected": [],
                "ai_label": False, "comments": [], "asks": False, "posts": {}})


def add(text, notes, clips):
    """Saves sources for Claude, who reads them from the chat and sends back scripts."""
    names = [c for c in clips if footage.own(c)]
    return [new(s, notes, names)["id"] for s in split(text)]


def take_scripts(starting=False):
    """Picks up what Claude has put in the Scripts folder: scripts, ideas, answers and requests to see clips."""
    for f in sorted(config.SCRIPTS.glob("*.json")):
        if time.time() - f.stat().st_mtime < 1.5:
            continue                                    # may still be being written
        try:
            raw = json.loads(f.read_text("utf-8"))
            if raw.get("look"):
                if starting or time.time() - looked[0] < LOOK_EVERY:
                    continue                            # its turn comes later, and it never holds up the start
                looked[0] = time.time()
            take(raw, f)
            f.replace(f.with_suffix(".done"))
        except (Problem, ValueError, KeyError, TypeError, AttributeError) as e:
            f.with_suffix(".problem.txt").write_text(str(e) or repr(e), "utf-8")
            f.replace(f.with_suffix(".bad"))


def take(raw, f):
    if raw.get("look"):
        look.sheet(raw["look"], f.with_suffix(".jpg"))
    ideas = [script.tidy(i) for i in raw.get("ideas") or []]
    if raw.get("stock"):                                # kept back, and shown five at a time
        for s in ideas:
            put(new(str(s["title_en"] or s["title"])), status="stock", **s)
        if raw.get("suggest"):
            suggest()
    else:
        show([new(str(s["title_en"] or s["title"])) for s in ideas], ideas)
    if raw.get("reply"):
        say(raw.get("for") or "", "claude", str(raw["reply"]))
    if not raw.get("scenes"):
        return
    s = script.tidy(raw)
    d = get(raw["for"]) if raw.get("for") else new(str(raw.get("source") or s["title"]))
    if d["status"] in BUSY or d.get("posts"):
        raise Problem("That video is busy or already sent.")
    put(d, rejected=[], asks=False, **s)
    if d["status"] != "idea":                           # an improved idea still waits to be picked
        start_again(d)


def talk():
    try:
        return json.loads(config.COMMENTS.read_text("utf-8"))
    except (OSError, ValueError):
        return []


def say(vid, who, text):
    """Adds a comment to a video or idea, or to the general list when there is no video."""
    text = text.strip()[:2000]
    if not text:
        raise Problem("Write your comment first.")
    entry = {"who": who, "text": text, "at": time.time()}
    with lock:
        if vid:
            d = get(vid)
            put(d, comments=(d.get("comments") or []) + [entry], asks=who == "you")
        else:
            config.write_json(config.COMMENTS, (talk() + [entry])[-60:])


def gone():
    try:
        return json.loads(config.GONE.read_text("utf-8"))
    except (OSError, ValueError):
        return []


def feed():
    """Ideas that Claude has put on the internet, so that the Mac and the phone both get them. Every idea has an `id`.
    A higher `rev` means that Claude changed it, for example after a comment."""
    fed[0] = time.time()
    items = call("The idea list", "GET", config.FEED_URL, tries=1, timeout=8).json()["ideas"]
    with lock:
        drafts, old = everything(), gone()
        known = {d["feed"]: d for d in drafts if d.get("feed")}
        named = {d["title"]: d for d in drafts if d["title"] and not d.get("feed")}
        for i in items:
            try:
                s, key, rev = script.tidy(i), str(i["id"]), int(i.get("rev", 1))
            except (Problem, KeyError, ValueError, TypeError):
                continue                                # one bad entry must not hold up the others
            d = known.get(key) or named.get(s["title"])
            if d is None:
                if key not in old:
                    put(new(s["title_en"] or s["title"]), status="stock", feed=key, rev=rev, **s)
            elif not d.get("feed"):
                put(d, feed=key, rev=rev)               # it came here another way before
            elif rev > d.get("rev", 1) and d["status"] not in BUSY and not d.get("posts"):
                put(d, rev=rev, rejected=[], asks=False, **s)
                if i.get("reply"):
                    say(d["id"], "claude", str(i["reply"]))
                    d = get(d["id"])
                if d["status"] in ("script", "ready", "error"):
                    start_again(d)


def freshen():
    try:
        feed()
    except (Problem, ValueError, KeyError, TypeError):
        pass                                            # no internet: what is here is still good


def opened():
    """The person started the app: look for new ideas, then suggest five. On a phone, going back to the app within an
    hour doesn't count as a start."""
    last = max((d.get("shown") or 0 for d in everything()), default=0)
    fresh = not config.PHONE or time.time() - last > 3600 or not any(d["status"] == "idea" for d in everything())
    choosing[0] = fresh

    def go():
        freshen()
        if fresh:
            suggest()
        choosing[0] = False
    threading.Thread(target=go, daemon=True).start()


def show(drafts, scripts=()):
    """Puts ideas on the page, in this order."""
    now = time.time()
    for i, d in enumerate(drafts):
        put(d, status="idea", shown=now - i / 1000, **(scripts[i] if scripts else {}))


def suggest():
    """Five suggestions that haven't been on the page yet. When the stock runs out, the longest unseen ones come back.
    Ideas with a comment stay where they are."""
    with lock:
        drafts = everything()
        stock = sorted((d for d in drafts if d["status"] == "stock"), key=lambda d: d["created"])
        seen = sorted((d for d in drafts if d["status"] == "earlier"), key=lambda d: d.get("shown", 0))
        now = [d for d in drafts if d["status"] == "idea" and not d.get("comments")]
        now.sort(key=lambda d: d.get("shown") or d["created"], reverse=True)
        fresh = (stock + seen)[:AT_ONCE]
        for d in now[max(0, AT_ONCE - len(fresh)):]:    # what is on the page makes room, unless nothing else is left
            put(d, status="earlier")
        show(fresh + now[:max(0, AT_ONCE - len(fresh))])


def make(d, comment):
    """The person picked an idea. Without a comment it is made at once; with one, Claude changes the script first."""
    if d["status"] != "idea":
        raise Problem("This idea has already been used.")
    if comment.strip():
        say(d["id"], "you", comment)
        put(get(d["id"]), status="script")
    else:
        start_again(d)


def carry_on(changed):
    """New keys or a new voice: go on with the videos that were held up by them."""
    for d in reversed(everything()):
        if d["status"] == "error" and d["scenes"] and (d.get("held") or changed == "keys"):
            start_again(d)
        elif d["status"] == "ready" and d.get("test_voice") and changed == "voice":
            start_again(d)


def watch():
    """Scripts come in every few seconds. When Claude improves the app's own files, it restarts once it is idle."""
    stamp = lambda: max(p.stat().st_mtime for p in config.APP.glob("*.py"))
    first = stamp()
    while True:
        time.sleep(2)
        try:
            take_scripts()
            if time.time() - fed[0] > 90 and any(d["status"] == "script" and d.get("feed") for d in everything()):
                freshen()                               # an idea that was commented on may have its answer by now
            now = stamp()
            if not config.PHONE and now != first and time.time() - now > 6 and not any(d["status"] in BUSY for d in everything()):
                os._exit(75)
        except Exception:
            traceback.print_exc()


def start_again(d):
    put(d, status="waiting", step="Waiting", error="", held=False)
    jobs.put(d["id"])
    on_work[0]()


def worker():
    while True:
        vid = jobs.get()
        try:
            d = get(vid)
        except Problem:
            continue
        try:
            build(d)
            put(d, status="ready", step="", error="", done=time.time())
        except Problem as e:
            put(d, status="error", error=str(e), held=isinstance(e, KeyMissing), done=time.time())
        except Exception:
            traceback.print_exc()
            put(d, status="error", error="Something unexpected went wrong. Press Try again.", done=time.time())


def build(d):
    folder = path_of(d["id"])
    work = folder / "work"
    work.mkdir(exist_ok=True)
    do_voice(d, work)
    do_shots(d)
    edit(d, folder, work)


def do_voice(d, work):
    s = config.load()
    mark = json.dumps([[sc["text"] for sc in d["scenes"]], s["voice_id"] if s["eleven_key"] else "", s["eleven_model"],
                       s["voice_speed"]])
    if d.get("voice_mark") != mark or not (work / d["voice_file"]).exists():
        put(d, status="working", step="Recording the voice")
        audio, words, test = voice.speak(d["scenes"], work)
        put(d, voice_file=audio.name, words=words, test_voice=test, voice_mark=mark,
            voice_name="" if test else s["voice_name"])
    put(d, status="working", step="Timing the voice")
    pauses = {i: float(it.get("think", 1.8)) for i, sc in enumerate(d["scenes"]) for it in sc.get("show") or [] if it["type"] == "quiz"}
    _, said, starts, total, holds = cut.tighten(work / d["voice_file"], d["words"], d["scenes"], pauses, work)
    ends, n = starts[1:] + [total + 0.15], 0
    for i, (sc, a, b) in enumerate(zip(d["scenes"], starts, ends)):
        k = len(sc["text"].split())
        sc["start"], sc["length"] = a, b - a
        sc["cuts"] = cut.moments(said[n:n + k], a, b, holds.get(i))
        n += k
    put(d, said=said, seconds=total + 0.15, holds={str(i): h for i, h in holds.items()})


def do_shots(d):
    """Every scene gets several different clips when there are enough, so the picture keeps moving."""
    put(d, status="working", step="Finding clips")
    used = {s["id"] for x in everything() if x["id"] != d["id"] for sc in x["scenes"] for s in sc.get("shots", []) if s.get("id")}
    here = set(d["rejected"]) | {s["id"] for sc in d["scenes"] for s in sc["shots"] if s.get("id")}
    for i, sc in enumerate(d["scenes"]):
        if sc["own"]:
            sc["shots"] = [{"own": sc["own"]}]
            continue
        sc["shots"] = [s for s in sc["shots"] if s.get("id")]
        if not sc["shots"]:
            sc["shots"] = footage.find(sc, used, here, min(4, len(sc["cuts"])))
            here |= {s["id"] for s in sc["shots"]}
        if not sc["shots"]:
            raise Problem("No stock clip found for scene %d (\"%s\"). Change its search words, or pick one of your "
                          "own clips." % (i + 1, sc["search"]))
        put(d)


def edit(d, folder, work):
    """Cuts on the chosen moments. When a clip is on screen twice in a row, the second time is a close-up."""
    put(d, step="Preparing the clips")
    plan, played, frame = [], {}, lambda t: round(t * render.FPS)
    last = frame(d["seconds"])
    for sc in d["scenes"]:
        cuts, clips = [frame(t) for t in sc["cuts"]], sc["shots"]
        ends, before, turn = cuts[1:] + [min(last, frame(sc["start"] + sc["length"]))], None, 0
        for j, (a, b) in enumerate(zip(cuts, ends)):
            if b <= a:
                continue
            pick = clips[j if len(cuts) <= len(clips) else j * len(clips) // len(cuts)]
            turn, before, seconds = turn + 1 if pick is before else 0, pick, (b - a) / render.FPS
            clip = footage.own(pick["own"]) if pick.get("own") else footage.fetch(pick, work)
            info = media.probe(clip)
            begin = played.get(clip, 0.0 if pick.get("own") else min(1.0, max(0.0, (info["seconds"] - seconds) / 2)))
            if begin + seconds > info["seconds"]:
                begin = 0.0
            played[clip] = begin + seconds
            near, focus = 1.32 if turn % 2 else 1.0, float(pick.get("focus", 0.5))
            key = hashlib.sha1(("3 %s %s %.2f %d %.2f %.2f" % (clip, clip.stat().st_mtime, begin, b - a, near, focus)).encode()).hexdigest()[:12]
            piece = work / ("shot_%s.mp4" % key)
            if not piece.exists():
                render.shot(clip, begin, b - a, near, focus, piece)
            plan.append({"file": piece, "from": a, "frames": b - a, "tall": render.is_tall(info), "opens": j == 0 and a > 0,
                         "way": len(plan) % 4})
    keep = {p["file"] for p in plan}
    for old in work.glob("shot_*.mp4"):
        if old not in keep:
            old.unlink()
    put(d, step="Making the video")
    s = config.load()
    tracks = config.files(config.MUSIC, config.AUDIO_EXT) or config.files(config.OWN_MUSIC, config.AUDIO_EXT)
    music = random.Random(d["id"]).choice(tracks) if s["music"] and tracks else None
    render.finish(d, plan, work / "voice_cut.wav", music, s["music_volume"], work, folder)
    put(d, music=music.name if music else "", version=time.time())


def change(d, new):
    """Saves edits. Returns True when the video itself has to be made again."""
    again = False
    if "scenes" in new:
        if len(new["scenes"]) != len(d["scenes"]):
            raise Problem("The scenes changed while you were editing. Reload the page.")
        for old, n in zip(d["scenes"], new["scenes"]):
            text, search, own = " ".join(n["text"].split()), n["search"].strip(), n.get("own", "")
            if not text:
                raise Problem("A scene can't be empty.")
            if own:
                footage.own(own)
            if search != old["search"] or own != old["own"]:
                old["shots"] = []
                again = True
            if text != old["text"]:
                old["en"] = old["tr"] = ""
                again = True
            old.update(text=text, search=search, own=own)
    for k in ("title", "description"):
        if k in new:
            if k == "title" and new[k].strip() != d[k]:
                d["title_en"] = d["title_tr"] = ""
            d[k] = new[k].strip()
    d["title"] = d["title"][:100]
    if "hashtags" in new:
        d["hashtags"] = script.hashtags(new["hashtags"].replace(",", " ").split())
    for k in ("instagram", "tiktok"):
        if k in new:
            words = str(new[k]["text"]).strip()
            old = d.get(k) or {}
            d[k] = dict(old, text=words, hashtags=script.hashtags(new[k]["hashtags"].replace(",", " ").split()))
            if words != old.get("text"):
                d[k].update(en="", tr="")
    if "ai_label" in new:
        d["ai_label"] = bool(new["ai_label"])
    put(d)
    return again


def swap(d, i):
    sc = d["scenes"][i]
    d["rejected"] += [s["id"] for s in sc["shots"] if s.get("id")]
    sc["shots"], sc["own"] = [], ""


def full_text(d, service="youtube"):
    """What stands next to the video. Instagram and TikTok have no title field and get their own shorter text."""
    own = d.get(service) if service != "youtube" else None
    if own and own.get("text"):
        return (own["text"][:2000] + "\n\n" + " ".join("#" + t for t in own["hashtags"])).strip()
    names = sorted({s["by"] for sc in d["scenes"] for s in sc["shots"] if s.get("by")})
    parts = [d["description"]] if service == "youtube" else [d["title"], d["description"][:1200]]
    if d.get("source_url"):
        parts.append("Źródło: " + d["source_url"])
    if any(s.get("id") for sc in d["scenes"] for s in sc["shots"]):
        parts.append("Klipy: Pixabay" + (" (%s)" % ", ".join(names) if names else "") + " https://pixabay.com")
    parts.append(" ".join("#" + t for t in d["hashtags"]))
    return "\n\n".join(p for p in parts if p.strip())[:4900 if service == "youtube" else 2150]


def approve(d, ids, when, privacy, due):
    """Sends the video to the ticked channels. What is already sent never goes out twice."""
    if when not in ("queue", "time", "now") or privacy not in ("public", "unlisted", "private"):
        raise Problem("Choose when to publish.")
    if when == "time" and not due:
        raise Problem("Choose a date and time.")
    if d["test_voice"]:
        raise Problem("This one uses the Mac's test voice, which isn't licensed for publishing. Add your ElevenLabs "
                      "voice in Settings and press Rebuild video.")
    if not d["title"]:
        raise Problem("Add a title first.")
    config.need("buffer_key", "Buffer")
    chosen = [c for c in config.load()["buffer_channels"] if c["id"] in ids and c["id"] not in (d.get("posts") or {})]
    if not chosen:
        raise Problem("Tick at least one place to publish.")
    if privacy != "public" and any(c["service"] != "youtube" for c in chosen):
        raise Problem("Instagram and TikTok posts are always public here. For a private test, tick only YouTube.")
    with lock:
        if get(d["id"])["status"] not in ("ready", "sent"):
            raise Problem("This video is already on its way.")
        put(d, status="sending", step="Sending to Buffer", error="")
    on_work[0]()

    def go():
        failed = []
        try:
            if d.get("asset_of") != d["version"]:
                put(d, assets={}, asset_of=d["version"])
            for c in chosen:
                put(d, step="Sending to " + c["site"])
                file = "social.mp4" if c["service"] != "youtube" and (path_of(d["id"]) / "social.mp4").exists() else "video.mp4"
                try:
                    if file not in d["assets"]:
                        d["assets"][file] = buffer_api.upload(path_of(d["id"]) / file)
                        put(d)
                    post = buffer_api.publish(d["assets"][file], c, d, full_text(d, c["service"]), privacy, when, due)
                    d.setdefault("posts", {})[c["id"]] = {
                        "site": c["site"], "post": post, "when": when, "due": due, "at": time.time(),
                        "privacy": privacy if c["service"] == "youtube" else "public", "remind": c["remind"]}
                    put(d)
                except Problem as e:
                    failed.append("%s: %s" % (c["site"], e))
        except Problem as e:
            failed.append(str(e))
        except Exception:
            traceback.print_exc()
            failed.append("Sending stopped unexpectedly. Look in Buffer before you try again.")
        if d.get("posts") and not failed:
            shutil.rmtree(str(path_of(d["id"]) / "work"), ignore_errors=True)
        put(d, status="sent" if d.get("posts") else "ready", step="", error=" ".join(failed), done=time.time())
    threading.Thread(target=go, daemon=True).start()


def remove(d):
    if d["status"] in ("working", "sending"):
        raise Problem("Wait until this step is finished, then delete it.")
    if d.get("feed"):
        config.write_json(config.GONE, gone() + [d["feed"]])
    shutil.rmtree(str(path_of(d["id"])), ignore_errors=True)


def fresh_channels(older_than=0):
    """Notices channels that were connected in Buffer after the key was saved."""
    s = config.load()
    if s["buffer_key"] and time.time() - s["buffer_checked"] > older_than:
        try:
            buffer_api.find_channels()
        except Problem:
            pass


def begin():
    """After a restart, pick up whatever was unfinished."""
    for d in reversed(everything()):
        if d["status"] in ("waiting", "working") or (d["status"] == "error" and d.get("held")):
            start_again(d)
        elif d["status"] == "sending":
            put(d, status="sent" if d.get("posts") else "ready", step="",
                error="The app closed while sending. Look in Buffer before you send it again.")
    if config.load()["buffer_key"]:
        threading.Thread(target=fresh_channels, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
