"""Stand-ins for ElevenLabs, Pixabay, Buffer and the idea list, so that the app can be tested without accounts."""
import base64, os, re, subprocess, tempfile
from flask import Flask, jsonify, request, send_file
import imageio_ffmpeg
app, LOG, FF = Flask("mock"), [], imageio_ffmpeg.get_ffmpeg_exe()
KINDS = ["testsrc2=s=1920x1080:r=25", "mandelbrot=s=1920x1080:r=25", "gradients=s=1920x1080:r=25:c0=orange:c1=navy", "smptehdbars=s=1920x1080:r=25",
         "testsrc2=s=1080x1920:r=30", "gradients=s=1280x720:r=30:c0=green:c1=white"]
ORG, IDS = "o" * 24, {"youtube": "y" * 24, "instagram": "i" * 24, "tiktok": "t" * 24}


def run(*a): subprocess.run([FF, "-y", "-loglevel", "error", *map(str, a)], check=True)


@app.get("/v1/voices")
def voices(): return jsonify(voices=[{"voice_id": "v1", "name": "Marek", "labels": {"language": "pl", "gender": "male"}, "preview_url": ""}])


@app.get("/v1/shared-voices")
def shared(): return jsonify(voices=[])


@app.get("/v1/voices/<v>/settings")
def manner(v): return jsonify(stability=.6, similarity_boost=.7, style=None, use_speaker_boost=True, speed=1.0)


@app.post("/v1/text-to-speech/<v>/with-timestamps")
def tts(v):
    d, t, cs, st, en, parts = tempfile.mkdtemp(), 0, [], [], [], []
    for i, tok in enumerate(re.findall(r"\S+\s*", request.get_json()["text"])):
        w = f"{d}/{i}.wav"
        subprocess.run(["espeak-ng", "-v", "pl", "-s", "210", "-w", w + "r", tok.strip()], check=True)
        pause = .28 if tok.strip()[-1] in ".?!" else .1 if tok.strip()[-1] in ",:" else 0
        run("-f", "wav", "-i", w + "r", "-af", f"silenceremove=1:0:-50dB,areverse,silenceremove=1:0:-50dB,areverse,apad=pad_dur={pause + .02}", "-ar", 44100, "-ac", 1, w)
        long = (os.path.getsize(w) - 44) / 88200
        for k, c in enumerate(tok):
            cs.append(c); st.append(t + (long - pause) * k / len(tok)); en.append(t + (long - pause) * (k + 1) / len(tok))
        parts.append(f"file '{w}'\n"); t += long
    open(d + "/l", "w").writelines(parts)
    run("-f", "concat", "-safe", 0, "-i", d + "/l", "-b:a", "128k", d + "/o.mp3")
    return jsonify(audio_base64=base64.b64encode(open(d + "/o.mp3", "rb").read()).decode(),
                   alignment={"characters": cs, "character_start_times_seconds": st, "character_end_times_seconds": en})


@app.get("/pixabay")
def pixabay():
    a = request.args
    if a["key"] != "good": return "[ERROR 400] Invalid or missing API key", 400
    n = int(a["id"]) if "id" in a else 7
    tall = n % len(KINDS) == 4
    return jsonify(hits=[{"id": n, "pageURL": "https://pixabay.com/videos/id-%d/" % n, "duration": 8, "user": "Test", "tags": a.get("q", "x"), "videos": {
        "medium": {"url": "%sclip/%d" % (request.host_url, n % len(KINDS)), "width": 1080 if tall else 1920, "height": 1920 if tall else 1080, "thumbnail": ""}}}])


@app.get("/clip/<int:n>")
def clip(n):
    p = "/tmp/clip%d.mp4" % n
    if not os.path.exists(p): run("-f", "lavfi", "-i", KINDS[n], "-t", 8, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", p + ".mp4"); os.replace(p + ".mp4", p)
    return send_file(p)


@app.get("/feed")
def feed(): return send_file(os.path.abspath("ideas/feed.json"))


@app.post("/buffer")
def buffer():
    b = request.get_json(); q = b["query"]; LOG.append(b)
    if "organizations" in q: return jsonify(data={"account": {"organizations": [{"id": ORG}]}})
    if "channels(" in q:
        return jsonify(data={"channels": [dict(id=i, name="dziwny", displayName="Dziwny Jest świat", service=s, type="business", isDisconnected=False, isLocked=False) for s, i in IDS.items()]})
    return jsonify(data={"createPost": {"post": {"id": "c" * 24}}})


@app.post("/uploads")
def uploads(): LOG.append({"upload": len(request.get_data())}); return jsonify(id="b" * 24, status="ready", type="video"), 201


@app.get("/log")
def log(): return jsonify(LOG)


app.run("0.0.0.0", 5999, threaded=True)
