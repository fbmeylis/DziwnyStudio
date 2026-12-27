"""Reads the script aloud and works out when every word is spoken."""
import base64
import re
import shutil
import subprocess
import sys
import config
import media
from config import KeyMissing, Problem
from net import call


def voices():
    """Polish voices only: first the ones in the person's account, then the most used ones in the library."""
    head = {"xi-api-key": config.need("eleven_key", "ElevenLabs")}
    mine = call("ElevenLabs", "GET", config.ELEVEN_URL + "/v1/voices", headers=head, timeout=30).json()["voices"]
    out = [{"id": v["voice_id"], "owner": "", "name": v["name"], "sample": v.get("preview_url") or "",
            "about": about(v.get("labels") or {})} for v in mine if polish(v)]
    try:
        found = call("ElevenLabs", "GET", config.ELEVEN_URL + "/v1/shared-voices", headers=head, timeout=30,
                     params={"language": "pl", "page_size": 100}).json().get("voices", [])
    except Problem:
        found = []                                      # the library is a bonus, the own voices still work
    have = {v["name"].lower() for v in out} | {v["id"] for v in out}
    found = [v for v in found if (v.get("language") or "pl") == "pl" and (v.get("rate") or 1) <= 1
             and v["voice_id"] not in have and v["name"].lower() not in have]
    found.sort(key=lambda v: -(v.get("usage_character_count_1y") or 0))
    return out + [{"id": v["voice_id"], "owner": v["public_owner_id"], "name": v["name"],
                   "sample": v.get("preview_url") or "", "about": about(v)} for v in found[:40]]


def polish(v):
    return (v.get("labels") or {}).get("language") == "pl"


def about(v):
    return ", ".join(str(v[k]).replace("_", " ") for k in ("gender", "age", "descriptive", "use_case") if v.get(k))


def choose(vid, owner, name):
    """A library voice is first added to the person's ElevenLabs account, as ElevenLabs asks."""
    if owner:
        head = {"xi-api-key": config.need("eleven_key", "ElevenLabs")}
        vid = call("ElevenLabs", "POST", "%s/v1/voices/add/%s/%s" % (config.ELEVEN_URL, owner, vid), tries=1,
                   headers=head, json={"new_name": name[:90]}, timeout=30).json()["voice_id"]
    config.save({"voice_id": vid, "voice_name": name})


def speak(scenes, work):
    """Returns (audio file, words with times, is it only the test voice)."""
    s = config.load()
    if s["eleven_key"] and s["voice_id"]:
        return eleven(scenes, work, s) + (False,)
    return test_voice(scenes, work) + (True,)


def manner(s):
    """The voice's own settings, only quicker."""
    try:
        own = call("ElevenLabs", "GET", "%s/v1/voices/%s/settings" % (config.ELEVEN_URL, s["voice_id"]), tries=1,
                   headers={"xi-api-key": s["eleven_key"]}, timeout=30).json()
    except Problem:
        own = {}                                        # the key may not be allowed to read them
    keep = {k: own[k] for k in ("stability", "similarity_boost", "style", "use_speaker_boost") if own.get(k) is not None}
    return dict({"stability": 0.45, "similarity_boost": 0.8}, **keep, speed=max(0.7, min(1.2, float(s["voice_speed"]))))


def eleven(scenes, work, s):
    text = " ".join(sc["text"] for sc in scenes)
    data = call("ElevenLabs", "POST", "%s/v1/text-to-speech/%s/with-timestamps" % (config.ELEVEN_URL, s["voice_id"]),
                params={"output_format": "mp3_44100_128"}, headers={"xi-api-key": s["eleven_key"]},
                json={"text": text, "model_id": s["eleven_model"], "voice_settings": manner(s)}, timeout=300).json()
    audio = work / "voice.mp3"
    audio.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment")
    if not al:
        raise Problem("ElevenLabs sent no timing for the captions. Press Try again.")
    words = words_from_letters(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"])
    return audio, words


def words_from_letters(chars, starts, ends):
    words, now = [], None
    for c, a, b in zip(chars, starts, ends):
        if c.isspace():
            now = None
        elif now is None:
            now = {"t": c, "a": a, "b": b}
            words.append(now)
        else:
            now["t"] += c
            now["b"] = b
    return words


def test_voice(scenes, work):
    """The Mac's own Polish voice. Free, for trying things out only: Buffer upload stays locked with it."""
    parts, words, t = [], [], 0.0
    for i, sc in enumerate(scenes):
        for j, line in enumerate(re.findall(r"[^.!?…]+[.!?…]*", sc["text"])):
            if not line.strip():
                continue
            wav = work / ("say_%d_%d.wav" % (i, j))
            local_say(line.strip(), wav)
            length = media.probe(wav)["seconds"]
            words += spread(line.split(), t, length)
            parts.append(wav)
            t += length
    lst = work / "say.txt"
    lst.write_text("".join("file '%s'\n" % p.name for p in parts), "utf-8")
    audio = work / "voice.wav"
    media.run(["-f", "concat", "-i", lst, "-c", "copy", audio], "Joining the test voice")
    for p in parts + [lst]:
        p.unlink()
    return audio, words


def local_say(text, wav):
    if config.PHONE:
        raise KeyMissing("Add your ElevenLabs key and choose a voice in Settings. This video then goes on by itself.")
    if sys.platform == "darwin":
        raw = wav.with_suffix(".aiff")
        p = subprocess.run(["say", "-v", "Zosia", "-r", "190", "-o", str(raw), text], stderr=subprocess.PIPE)
        if p.returncode or not raw.exists():
            raise Problem("The Mac's Polish voice (Zosia) isn't installed. Add your ElevenLabs key in Settings, or add "
                          "Zosia in System Settings > Accessibility > Spoken Content.")
    elif shutil.which("espeak-ng"):
        raw = wav.with_suffix(".raw.wav")
        subprocess.run(["espeak-ng", "-v", "pl", "-s", "165", "-w", str(raw), text], check=True)
    else:
        raise Problem("Add your ElevenLabs key and choose a voice in Settings first.")
    media.run(["-i", raw, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", wav], "Preparing the test voice")
    raw.unlink()


def spread(tokens, start, length):
    """The test voice gives no word times, so share the sentence out by word length."""
    weights = [len(re.sub(r"\W", "", w)) + 1.5 + (2.5 if w[-1:] in ",;:–" else 0) for w in tokens]
    speech = max(length - 0.25, length * 0.8)
    out, t = [], start
    for w, k in zip(tokens, weights):
        d = speech * k / sum(weights)
        out.append({"t": w, "a": t, "b": t + d})
        t += d
    return out
