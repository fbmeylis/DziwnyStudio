#!/usr/bin/env python3
"""Puts ideas into ideas/feed.json, the list that the studio on the Mac and on the phone reads.

  python3 ideas/add.py new.json                     adds {"ideas": [script, ...]} or a single script
  python3 ideas/add.py --change ID new.json ["answer to the comment"]   replaces one idea and raises its rev
  python3 ideas/add.py --list                       shows what is in the list

Every script is checked the same way as in the app (see studio/script.py). Needs: pip install pillow requests flask imageio-ffmpeg"""
import json, os, pathlib, re, sys, tempfile, unicodedata
HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("STUDIO_ROOT", tempfile.mkdtemp())
sys.path.insert(0, str(HERE.parent / "studio"))
import script

FEED = HERE / "feed.json"
EMOJI = json.loads((HERE.parent / "studio/assets/emoji.json").read_text("utf-8"))


def check(s):
    script.tidy(s)
    assert len(s["title"]) <= 65, "The title is too long: " + s["title"]
    for sc in s["scenes"]:
        for x in sc.get("show") or []:
            assert x["type"] != "emoji" or x["emoji"].replace("\ufe0f", "") in EMOJI, "Unknown sticker: %s" % x["emoji"]
    for side in ("instagram", "tiktok"):
        assert len((s.get(side) or {}).get("hashtags") or []) <= 5, "At most 5 hashtags for " + side
    return {k: v for k, v in s.items() if k != "for"}


def name(s, taken):
    plain = unicodedata.normalize("NFKD", s.get("title_en") or s["title"]).encode("ascii", "ignore").decode().lower()
    base = "-".join(w for w in re.findall(r"[a-z0-9]+", plain) if w not in ("the", "a", "an", "is", "are", "its", "s", "t"))[:32].strip("-")
    key, n = base, 2
    while key in taken:
        key, n = "%s-%d" % (base, n), n + 1
    return key


def main(args):
    feed = json.loads(FEED.read_text("utf-8")) if FEED.exists() else {"ideas": []}
    ideas = feed["ideas"]
    if args[0] == "--list":
        return [print(i["id"], "rev", i["rev"], "|", i["title_en"]) for i in ideas]
    if args[0] == "--change":
        old = next(i for i in ideas if i["id"] == args[1])
        new = check(json.loads(pathlib.Path(args[2]).read_text("utf-8")))
        new.update(id=old["id"], rev=old["rev"] + 1)
        if len(args) > 3:
            new["reply"] = args[3]
        ideas[ideas.index(old)] = new
        print("changed", old["id"], "rev", new["rev"])
    else:
        raw = json.loads(pathlib.Path(args[0]).read_text("utf-8"))
        for s in raw.get("ideas") or [raw]:
            assert s["title"] not in {i["title"] for i in ideas}, "Already in the list: " + s["title"]
            new = dict(id=name(s, {i["id"] for i in ideas}), rev=1, **check(s))
            ideas.append(new)
            print("added", new["id"])
    FEED.write_text('{"ideas": [\n' + ",\n".join(json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in ideas) + "\n]}\n", "utf-8")


main(sys.argv[1:])
