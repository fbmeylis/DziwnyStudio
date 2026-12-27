"""Timing: shortens dead air in the voice, makes room for quizzes, and finds the best moment for every cut."""
import array
import re
import wave
import media

RATE, HOP = 44100, 441                      # the voice is looked at in steps of 10 ms
LINKS = {"i", "a", "ale", "bo", "więc", "że", "żeby", "kiedy", "gdy", "gdyby", "jeśli", "który", "która", "które", "których",
         "dlatego", "potem", "czyli", "tylko", "aż", "ani", "bez"}
SHORTEST, BEST = 0.9, 1.7                   # seconds a picture stays on screen


def plain(word):
    return re.sub(r"[^\w]", "", word).lower()


def tighten(source, words, scenes, pauses, work):
    """Returns (audio, words, scene starts, total, {scene: (from, to) of its pause for thinking})."""
    raw, out = work / "voice_raw.wav", work / "voice_cut.wav"
    media.run(["-i", source, "-ac", "1", "-ar", RATE, "-c:a", "pcm_s16le", raw], "Preparing the voice")
    with wave.open(str(raw)) as w:
        pcm = array.array("h", w.readframes(w.getnframes()))
    peaks = [max(max(c), -min(c)) for c in (pcm[i:i + HOP] for i in range(0, len(pcm), HOP)) if c]
    quiet = sorted(peaks)[int(len(peaks) * .9)] * 0.04
    runs, begin = [], None
    for i, p in enumerate(peaks + [quiet + 1]):
        if p <= quiet and begin is None:
            begin = i
        elif p > quiet and begin is not None:
            if i - begin >= 9:
                runs.append((begin * HOP / RATE, i * HOP / RATE))
            begin = None
    length, last, n = len(pcm) / RATE, {}, 0
    for i, sc in enumerate(scenes):
        n += len(sc["text"].split())
        last[min(n, len(words)) - 1] = i
    edits, done = [], set()                 # (from, to, silence to put there instead)
    for a, b in runs:
        w = max((i for i, x in enumerate(words) if x["a"] < (a + b) / 2), default=-1)
        ends = w in last and w not in done
        keep = 0.03 if a < 0.02 else 0.3 if b > length - 0.02 else 0.24 if ends else \
            0.18 if words[w]["t"][-1:] in ".!?…" else 0.12
        extra = pauses.get(last[w], 0) if ends else 0
        if ends:
            done.add(w)
        if b - a > keep or extra:
            k = min(keep, b - a)
            edits.append((a + k / 2, b - k / 2, extra))
    for w, i in last.items():
        if i in pauses and w not in done:   # the voice ran straight on: open a gap after that word
            at = words[w + 1]["a"] - 0.02 if w + 1 < len(words) else length
            edits.append((at, at, pauses[i]))
    edits.sort()
    new, at, table, holds, now = array.array("h"), 0.0, [], {}, 0.0
    for a, b, extra in edits:
        new.extend(pcm[int(at * RATE):int(a * RATE)])
        table.append((at, a, now))
        now += a - at
        if extra:
            i = min((last[w] for w in last if words[w]["b"] >= a - 0.25), default=len(scenes) - 1)
            holds[i] = (now, now + extra)
            new.extend(array.array("h", bytes(2 * int(extra * RATE))))
            now += extra
        at = b
    new.extend(pcm[int(at * RATE):])
    table.append((at, length, now))

    def moved(t, stop=False):
        """Where a moment has gone. In a part that was cut out, words start after it and stop before it."""
        before = 0.0
        for a, b, to in table:
            if t < a:
                return before if stop else to
            before = to + b - a
            if t <= b:
                return to + t - a
        return before

    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(new.tobytes())
    raw.unlink()
    words = [{"t": x["t"], "a": moved(x["a"]), "b": max(moved(x["b"], True), moved(x["a"]) + 0.05)} for x in words]
    starts, n = [], 0
    for sc in scenes:
        starts.append(max(0.0, words[min(n, len(words) - 1)]["a"] - 0.06))
        n += len(sc["text"].split())
    starts[0] = 0.0
    return out, words, starts, len(new) / RATE, holds


def moments(words, start, end, hold=None):
    """When the picture changes inside a scene: at a breath, a comma or a linking word, never in the middle of a word.
    Every way of cutting is compared, and the one closest to the ideal rhythm on the strongest words wins."""
    stop = hold[0] if hold else end
    spots = [(start, 0.0)]
    for before, w in zip([None] + words[:-1], words):
        if before is None or w["a"] - 0.05 < start + 0.3 or w["a"] > stop - 0.3:
            continue
        mark = before["t"][-1:]
        worth = 2.2 if mark in ".!?…" else 1.5 if mark in ",;:–" else 0.8 if plain(w["t"]) in LINKS else \
            -0.6 if len(plain(before["t"])) <= 2 else 0.0
        spots.append((w["a"] - 0.05, worth))
    spots.append((stop, 0.0))
    best = [(0.0, None)] + [(1e9, None)] * (len(spots) - 1)
    for j in range(1, len(spots)):
        for i in range(j):
            size = spots[j][0] - spots[i][0]
            cost = best[i][0] + ((size - BEST) / 0.65) ** 2 + (30 * (SHORTEST - size) + 4 if size < SHORTEST else 0) - spots[j][1]
            if cost < best[j][0]:
                best[j] = (cost, i)
    cuts, j = [], len(spots) - 1
    while best[j][1]:
        j = best[j][1]
        cuts.append(spots[j][0])
    cuts = [start] + cuts[::-1]
    return cuts + ([stop] if hold else [])


def find(words, name):
    """The moment a word is said, or None. Endings may differ: 'maska' finds 'maskę' as well."""
    want = [plain(p) for p in str(name or "").split() if plain(p)]
    if not want:
        return None
    for test in (lambda a, b: a == b, lambda a, b: a.startswith(b[:max(3, len(b) - 2)])):
        for i in range(len(words) - len(want) + 1):
            if all(test(plain(words[i + k]["t"]), w) for k, w in enumerate(want)):
                return words[i]["a"]
    return None
