"""Dziwny Studio: runs only on this computer or phone, at http://localhost:5077"""
import hmac
import json
import logging
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from flask import Flask, jsonify, redirect, request, send_file
from werkzeug.exceptions import HTTPException
import buffer_api
import config
import footage
import media
import pipeline
import voice
from config import Problem

PORT = 5077
app = Flask(__name__, static_folder=None)
SMALL = ("id", "created", "source", "status", "step", "error", "title", "title_en", "title_tr", "pitch_en", "pitch_tr",
         "seconds", "test_voice", "posts", "asks", "shown", "feed")


@app.before_request
def only_this_computer():
    """Other websites open in the browser, and other apps on a phone, must not be able to use it."""
    if request.host not in ("localhost:%d" % PORT, "127.0.0.1:%d" % PORT):
        return "Not allowed", 403
    if config.SECRET and request.endpoint != "enter" and not hmac.compare_digest(request.cookies.get("studio", ""), config.SECRET):
        return "Not allowed", 403
    if request.method != "GET" and request.headers.get("X-Studio") != "1":
        return "Not allowed", 403


@app.errorhandler(Problem)
def problem(e):
    return jsonify(error=str(e)), 400


@app.errorhandler(Exception)
def crash(e):
    if isinstance(e, HTTPException):
        return jsonify(error=e.description), e.code
    traceback.print_exc()
    return jsonify(error="Something unexpected went wrong in the app. Tell Claude what you just did."), 500


@app.get("/enter/<key>")
def enter(key):
    if not config.SECRET or not hmac.compare_digest(key, config.SECRET):
        return "Not allowed", 403
    answer = redirect("/")
    answer.set_cookie("studio", key, httponly=True, samesite="Strict")
    return answer


@app.get("/")
def home():
    return send_file(config.APP / "index.html")


@app.get("/api/state")
def state():
    s, videos, stock = config.load(), [], 0
    for d in pipeline.everything():
        if d["status"] == "stock":
            stock += 1
            continue
        v = {k: d.get(k) for k in SMALL}
        if d["status"] == "idea":
            v["links"] = sorted({f["where"] for f in d["facts"] if f["where"].startswith("http")})
        videos.append(v)
    return jsonify(
        videos=videos, stock=stock, comments=pipeline.talk(), choosing=pipeline.choosing[0], phone=config.PHONE,
        clips=[p.name for p in config.files(config.CLIPS, config.VIDEO_EXT)],
        music=len(config.files(config.MUSIC, config.AUDIO_EXT)),
        has={k: bool(s[k]) for k in config.KEYS}, voice=s["voice_name"], channel=buffer_api.names(s["buffer_channels"]),
        settings={k: s[k] for k in ("voice_id", "voice_speed", "music", "music_volume")})


@app.post("/api/new")
def new():
    j = request.get_json()
    if not j.get("source", "").strip():
        raise Problem("Paste a link, an article or a topic first.")
    return jsonify(made=pipeline.add(j["source"], j.get("notes", "").strip(), j.get("clips", [])))


@app.get("/api/video/<vid>")
def one(vid):
    d = pipeline.get(vid)
    d.pop("words", None)
    d.pop("said", None)
    d["social"] = (pipeline.path_of(vid) / "social.mp4").exists()
    if d["status"] in ("ready", "sent"):
        pipeline.fresh_channels(older_than=1800)
        d["full_text"] = pipeline.full_text(d)
    s = config.load()
    d["channels"] = [dict(c, done=c["id"] in (d.get("posts") or {})) for c in s["buffer_channels"]]
    d["other_voice"] = s["voice_name"] if d.get("voice_mark") and not d.get("test_voice") and s["voice_id"] \
        and json.loads(d["voice_mark"])[1] != s["voice_id"] else ""
    return jsonify(d)


@app.post("/api/comment")
def comment():
    j = request.get_json()
    pipeline.say(str(j.get("id") or ""), "you", str(j.get("text") or ""))
    return jsonify(ok=True)


@app.post("/api/opened")
def opened():
    pipeline.opened()
    return jsonify(ok=True)


@app.post("/api/suggest")
def suggest():
    pipeline.suggest()
    return jsonify(ok=True)


@app.get("/video/<vid>.mp4")
def play(vid):
    return send_file(pipeline.path_of(vid) / "video.mp4", conditional=True)


