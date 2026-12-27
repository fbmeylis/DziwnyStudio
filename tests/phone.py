"""Uses the app on a virtual phone the way a person would: start, keys, voice, make a video, leave the app, review, send."""
import json, os, re, subprocess, sys, time
import imageio_ffmpeg, requests, websocket
APK, OUT = sys.argv[1], "test-results"
APP, B, C = "com.fbmeylis.dziwnystudio", "http://localhost:5077", {"studio": "test"}
FF = imageio_ffmpeg.get_ffmpeg_exe()
os.makedirs(OUT, exist_ok=True)
notes = open(OUT + "/result.txt", "w")


def say(*a): print(*a, flush=True); print(*a, file=notes, flush=True)
def adb(*a): return subprocess.run(["adb", *a], capture_output=True, text=True).stdout.strip()
def key(name): adb("shell", "input", "keyevent", "KEYCODE_" + name); time.sleep(1)
def get(p): return requests.get(B + p, cookies=C, timeout=30).json()
def ideas(): return [v for v in get("/api/state")["videos"] if v["status"] == "idea"]


def post(p, **j):
    r = requests.post(B + p, json=j, headers={"X-Studio": "1"}, cookies=C, timeout=60)
    assert r.ok, (p, r.status_code, r.text)
    return r.json()


def until(what, test, seconds):
    t = time.time()
    while time.time() - t < seconds:
        try:
            v = test()
            if v:
                say("%5.0f s  %s" % (time.time() - t, what))
                return v
        except (requests.RequestException, KeyError, StopIteration, IndexError):
            pass
        time.sleep(1)
    picture("failed")
    say("FAILED:", what)
    say(adb("logcat", "-d", "-t", "400", "python.stderr:V", "python.stdout:V", "AndroidRuntime:E", "System.err:W", "*:S"))
    sys.exit(1)


def picture(name):
    open("/tmp/s.png", "wb").write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)
    subprocess.run([FF, "-y", "-loglevel", "error", "-i", "/tmp/s.png", "-vf", "scale=540:-1", f"{OUT}/{name}.jpg"])


def page(js):
    """Runs a line of code in the page, through the debugging door that only test builds have."""
    adb("forward", "tcp:9333", "localabstract:webview_devtools_remote_" + adb("shell", "pidof", APP))
    ws = websocket.create_connection(requests.get("http://localhost:9333/json").json()[0]["webSocketDebuggerUrl"], suppress_origin=True)
    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "awaitPromise": True, "returnByValue": True}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 1:
            ws.close()
            return m["result"].get("result", {}).get("value", m["result"])


def launch():
    h = "http://10.0.2.2:5999"
    tests = f"STUDIO_ELEVEN_URL={h} STUDIO_PIXABAY_URL={h}/pixabay STUDIO_BUFFER_URL={h}/buffer STUDIO_BUFFER_UPLOAD_URL={h}/uploads STUDIO_FEED_URL={h}/feed"
    adb("shell", f"am start -W -n {APP}/.MainActivity --es tests '{tests}'")


def panel(name):
    adb("shell", "cmd", "statusbar", "expand-notifications"); time.sleep(2)
    picture(name)
    adb("shell", "cmd", "statusbar", "collapse"); time.sleep(1)


say(adb("install", "-r", APK))
adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
adb("logcat", "-c")
adb("forward", "tcp:5077", "tcp:5077")
adb("shell", "settings", "put", "global", "hide_error_dialogs", "1")     # the virtual phone's own home screen is slow
launch()
until("first start, five ideas on the page", lambda: len(ideas()) == 5, 240)
s = get("/api/state")
say("stock", s["stock"], "phone", s["phone"], [v["title_en"] for v in s["videos"]])
assert requests.get(B + "/api/state").status_code == 403, "other apps must be kept out"
until("page is shown", lambda: page("document.querySelectorAll('.idea').length") == 5, 60); time.sleep(2)
picture("1-home")
page("go('settings')"); time.sleep(3)
picture("2-settings")
page("go('home')"); time.sleep(1)
for k in ("pixabay_key", "eleven_key", "buffer_key"):
    post("/api/settings", **{k: "good"})
    say(k, post("/api/check/" + k)["text"])
post("/api/voice", id="v1", name="Marek")
v = next(v for v in s["videos"] if "BLUETOOTH" in v["title_en"])["id"]
page("[...document.querySelectorAll('.idea')].find(e => e.textContent.includes('BLUETOOTH')).querySelector('button.main').click()")
until("work has begun", lambda: get("/api/video/" + v)["status"] == "working", 30); time.sleep(3)
page(f"go('video','{v}')"); time.sleep(3)
picture("3-working")
key("HOME"); time.sleep(3)
panel("4-notification")
key("SLEEP")
last = [None]


def ready():
    d = get("/api/video/" + v)
    if d["step"] != last[0]:
        last[0] = d["step"]
        say("        ", time.strftime("%H:%M:%S"), d["status"], d["step"])
    return d if d["status"] in ("ready", "error") else None


d = until("video finished with the screen off", ready, 2400)
say(d["status"], d["error"], "%.1f s long" % (d["seconds"] or 0))
assert d["status"] == "ready", d["error"]
time.sleep(5); key("WAKEUP"); adb("shell", "wm", "dismiss-keyguard"); time.sleep(3)
panel("5-finished")
say("background service is gone:", "WorkService" not in adb("shell", "dumpsys", "activity", "services", APP))
launch(); time.sleep(3)
page(f"go('video','{v}')"); time.sleep(4)
picture("6-review")
for kind in ("video", "social"):
    raw = requests.get(f"{B}/{kind}/{v}.mp4", cookies=C).content
    open(f"/tmp/{kind}.mp4", "wb").write(raw)
    info = subprocess.run([FF, "-i", f"/tmp/{kind}.mp4"], capture_output=True, text=True).stderr
    say(kind, "%.1f MB" % (len(raw) / 1e6), re.findall(r"Duration: [\d:.]+|\d{3,4}x\d{3,4}|Audio: \w+", info))
    assert "1080x1920" in info and "aac" in info
subprocess.run([FF, "-y", "-loglevel", "error", "-i", "/tmp/video.mp4", "-vf", "fps=1/2,scale=200:-1,tile=8x2", "-frames:v", "1", OUT + "/7-video.jpg"])
page(f"Phone.save('{v}','video','Test wideo')"); time.sleep(5)
say("saved:", adb("shell", "ls -la '/sdcard/Movies/Dziwny Studio'"))
post(f"/api/video/{v}/approve", channels=[c["id"] for c in d["channels"]], when="queue", privacy="public")
until("sent to Buffer", lambda: get("/api/video/" + v)["status"] == "sent", 120)
say(len(requests.get("http://localhost:5999/log").json()), "calls to the Buffer stand-in")
page(f"Phone.share('{v}','social','Test')"); time.sleep(4)
picture("8-share")
key("BACK")
page("tell('idea \"X\" [x-1]', 'more funny please')"); time.sleep(4)
picture("9-claude")
key("BACK")
page("go('home')"); time.sleep(2); key("BACK"); time.sleep(2)
before = [x["id"] for x in ideas()]
adb("shell", "am", "force-stop", APP); time.sleep(2)
launch()
until("second start", lambda: get("/api/state")["phone"], 120); time.sleep(6)
say("same ideas within the hour:", before == [x["id"] for x in ideas()], len(before))
picture("10-again")
crash = adb("logcat", "-d", "AndroidRuntime:E", "*:S")
assert APP not in crash, crash
say("ALL GOOD")
