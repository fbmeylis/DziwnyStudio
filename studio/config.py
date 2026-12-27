"""Folders, settings and keys. Keys stay in settings.json on this computer, readable only by you."""
import json
import os
import threading
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("STUDIO_ROOT", APP.parent))
CLIPS = ROOT / "My clips"
MUSIC = ROOT / "Music"
VIDEOS = ROOT / "Videos"
CACHE = ROOT / ".cache"
COMMENTS = ROOT / "comments.json"    # what the person wants to tell Claude in general
SCRIPTS = ROOT / "Scripts"          # Claude puts finished scripts here, from the chat
FONT = APP / "assets" / "Poppins-BoldItalic.ttf"
OWN_MUSIC = APP / "assets" / "music"    # made for this app, used when the Music folder is empty
SETTINGS = ROOT / "settings.json"
GONE = ROOT / "gone.json"           # ideas that were deleted here, so they don't come back

PHONE = os.environ.get("STUDIO_PHONE") == "1"       # the Android app runs the same code
DEVICE = "phone" if PHONE else "Mac"
SECRET = os.environ.get("STUDIO_SECRET", "")        # on a phone, keeps other apps out

# Service addresses. The STUDIO_* variables exist only so the app can be tested without real accounts.
ELEVEN_URL = os.environ.get("STUDIO_ELEVEN_URL", "https://api.elevenlabs.io")
PIXABAY_URL = os.environ.get("STUDIO_PIXABAY_URL", "https://pixabay.com/api/videos/")
BUFFER_URL = os.environ.get("STUDIO_BUFFER_URL", "https://api.buffer.com")
BUFFER_UPLOAD_URL = os.environ.get("STUDIO_BUFFER_UPLOAD_URL", "https://uploads.buffer.com/uploads")

FEED_URL = os.environ.get("STUDIO_FEED_URL", "https://raw.githubusercontent.com/fbmeylis/DziwnyStudio/main/ideas/feed.json")
STICKER_URL = os.environ.get("STUDIO_STICKER_URL", "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets/")

KEYS = ("eleven_key", "pixabay_key", "buffer_key")
DEFAULTS = {
    "eleven_key": "", "pixabay_key": "", "buffer_key": "",
    "voice_id": "", "voice_name": "", "voice_speed": 1.12,
    "eleven_model": "eleven_multilingual_v2",
    "buffer_org": "", "buffer_channels": [], "buffer_checked": 0,
    "music": True,
    "music_volume": 12,
}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac"}
_lock = threading.RLock()

for folder in (CLIPS, MUSIC, VIDEOS, SCRIPTS, CACHE):
    folder.mkdir(parents=True, exist_ok=True)


class Problem(Exception):
    """Something the person can fix. The text is shown to them as it is."""


class KeyMissing(Problem):
    """Work stops here and goes on by itself once the key is saved."""


def load():
    with _lock:
        data = dict(DEFAULTS)
        if SETTINGS.exists():
            try:
                data.update(json.loads(SETTINGS.read_text("utf-8")))
            except ValueError:
                pass
        return data


def save(changes):
    with _lock:
        data = load()
        data.update({k: v for k, v in changes.items() if k in DEFAULTS})
        write_json(SETTINGS, data)
        return data


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(str(tmp), str(path))


def need(key, name):
    value = load().get(key, "")
    if not value:
        raise KeyMissing("Add your %s key in Settings. This video then goes on by itself." % name)
    return value


def files(folder, ext):
    return sorted((p for p in folder.iterdir() if p.suffix.lower() in ext and not p.name.startswith(".")),
                  key=lambda p: p.name.lower())
