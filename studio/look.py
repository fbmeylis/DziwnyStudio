"""Contact sheets: lets Claude see which stock clips exist before choosing them for a script.
A line with #numbers shows exactly those clips, with a frame around the part that ends up in the video."""
import io
import re
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageDraw, ImageFont
import config
import footage
from config import Problem
from net import call

W, H, COLS, EACH = 256, 150, 6, 18
SHAPE = 1080 / 1230     # width to height of the picture in the video


def thumb(v):
    sizes = v.get("videos") or {}
    url = next((sizes[k]["thumbnail"] for k in ("tiny", "small", "medium") if (sizes.get(k) or {}).get("thumbnail")), "")
    try:
        img = Image.open(io.BytesIO(call("Pixabay", "GET", url, headers=footage.AGENT, timeout=30, tries=2).content))
        img = img.convert("RGB")
    except (Problem, OSError, ValueError):
        img = Image.new("RGB", (W, H), (60, 60, 60))
    img.thumbnail((W - 6, H - 6))
    return img


def exact(q, key):
    """The clips with these numbers, in this order, and where their subject is."""
    out = []
    for n, at in re.findall(r"#(\d+)(?:@(\d+))?", q)[:30]:
        out += [(v, min(100, int(at or 50)) / 100) for v in footage.search("", key, n)]
    return out


def framed(img, focus):
    w = min(img.width, round(img.height * SHAPE))
    x = round(max(0, min(img.width - w, img.width * focus - w / 2)))
    ImageDraw.Draw(img).rectangle((x, 0, x + w - 1, img.height - 1), outline=(255, 217, 46), width=2)
    return img


def sheet(queries, out):
    key = config.need("pixabay_key", "Pixabay")
    font, rows = ImageFont.truetype(str(config.FONT), 15), []
    with ThreadPoolExecutor(8) as pool:
        for q in queries:
            if "#" in q:
                hits = exact(q, key)
                rows.append((q, [(v, framed(t, at)) for (v, at), t in zip(hits, pool.map(lambda h: thumb(h[0]), hits))]))
                continue
            must = [w.lower() for w in re.findall(r"\+(\w+)", q)]
            hits = [v for v in footage.search(" ".join(q.replace("+", " ").split()), key)
                    if all(m in (v.get("tags") or "").lower() for m in must)][:EACH]
            rows.append((q, list(zip(hits, pool.map(thumb, hits)))))
    img = Image.new("RGB", (COLS * W, sum(26 + (H + 20) * -(-len(c) // COLS) for _, c in rows) + 4), (20, 20, 20))
    d, y = ImageDraw.Draw(img), 0
    for q, cells in rows:
        d.text((6, y + 4), "%s   (%d)" % (q[:150], len(cells)), font=font, fill=(255, 217, 46))
        y += 26
        for i, (v, t) in enumerate(cells):
            x, top = (i % COLS) * W, y + (i // COLS) * (H + 20)
            img.paste(t, (x + (W - t.width) // 2, top + (H - t.height) // 2))
            d.text((x + 6, top + H), "#%s  %ss%s" % (v["id"], v.get("duration"), "  TALL" if footage.tall(v) else ""),
                   font=font, fill="white")
        y += (H + 20) * -(-len(cells) // COLS)
    img.save(out, quality=82)