@app.get("/cover/<vid>.jpg")
def cover(vid):
    """What the player shows before it plays: the moment that Instagram and TikTok use as the cover too."""
    video, picture = pipeline.path_of(vid) / "video.mp4", pipeline.path_of(vid) / "cover.jpg"
    if not picture.exists() or picture.stat().st_mtime < video.stat().st_mtime:
        media.run(["-ss", "0.6", "-i", video, "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "4", picture], "Making the cover")
    return send_file(picture)


@app.get("/social/<vid>.mp4")
def play_social(vid):
    return send_file(pipeline.path_of(vid) / "social.mp4", conditional=True)


def idle(vid):
    d = pipeline.get(vid)
    if d["status"] in pipeline.BUSY:
        raise Problem("This video is still being worked on.")
    if d.get("posts"):
        raise Problem("This video has already gone to Buffer. Change it there.")
    if d["status"] == "script":
        raise Problem("This one is waiting for its script. Ask for it in your chat with Claude.")
    return d


@app.post("/api/video/<vid>/<action>")
def act(vid, action):
    j = request.get_json(silent=True) or {}
    if action == "delete":
        pipeline.remove(pipeline.get(vid))
        return jsonify(ok=True)
    if action == "make":
        pipeline.make(pipeline.get(vid), str(j.get("comment") or ""))
        return jsonify(ok=True)
    if action == "no":                                  # kept, so that Claude doesn't suggest it again
        pipeline.put(pipeline.get(vid), status="no")
        return jsonify(ok=True)
    if action == "back":
        d = pipeline.get(vid)
        if d["status"] == "earlier":
            pipeline.show([d])
        return jsonify(ok=True)
    if action == "approve" and pipeline.get(vid).get("posts"):
        pipeline.approve(pipeline.get(vid), j.get("channels") or [], j.get("when"), j.get("privacy"), j.get("due"))
        return jsonify(ok=True)
    d = idle(vid)
    again = False
    if action == "save":
        again = pipeline.change(d, j)
    elif action == "swap":
        pipeline.change(d, j)
        pipeline.swap(d, int(j["scene"]))
        again = True
    elif action == "rebuild":
        pipeline.change(d, j)
        again = True
    elif action == "approve":
        if pipeline.change(d, j):
            pipeline.start_again(d)
            raise Problem("You changed the script or clips, so the video is being made again. Watch it, then approve.")
        pipeline.approve(d, j.get("channels") or [], j.get("when"), j.get("privacy"), j.get("due"))
        return jsonify(ok=True)
    else:
        raise Problem("Unknown action.")
    if again:
        pipeline.start_again(d)
    return jsonify(again=again)


@app.post("/api/settings")
def settings():
    j = request.get_json()
    changes = {k: j[k].strip() for k in config.KEYS if j.get(k, "").strip()}
    for value in changes.values():
        if not value.isascii() or "*" in value:
            raise Problem("That's the hidden version of the key, with dots. Press the copy icon next to the key, "
                          "then paste again.")
        if len(value.split()) > 1:
            raise Problem("That doesn't look like a key. Copy only the key itself, without other text.")
    if "buffer_key" in changes:
        changes.update(buffer_org="", buffer_channels=[], buffer_checked=0)
    if "music_volume" in j:
        changes["music_volume"] = max(0, min(40, int(j["music_volume"])))
    if "voice_speed" in j:
        changes["voice_speed"] = max(0.7, min(1.2, float(j["voice_speed"])))
    if "music" in j:
        changes["music"] = bool(j["music"])
    config.save(changes)
    if "pixabay_key" in changes:
        pipeline.carry_on("keys")
    return jsonify(ok=True)


@app.post("/api/voice")
def pick_voice():
    j = request.get_json()
    voice.choose(str(j["id"]), str(j.get("owner") or ""), str(j["name"]))
    pipeline.carry_on("voice")
    return jsonify(ok=True)


@app.post("/api/check/<what>")
def check(what):
    """Tries a key straight away, so problems show up here and not in the middle of a video."""
    if what == "eleven_key":
        return jsonify(text="Working. Choose a voice below", voices=voice.voices())
    if what == "pixabay_key":
        footage.search("bee %d" % time.time(), config.need("pixabay_key", "Pixabay"))
        return jsonify(text="Working")
    if what == "buffer_key":
        return jsonify(text="Connected: " + buffer_api.names(buffer_api.find_channels()))
    raise Problem("Unknown check.")


@app.post("/api/clip")
def add_clip():
    """A clip picked on the phone. On the Mac, clips are put into the folder by hand."""
    f = request.files["clip"]
    name = re.sub(r"[^\w. -]", "_", f.filename or "clip.mp4").strip(". ")[-80:] or "clip.mp4"
    if "." + name.rsplit(".", 1)[-1].lower() not in config.VIDEO_EXT:
        raise Problem("Pick a video in MP4, MOV or WebM format.")
    f.save(str(config.CLIPS / name))
    return jsonify(name=name)


@app.post("/api/open/<what>")
def open_folder(what):
    folder = {"clips": config.CLIPS, "music": config.MUSIC}[what]
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    return jsonify(ok=True)


def already_running():
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


def ask_for_suggestions():
    """Starting it while it is open counts as a start too."""
    ask = urllib.request.Request("http://localhost:%d/api/opened" % PORT, b"{}", {"Content-Type": "application/json", "X-Studio": "1"})
    try:
        urllib.request.urlopen(ask, timeout=20).close()
    except OSError:
        pass


def serve():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app.run("127.0.0.1", PORT, threaded=True, debug=False)


if __name__ == "__main__":
    started_by_you = "--no-browser" not in sys.argv     # the app restarts itself after an update, with this flag
    if already_running():
        if started_by_you:
            ask_for_suggestions()
        webbrowser.open("http://localhost:%d" % PORT)
        sys.exit("Dziwny Studio is already open.")
    if started_by_you:
        pipeline.take_scripts(starting=True)
        pipeline.opened()
    pipeline.begin()
    if started_by_you:
        threading.Timer(1.0, lambda: webbrowser.open("http://localhost:%d" % PORT)).start()
    print("\n  Dziwny Studio is running at http://localhost:%d\n  Keep this window open. Close it to stop.\n" % PORT)
    serve()
