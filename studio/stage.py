"""Everything that moves on top of the clips: headline, stickers, quiz, comment bubble, subscribe button, captions."""
import json
import math
import random
import re
import subprocess
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
import config
import cut
import media
from config import Problem
from net import call

W, H, FPS = 1080, 1920, 30
BOX_TOP, BOX_H = 120, 1230                  # where a wide clip sits, with its blurred copy above and below
CAP_Y, CAP_SIZE = 1455, 104
YELLOW, BLACK, WHITE = (255, 226, 0, 255), (12, 12, 14, 255), (255, 255, 255, 255)
GREEN, RED, GREY = (33, 178, 84, 255), (232, 32, 40, 255), (226, 228, 232, 255)
FONTS = {"slant": "Poppins-BoldItalic.ttf", "up": "Poppins-ExtraBold.ttf"}
PLACES = {"left": (235, 470), "right": (845, 470), "top": (540, 330), "center": (540, 700), "low": (540, 1120),
          "lowleft": (235, 1120), "lowright": (820, 1120)}
FOLLOW = {"youtube": ("SUBSKRYBUJ", "SUBSKRYBUJESZ"), "social": ("OBSERWUJ", "OBSERWUJESZ")}


# ---------- drawing ----------
def font(kind, size):
    return ImageFont.truetype(str(config.APP / "assets" / FONTS[kind]), size)


