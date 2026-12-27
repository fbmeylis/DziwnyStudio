"""Checks the scripts that Claude writes in the chat and drops into the Scripts folder.

A script is a JSON file:
  for          the id of a video that waits for a script, or left out for a new one
  title, title_en, title_tr, description, hashtags [..]   for YouTube, category (one of CATEGORIES), hook
  instagram, tiktok   {text, en, tr, hashtags [..]}   their own text, at most 5 hashtags each
  source       what it is based on, source_url an address to credit in the description
  pitch_en, pitch_tr   for an idea: what is so interesting about it, in English and Turkish
  scenes       [{text, en, tr, search, search_backup, own, show}]   own = a file name in My clips, or ""
  facts        [{claim, claim_tr, where, sure}]

`show` is a list of things on screen. Each one starts at the word in `at` (or with the scene) and stays until the scene
ends (or `for` seconds):
  title   lines [..]            big headline; a line between *stars* is black on yellow
  quiz    question, options [2-4], answer (0 = first), think (seconds)   the answer lights up in the next scene
  ask     text, choices [..]    a comment bubble that types itself, with up to three answers to pick
  follow                        the subscribe button gets tapped (says "follow" on Instagram and TikTok)
  emoji   emoji, place, count   a sticker; places: left right top center low lowleft lowright
  big     text or lines, place  one strong number or word
  stamp   text, color           a rubber stamp, red or green
  fact    text                  a small tag in the corner
  zoom, shake, grey, freeze, heart    movement and mood of the clip itself
quiz, ask and title may carry en and tr, a translation for the person.

Besides a script, a file can also hold:
  ideas        [script, ...]   offered on the first page; the person picks which ones get made
  reply        an answer to the person's comment on the video in "for", or in general
  look         [search, ...]   makes a picture with clips to choose from, next to the file
"""
import cut
import footage
import stage
from config import Problem

CATEGORIES = {"animals": "15", "sport": "17", "people": "22", "education": "27", "science_tech": "28"}
NEEDS = {"title": ["lines"], "quiz": ["question", "options", "answer"], "ask": ["text"], "emoji": ["emoji"], "stamp": ["text"],
         "fact": ["text"], "big": [], "follow": [], "zoom": [], "shake": [], "grey": [], "freeze": [], "heart": []}


def hashtags(items):
    return [t.replace("#", "").replace(" ", "") for t in items if t.strip(" #")][:5]


def shown(items, text, number):
    """Finds mistakes in the on-screen parts now, not in the middle of making the video."""
    words, out = [{"t": w, "a": i} for i, w in enumerate(text.split())], []
    for it in items or []:
        kind = it.get("type")
        if kind not in NEEDS or any(k not in it for k in NEEDS[kind]):
            raise Problem("Scene %d: the on-screen part %s is not complete." % (number, it))
        if it.get("at") and cut.find(words, it["at"]) is None:
            raise Problem("Scene %d: the word \"%s\" is not in the text." % (number, it["at"]))
        if it.get("place", "top") not in stage.PLACES:
            raise Problem("Scene %d: unknown place %s." % (number, it["place"]))
        if kind == "quiz" and not (2 <= len(it["options"]) <= 4 and 0 <= int(it["answer"]) < len(it["options"])):
            raise Problem("Scene %d: a quiz needs 2 to 4 answers, one of them right." % number)
        out.append(dict(it))
    return out


def side(d):
    return {"text": str(d.get("text") or "").strip(), "en": str(d.get("en") or "").strip(), "tr": str(d.get("tr") or "").strip(),
            "hashtags": hashtags(d.get("hashtags") or [])} if d else {}


def tidy(d):
    line = lambda v: " ".join(str(v or "").split())
    scenes = []
    for i, sc in enumerate(d.get("scenes") or [], 1):
        s = {k: line(sc.get(k)) for k in ("text", "en", "tr", "search", "search_backup", "own")}
        if not s["text"]:
            raise Problem("Scene %d has no text." % i)
        if s["own"]:
            footage.own(s["own"])
        elif not s["search"]:
            raise Problem("Scene %d has no clip search." % i)
        s["shots"], s["show"] = [], shown(sc.get("show"), s["text"], i)
        scenes.append(s)
    if scenes and any(it["type"] == "quiz" for it in scenes[-1]["show"]):
        raise Problem("A quiz can't be in the last scene, because its answer lights up in the next one.")
    if not scenes or not line(d.get("title")):
        raise Problem("The script needs a title and scenes.")
    if d.get("category") not in CATEGORIES:
        raise Problem("Unknown category: %s" % d.get("category"))
    facts = [{"claim": line(f["claim"]), "claim_tr": line(f.get("claim_tr")), "where": line(f.get("where")), "sure": bool(f.get("sure"))}
             for f in d.get("facts") or []]
    return {"hook": line(d.get("hook")), "scenes": scenes, "title": line(d["title"])[:100],
            "title_en": line(d.get("title_en")), "title_tr": line(d.get("title_tr")),
            "pitch_en": line(d.get("pitch_en")), "pitch_tr": line(d.get("pitch_tr")), "description": str(d.get("description") or "").strip(),
            "category": CATEGORIES[d["category"]], "hashtags": hashtags(d.get("hashtags") or []), "facts": facts,
            "description_en": str(d.get("description_en") or "").strip(), "description_tr": str(d.get("description_tr") or "").strip(),
            "instagram": side(d.get("instagram")), "tiktok": side(d.get("tiktok")), "source_url": line(d.get("source_url"))}
