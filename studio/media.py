"""Small helpers around FFmpeg."""
import os
import re
import subprocess
from config import Problem

FFMPEG = os.environ.get("STUDIO_FFMPEG")    # the Android app brings its own
if not FFMPEG:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def run(args, what):
    p = subprocess.run([FFMPEG, "-hide_banner", "-y", "-loglevel", "error"] + [str(a) for a in args],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise Problem("%s failed: %s" % (what, p.stderr.decode("utf-8", "replace").strip()[-300:]))


def probe(path):
    """Length and shown size of a file, turned the way a player would show it."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = p.stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    seconds = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    m = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", out)
    w, h = (int(m[1]), int(m[2])) if m else (0, 0)
    m = re.search(r"rotation of (-?[\d.]+)", out)
    if m and round(abs(float(m[1]))) % 180 == 90:
        w, h = h, w
    return {"seconds": seconds, "w": w, "h": h}