def text(words, size, fill, kind="slant", stroke=0, room=960):
    """One line of text as a picture, made smaller when it would not fit."""
    f = font(kind, size)
    while f.getlength(words) + 2 * stroke > room and size > 26:
        size -= 2
        f = font(kind, size)
    l, t, r, b = f.getbbox("ĄŻgj" + words, stroke_width=stroke)
    img = Image.new("RGBA", (int(f.getlength(words)) + 2 * stroke + 24, b - t + 14), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((12 + stroke, 7 - t), words, font=f, fill=fill, stroke_width=stroke, stroke_fill=BLACK)
    return img


def slab(w, h, r, fill, edge=None, line=0):
    big = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle((1, 1, w * 2 - 2, h * 2 - 2), r * 2, fill=fill, outline=edge, width=line * 2)
    return big.resize((w, h), Image.LANCZOS)


def over(base, top, x, y):
    base.alpha_composite(top, (int(x - top.width / 2), int(y - top.height / 2)))
    return base


def shade(img, drop=10, soft=14, strength=130):
    """A soft shadow, so everything stays readable on bright clips."""
    pad = soft * 2 + drop
    out = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    a = Image.new("L", out.size, 0)
    a.paste(img.getchannel("A").point(lambda v: v * strength // 255), (pad, pad + drop))
    out.putalpha(a.filter(ImageFilter.GaussianBlur(soft)))
    out.alpha_composite(img, (pad, pad))
    return out


def poster(lines, size, room=960):
    """Big headline. A line between stars gets black letters on a yellow plate."""
    rows = []
    for line in lines:
        if line.startswith("*") and line.endswith("*"):
            t = text(line.strip("*"), size, BLACK, room=room - 60)
            plate = Image.new("RGBA", (t.width + 44, int(t.height * .98)), (0, 0, 0, 0))
            d, k = ImageDraw.Draw(plate), 14
            d.polygon([(k, 0), (plate.width, 0), (plate.width - k, plate.height), (0, plate.height)], fill=YELLOW)
            rows.append(over(plate, t, plate.width / 2, plate.height / 2 - 2))
        else:
            rows.append(text(line, size, WHITE, stroke=max(8, size // 9), room=room))
    out = Image.new("RGBA", (max(r.width for r in rows), sum(r.height for r in rows) + 6 * len(rows)), (0, 0, 0, 0))
    y = 0
    for r in rows:
        out.alpha_composite(r, ((out.width - r.width) // 2, y))
        y += r.height + 6
    return out


def emoji(char, size):
    """A glossy sticker from Microsoft's open Fluent set, fetched once and kept. None if it can't be had."""
    char = char.replace("\ufe0f", "")
    path = json.loads((config.APP / "assets" / "emoji.json").read_text("utf-8")).get(char)
    if not path:
        return None
    folder = config.CACHE / "stickers"
    folder.mkdir(exist_ok=True)
    kept = folder / path.rsplit("/", 1)[1]
    if not kept.exists():
        try:
            kept.write_bytes(call("Stickers", "GET", config.STICKER_URL + path.replace(" ", "%20"), timeout=30, tries=2).content)
        except Problem:
            return None
    return Image.open(kept).convert("RGBA").resize((size, size), Image.LANCZOS)


def sticker(char, size=290):
    img = emoji(char, size)
    if img is None:
        return None
    pad = 16
    big = Image.new("RGBA", (size + 2 * pad, size + 2 * pad), (0, 0, 0, 0))
    big.alpha_composite(img, (pad, pad))
    rim = big.getchannel("A").filter(ImageFilter.MaxFilter(17)).filter(ImageFilter.GaussianBlur(1.5))
    out = Image.new("RGBA", big.size, WHITE)
    out.putalpha(rim)
    out.alpha_composite(big)
    return shade(out)


def tick_mark(size, fill):
    big = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    s = size * 2
    ImageDraw.Draw(big).line([(s * .18, s * .54), (s * .42, s * .76), (s * .84, s * .26)], fill=fill, width=int(s * .16), joint="curve")
    return big.resize((size, size), Image.LANCZOS)


# ---------- movement ----------
def back(p):
    p = min(1.0, max(0.0, p)) - 1
    return 1 + 2.7 * p ** 3 + 1.7 * p ** 2


def out(p):
    return 1 - (1 - min(1.0, max(0.0, p))) ** 3


class Sprite:
    def __init__(self, img, x, y):
        self.img, self.x, self.y, self.kept = img, x, y, {}

    def draw(self, frame, scale=1.0, angle=0.0, alpha=1.0, dx=0.0, dy=0.0):
        if alpha <= 0.03 or scale <= 0.04:
            return
        key = (round(scale * 60), round(angle * 2), round(alpha * 16))
        img = self.kept.get(key)
        if img is None:
            img, s = self.img, key[0] / 60
            if key[0] != 60:
                img = img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.BILINEAR)
            if key[1]:
                img = img.rotate(key[1] / 2, Image.BICUBIC, expand=True)
            if key[2] < 16:
                img = img.copy()
                img.putalpha(img.getchannel("A").point(lambda v: v * key[2] // 16))
            self.kept[key] = img
        frame.paste(img, (round(self.x + dx - img.width / 2), round(self.y + dy - img.height / 2)), img)


class Thing:
    """Shown from second a to second b. `draw` gets the time since a and the time left."""
    def __init__(self, a, b, draw):
        self.a, self.b, self.draw = a, b, draw


def entry(t, left, fast=0.22):
    """Springs in, shrinks away."""
    return back(t / fast) if t < fast else out(left / 0.12) if left < 0.12 else 1.0


# ---------- the parts a script can ask for ----------
class Show:
    def __init__(self, d, kind):
        self.d, self.kind, self.things, self.sounds, self.dims, self.fx, self.hot = d, kind, [], [], [], [], set()
        self.split = None                   # from here on the YouTube and Instagram/TikTok versions differ
        n, scenes = 0, d["scenes"]
        for i, sc in enumerate(scenes):
            k = len(sc["text"].split())
            self.scene(i, sc, d["said"][n:n + k])
            n += k
        self.captions(d["said"], d["seconds"])
        self.things.sort(key=lambda t: t.a)

    def add(self, a, b, draw):
        self.things.append(Thing(a, b, draw))

    def noise(self, at, name, vol=0.5):
        self.sounds.append((max(0.0, at), name, vol))

    def scene(self, i, sc, words):
        start, end = sc["start"], sc["start"] + sc["length"]
        if i:
            self.noise(start - 0.12, "whoosh" if i % 2 else "whoosh2", 0.30)
        for it in sc.get("show") or []:
            a = cut.find(words, it.get("at"))
            for w in words:
                if a is not None and w["a"] == a:
                    self.hot.add(a)
            a = max(start, a - 0.04) if a is not None else start
            b = min(end, a + float(it["for"])) if it.get("for") else end - 0.05
            if b - a > 0.25:
                getattr(self, "do_" + it["type"])(it, a, b, i, sc, words)

    def do_title(self, it, a, b, i, sc, words):
        s = Sprite(shade(poster(it["lines"], 132)), 540, 1130 if it.get("place") == "low" else 400)
        away = 900 if it.get("place") == "low" else -900
        a = 0.0 if i == 0 else a

        def draw(f, t, left):
            grow = 1 + 0.05 * math.exp(-t * 9) * math.cos(t * 26) if a == 0 else entry(t, 9)
            s.draw(f, grow, 2.5 + 0.8 * math.sin(t * 2.2), 1, 0, 0 if left > 0.18 else away * (1 - left / 0.18) ** 2)
        self.add(a, b, draw)
        if a:
            self.noise(a, "thud", 0.4)

    def do_fact(self, it, a, b, i, sc, words):
        t = text(it["text"], 50, YELLOW, "up")
        s = Sprite(shade(over(slab(t.width + 40, 84, 42, BLACK), t, t.width / 2 + 20, 42)), 0, 200)
        s.x = 40 + t.width / 2 + 20
        self.add(a, b, lambda f, t, left: s.draw(f, 1, 0, 1, -420 * (1 - out(t / 0.25)) - 420 * (1 - out(left / 0.15))))

    def do_emoji(self, it, a, b, i, sc, words):
        img = sticker(it["emoji"], int(it.get("size", 290)))
        if img is None:
            return
        many = max(1, min(5, int(it.get("count", 1))))
        x, y = PLACES[it.get("place", "right")]
        half = (many - 1) / 2 * img.width * 0.62 + img.width / 2 - 20
        x = min(max(x, half + 10), W - half - 10)
        for k in range(many):
            s, late = Sprite(img, x + (k - (many - 1) / 2) * img.width * 0.62, y), k * float(it.get("gap", 0.16))
            self.add(a + late, b, lambda f, t, left, s=s, k=k: s.draw(f, entry(t, left), 6 * math.sin(t * 5 + k)))
            self.noise(a + late, "pop" if k % 2 == 0 else "pop2", 0.42)

    def do_big(self, it, a, b, i, sc, words):
        s = Sprite(shade(poster(it["lines"] if it.get("lines") else [it["text"]], int(it.get("size", 150)))), *PLACES[it.get("place", "top")])
        turn = random.Random(it.get("text", "") + str(i)).choice((-3, 3))
        self.add(a, b, lambda f, t, left: s.draw(f, entry(t, left) * (1 + 0.02 * t), turn))
        self.noise(a, "thud", 0.45)

    def do_stamp(self, it, a, b, i, sc, words):
        c = GREEN if it.get("color") == "green" else RED
        t = text(it["text"], 170, c, "up", room=800)
        plate = slab(t.width + 90, t.height + 40, 34, (255, 255, 255, 235), c, 14)
        s = Sprite(shade(over(plate, t, plate.width / 2, plate.height / 2)), *PLACES[it.get("place", "center")])
        self.add(a, b, lambda f, t, left: s.draw(f, 1 + 1.5 * (1 - out(t / 0.14)) if left > 0.1 else left / 0.1, 11, min(1, t / 0.06 + .2)))
        self.noise(a + 0.07, "thud", 0.7)
        self.fx.append(("shake", a + 0.1, a + 0.45))

    def do_zoom(self, it, a, b, i, sc, words):
        self.fx.append(("zoom", a, b))

    def do_shake(self, it, a, b, i, sc, words):
        self.fx.append(("shake", a, min(b, a + 0.5)))
        self.noise(a, "thud", 0.6)

    def do_grey(self, it, a, b, i, sc, words):
        self.fx.append(("grey", a, b))

    def do_freeze(self, it, a, b, i, sc, words):
        self.fx.append(("freeze", a, b))
        self.fx.append(("grey", a, b))
        self.noise(a, "stop", 0.55)

    def do_heart(self, it, a, b, i, sc, words):
        t = a
        while t < b - 0.4:
            self.noise(t, "heart", 0.8)
            self.fx.append(("beat", t, t + 0.3))
            t += 0.62

    def do_quiz(self, it, a, b, i, sc, words):
        """Question, answers one by one, three seconds to think, then the right one lights up in the next scene."""
        hold = self.d["holds"].get(str(i))
        if not hold:
            return
        think, reveal = hold[0], hold[1]
        gone = reveal + 1.25
        self.dims.append((a, gone))
        lines, row = [], ""
        for w in it["question"].split():
            if font("up", 66).getlength(row + " " + w) > 800 and row:
                lines, row = lines + [row], ""
            row = (row + " " + w).strip()
        rows = [text(r, 66, WHITE, "up", room=860) for r in lines + [row]]
        plate = slab(max(r.width for r in rows) + 80, 84 * len(rows) + 52, 36, BLACK, YELLOW, 6)
        for k, r in enumerate(rows):
            over(plate, r, plate.width / 2, 26 + 42 + 84 * k)
        q = Sprite(shade(plate), 540, 330)
        self.add(a, gone, lambda f, t, left: q.draw(f, entry(t, left)))
        self.noise(a, "pop", 0.4)
        top = 330 + plate.height / 2 + 105
        spoken = [cut.find(words, name) for name in it["options"]]
        in_turn = None not in spoken and spoken == sorted(spoken) and spoken[0] > a + 0.2
        for k, name in enumerate(it["options"]):
            right = k == int(it["answer"])
            normal, win = (self.option("ABCD"[k], name, c, right and c == GREEN) for c in (WHITE, GREEN))
            y = top + k * 158
            s, g = Sprite(normal, 540, y), Sprite(win, 540, y)
            when = spoken[k] - 0.05 if in_turn else min(a + 0.5 + 0.28 * k, think - 0.25)

            def draw(f, t, left, s=s, g=g, right=right, when=when, k=k):
                now = when + t
                if now < reveal:
                    s.draw(f, back(t / 0.22), 0, 1)
                elif right:
                    g.draw(f, (1 + 0.12 * math.exp(-(now - reveal) * 5) * math.cos((now - reveal) * 18)) * (1.06 if left > .12 else out(left / .12)), 0)
                else:
                    s.draw(f, 1 - 0.06 * out((now - reveal) / 0.2), 0, 0.42 if left > .12 else .42 * left / .12)
            self.add(when, gone, draw)
            self.noise(when, "pop2" if k % 2 else "pop", 0.35)
        y, size = top + len(it["options"]) * 158 + 30, (reveal - think) / 3
        for k in range(3):
            n = text(str(3 - k), 96, BLACK, "up")
            disc = Sprite(shade(over(slab(150, 150, 75, YELLOW), n, 75, 73)), 540, y)
            self.add(think + k * size, think + (k + 1) * size, lambda f, t, left, s=disc: s.draw(f, back(t / 0.16) * (1 - 0.12 * t / size)))
            self.noise(think + k * size, "tick", 0.55)
            self.noise(think + (k + .5) * size, "tick", 0.3)
        self.noise(reveal, "ding", 0.6)
        r, right_y = random.Random(i), top + int(it["answer"]) * 158
        bits = [(r.uniform(-900, 900), r.uniform(-1300, -300), r.choice((YELLOW, GREEN, RED, WHITE, (64, 156, 255, 255))), r.randint(14, 26)) for _ in range(46)]

        def confetti(f, t, left):
            d = ImageDraw.Draw(f)
            for vx, vy, c, s in bits:
                x, yy, tall = 540 + vx * t, right_y + vy * t + 1500 * t * t, s * abs(math.sin(t * 9 + vx))
                d.rectangle((x, yy, x + s, yy + max(3, tall)), fill=c[:3])
        self.add(reveal, reveal + 1.1, confetti)

    @staticmethod
    def option(letter, name, colour, ticked):
        img = slab(870, 132, 40, colour, None if colour != WHITE else GREY, 4)
        dark = colour == WHITE
        over(img, slab(92, 92, 46, YELLOW if dark else WHITE), 76, 66)
        over(img, text(letter, 58, BLACK, "up"), 76, 65)
        t = text(name, 60, BLACK if dark else WHITE, "up", room=600)
        img.alpha_composite(t, (142, 66 - t.height // 2))
        if ticked:
            over(img, tick_mark(76, WHITE), 806, 66)
        return shade(img)

    def do_ask(self, it, a, b, i, sc, words):
        """A comment that types itself: the question people should answer below the video."""
        f, rows, row = font("up", 58), [], ""
        for w in it["text"].split():
            if f.getlength(row + " " + w) > 660 and row:
                rows, row = rows + [row], ""
            row = (row + " " + w).strip()
        rows.append(row)
        high = 78 * len(rows) + 96
        base = Image.new("RGBA", (930, high + 40), (0, 0, 0, 0))
        base.alpha_composite(slab(930, high, 46, WHITE))
        ImageDraw.Draw(base).polygon([(120, high - 2), (200, high - 2), (110, high + 38)], fill=WHITE)
        over(base, slab(108, 108, 54, YELLOW), 84, 78)
        face = emoji("👽", 84)
        if face:
            over(base, face, 84, 78)
        base.alpha_composite(text(it.get("name", "Komentarz"), 34, (120, 124, 132, 255), "up"), (152, 18))
        whole, steps = " ".join(rows), []
        for n in range(0, len(whole) + 1, 2):
            img, left = base.copy(), n if n + 2 <= len(whole) else len(whole)
            for k, r in enumerate(rows):
                part = r[:max(0, left)]
                if part:
                    img.alpha_composite(text(part, 58, BLACK, "up", room=720), (152, 58 + 78 * k))
                left -= len(r) + 1
            steps.append(Sprite(shade(img), 540, 250 + high / 2))
        speed = min(1.1, (b - a) * 0.5)

        def draw(f, t, left):
            steps[min(len(steps) - 1, int(max(0, t - 0.2) / speed * len(steps)))].draw(f, entry(t, 9))
        self.add(a, b, draw)
        self.noise(a, "pop", 0.45)
        for k in range(int(speed / 0.09)):
            self.noise(a + 0.2 + k * 0.09, "key", 0.22)
        picks, size = (it.get("choices") or [])[:4], 60
        wide = lambda: [text(p, size, BLACK, "up").width + 64 for p in picks]
        while picks and sum(wide()) + 26 * (len(picks) - 1) > 940 and size > 34:
            size -= 2
        x = 540 - (sum(wide()) + 26 * (len(picks) - 1)) / 2
        for k, name in enumerate(picks):
            t = text(name, size, BLACK, "up")
            s = Sprite(shade(over(slab(t.width + 64, 118, 59, YELLOW), t, t.width / 2 + 32, 58)), x + t.width / 2 + 32, 250 + high + 130)
            x += t.width + 64 + 26
            when = min(a + 0.3 + speed + 0.15 * k, b - 0.4)
            self.add(when, b, lambda f, t, left, s=s, k=k: s.draw(f, back(t / 0.22) * (1 + 0.03 * math.sin(t * 7 + k * 2))))
            self.noise(when, "pop2", 0.35)

    def do_follow(self, it, a, b, i, sc, words):
        """The subscribe button gets tapped. Instagram and TikTok get their own word for it."""
        self.split = min(a, self.split or a)
        before, after = FOLLOW[self.kind]
        t1, t2 = text(before, 74, WHITE, "up"), text(after, 62, (90, 94, 102, 255), "up")
        wide = max(t1.width, t2.width + 90) + 110
        off = Sprite(shade(over(slab(wide, 158, 79, RED), t1, wide / 2, 78)), 540, 1150)
        on = over(slab(wide, 158, 79, WHITE), t2, wide / 2 - 40, 78)
        on = Sprite(shade(over(on, tick_mark(58, GREEN), wide - 82, 78)), 540, 1150)
        hand, bell = emoji("👆", 190), emoji("🔔", 170)
        hand, bell = hand and Sprite(shade(hand), 640, 1262), bell and Sprite(shade(bell), 540 + wide / 2 - 30, 1050)
        tap = min(0.75, (b - a) * 0.4)

        def draw(f, t, left):
            press = 1 - 0.1 * math.exp(-((t - tap) / 0.06) ** 2)
            (off if t < tap else on).draw(f, entry(t, 9) * press * (1 + 0.02 * math.sin(t * 8)))
            if bell and t > tap + 0.12:
                bell.draw(f, back((t - tap - 0.12) / 0.2), 16 * math.sin((t - tap) * 22) * math.exp(-(t - tap) * 1.6))
            if hand and t < tap + 0.5:
                come = out(t / tap)
                hand.draw(f, 1 - 0.12 * math.exp(-((t - tap) / 0.07) ** 2), 0, min(1, (tap + 0.5 - t) / 0.2), 0, 330 * (1 - come))
        self.add(a, b, draw)
        self.noise(a, "pop", 0.4)
        self.noise(a + tap, "click", 0.7)
        self.noise(a + tap + 0.14, "bell", 0.35)

    def captions(self, words, total):
        rows = caption_words(words)
        for i, w in enumerate(rows):
            nxt = rows[i + 1]["a"] if i + 1 < len(rows) else total
            end = nxt if nxt - w["b"] < 0.4 else w["b"] + 0.12
            loud = any(abs(h - x) < 0.01 for h in self.hot for x in w["from"])
            size = int(CAP_SIZE * 1.32) if loud else CAP_SIZE
            t = text(w["t"], size, YELLOW, stroke=max(8, size // 9), room=930)
            s, turn = Sprite(shade(t, 6, 6, 200), 540, CAP_Y), (0 if not loud else 2.5 if i % 2 else -2.5)
            self.add(w["a"], end, lambda f, t, left, s=s, turn=turn: s.draw(f, 0.8 + 0.2 * back(t / 0.11), turn))


def caption_words(words):
    """One word at a time. Single letters (w, z, i, o) join the next word, as Polish typesetting asks."""
    rows, carry = [], None
    for w in words:
        t = re.sub(r"^[^\w%]+|[^\w%?!]+$", "", w["t"])
        if not t:
            continue
        a, start = w["a"], [w["a"]]
        if carry:
            t, a, start = carry["t"] + " " + t, carry["a"], carry["from"] + start
            carry = None
        elif len(t) == 1 and t.isalpha():
            carry = {"t": t, "a": a, "from": start}
            continue
        rows.append({"t": t, "a": a, "b": w["b"], "from": start})
    if carry:
        rows.append(dict(carry, b=carry["a"] + 0.3))
    return rows


# ---------- filming ----------
class Writer:
    """Turns finished pictures into one piece of video."""
    def __init__(self, path, log):
        self.path = path
        self.run = subprocess.Popen([
            media.FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", "19",
            "-maxrate", "14M", "-bufsize", "28M", "-profile:v", "high", "-g", "60", "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-video_track_timescale", "15360", str(path)], stdin=subprocess.PIPE, stderr=log)

    def add(self, frame):
        self.run.stdin.write(frame.tobytes())

    def close(self):
        self.run.stdin.close()
        if self.run.wait():
            raise Problem("Making the video failed. Press Rebuild video.")


def film(d, shots, base, work, outs):
    """Plays the clips once and puts the moving parts on top. Up to the subscribe button the video is the same everywhere,
    after it YouTube and the others get their own ending, which is joined on without encoding anything twice."""
    shows = {k: Show(d, k) for k in outs}
    first, total, size = shows["youtube"], round(d["seconds"] * FPS), W * H * 3
    split = total if first.split is None else min(total - 1, max(1, round(first.split * FPS)))
    reader = subprocess.Popen([media.FFMPEG, "-v", "error", "-f", "concat", "-safe", "0", "-i", str(base), "-f", "rawvideo",
                               "-pix_fmt", "rgb24", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=size)
    writers = []
    with open(work / "film.log", "wb") as log:
        def writer(name):
            writers.append(Writer(work / name, log))
            return writers[-1]
        try:
            kept, raw, j, body, tails = None, b"", 0, writer("body.mp4"), {}
            for n in range(total):
                fresh = reader.stdout.read(size)
                raw = fresh if len(fresh) == size else raw
                if not raw:
                    raise Problem("The clips could not be put together. Press Rebuild video.")
                t = n / FPS
                while j + 1 < len(shots) and n >= shots[j + 1]["from"]:
                    j += 1
                fx = {k: (a, b) for k, a, b in first.fx if a <= t < b}
                kept = (kept or raw) if "freeze" in fx else None
                frame = Image.frombuffer("RGB", (W, H), kept or raw, "raw", "RGB", 0, 1).copy()
                move(frame, shots[j], n, t, fx)
                for a, b in first.dims:
                    if a <= t < b:
                        frame = Image.blend(frame, DARK, 0.55 * min(1, (t - a) / 0.2, (b - t) / 0.15))
                if n < split:
                    paint(frame, first, t)
                    body.add(frame)
                    continue
                if not tails:
                    body.close()
                    tails = {k: writer("tail_%s.mp4" % k) for k in outs}
                for k, w in tails.items():
                    copy = frame.copy()
                    paint(copy, shows[k], t)
                    w.add(copy)
            for w in list(tails.values()) or [body]:
                w.close()
        except OSError:
            raise Problem("Making the video stopped unexpectedly. Press Rebuild video.")
        finally:
            reader.kill()
            for w in writers:
                if w.run.poll() is None:
                    w.run.kill()
    if not tails:
        body.path.replace(outs["youtube"])
        return first.sounds, ["youtube"]
    for k, w in tails.items():
        lst = work / "join.txt"
        lst.write_text("ffconcat version 1.0\nfile 'body.mp4'\nduration %.6f\nfile '%s'\n" % (split / FPS, w.path.name), "utf-8")
        media.run(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-video_track_timescale", "15360", outs[k]], "Joining the ending")
        w.path.unlink()
    body.path.unlink()
    return first.sounds, list(outs)


DARK = Image.new("RGB", (W, H), (8, 8, 12))


def paint(frame, show, t):
    for x in show.things:
        if x.a <= t < x.b:
            x.draw(frame, t - x.a, x.b - t)


def move(frame, shot, n, t, fx):
    """Keeps every picture alive: a slow push or slide, and a quick snap when a new one comes."""
    p, since = (n - shot["from"]) / max(1, shot["frames"]), (n - shot["from"]) / FPS
    zoom = 1.0 + 0.07 * (p if shot["way"] in (0, 2) else 1 - p) + (0.16 if shot["opens"] else 0.07) * math.exp(-since * 16)
    dx = dy = 0.0
    if shot["way"] == 2:
        dx = 0.02 * (p - .5)
    elif shot["way"] == 3:
        dx = -0.02 * (p - .5)
    if "zoom" in fx:
        zoom += 0.22 * out((t - fx["zoom"][0]) / 0.18)
    if "beat" in fx:
        zoom += 0.05 * math.exp(-(t - fx["beat"][0]) * 14)
    if "shake" in fx:
        k = 0.022 * math.exp(-(t - fx["shake"][0]) * 7)
        dx, dy = dx + k * math.sin(t * 95), dy + k * math.cos(t * 83)
        zoom += 0.04
    if "freeze" in fx:
        zoom = 1.06 + 0.05 * (t - fx["freeze"][0])
    top, high = (0, H) if shot["tall"] else (BOX_TOP, BOX_H)
    w, h = W / zoom, high / zoom
    x = min(max(0, (W - w) / 2 + dx * W), W - w)
    y = min(max(0, (high - h) / 2 + dy * high), high - h)
    part = frame.resize((W, high), Image.BILINEAR, box=(x, top + y, x + w, top + y + h))
    if "grey" in fx:
        k = min(1.0, (t - fx["grey"][0]) / 0.1)
        part = Image.blend(part, ImageOps.grayscale(part).convert("RGB"), 0.9 * k)
    frame.paste(part, (0, top))
