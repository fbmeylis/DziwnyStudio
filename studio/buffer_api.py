"""Sends a finished Short to Buffer, which publishes it on YouTube, Instagram and TikTok."""
import base64
import time
import config
from config import Problem
from net import call

SITES = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok"}
CREATE = """mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def ask(query, variables=None, tries=3):
    key = config.need("buffer_key", "Buffer")
    data = call("Buffer", "POST", config.BUFFER_URL, tries=tries, timeout=60,
                headers={"Authorization": "Bearer " + key}, json={"query": query, "variables": variables or {}}).json()
    if data.get("errors"):
        raise Problem("Buffer said: " + str(data["errors"][0].get("message", "unknown error"))[:300])
    return data["data"]


def find_channels():
    """Looks up the YouTube, Instagram and TikTok channels connected in Buffer and remembers them."""
    found = []
    for org in ask("query { account { organizations { id } } }")["account"]["organizations"]:
        if not org["id"].isalnum():
            continue
        rows = ask('query { channels(input: { organizationId: "%s" }) { id name displayName service type isDisconnected '
                   'isLocked } }' % org["id"])["channels"]
        found += [{"id": c["id"], "org": org["id"], "service": c["service"], "site": SITES[c["service"]],
                   "name": c.get("displayName") or c["name"], "off": bool(c["isDisconnected"] or c["isLocked"]),
                   # Buffer can only send a phone reminder for personal Instagram profiles
                   "remind": c["service"] == "instagram" and str(c["type"]).lower() == "profile"}
                  for c in rows if c["service"] in SITES]
    found.sort(key=lambda c: list(SITES).index(c["service"]))
    config.save({"buffer_channels": found, "buffer_org": found[0]["org"] if found else "", "buffer_checked": time.time()})
    if not found:
        raise Problem("The key works, but no channel is connected in Buffer yet. "
                      "Connect it at publish.buffer.com/settings/channels, then check again.")
    return found


def names(channels):
    return ", ".join("%s (%s)" % (c["site"], c["name"]) for c in channels)


def upload(path):
    s = config.load()
    size = path.stat().st_size
    if size > 100 * 1024 * 1024:
        raise Problem("The video is over 100 MB, which is too big for Buffer. Make it shorter.")
    b64 = lambda t: base64.b64encode(t.encode()).decode()
    with open(path, "rb") as f:
        asset = call("Buffer", "POST", config.BUFFER_UPLOAD_URL, tries=1, timeout=600, data=f, headers={
            "Authorization": "Bearer " + config.need("buffer_key", "Buffer"),
            "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
            "Upload-Length": str(size),
            "Upload-Metadata": "filename %s,organizationId %s" % (b64(path.name), b64(s["buffer_org"]))}).json()
    if asset.get("status") == "failed":
        raise Problem("Buffer could not read the video. Press Rebuild video and send it again.")
    if asset.get("status") == "processing":
        time.sleep(10)
    return asset["id"]


def publish(asset, channel, d, text, privacy, when, due):
    service, ai = channel["service"], bool(d["ai_label"])
    if service == "youtube":
        extra = {"type": "short", "title": d["title"], "categoryId": d["category"], "privacy": privacy,
                 "isAiGenerated": ai, "madeForKids": False, "notifySubscribers": privacy == "public"}
    elif service == "instagram":
        extra = dict({"type": "reel", "shouldShareToFeed": True}, **({"isAiGenerated": True} if ai else {}))
    else:
        extra = {"isAiGenerated": True} if ai else None
    post = {"channelId": channel["id"], "text": text,
            "schedulingType": "notification" if channel["remind"] else "automatic",
            "mode": {"queue": "addToQueue", "time": "customScheduled", "now": "shareNow"}[when],
            "assets": [{"video": {"id": asset}}]}
    if service != "youtube":                            # the cover: the headline from the first second
        post["assets"][0]["video"]["metadata"] = {"thumbnailOffset": 600}
    if extra:
        post["metadata"] = {service: extra}
    if when == "time":
        post["dueAt"] = due
    # Sent once only: repeating it after a lost answer could publish the video twice.
    try:
        answer = ask(CREATE, {"input": post}, tries=1)["createPost"]
    except Problem as e:
        if "thumbnail" not in str(e).lower():
            raise
        answer = {"message": str(e)}
    if not answer.get("post") and "thumbnail" in str(answer.get("message", "")).lower():
        del post["assets"][0]["video"]["metadata"]      # refused, so nothing was made: once more without the cover
        answer = ask(CREATE, {"input": post}, tries=1)["createPost"]
    if not answer.get("post"):
        raise Problem("Buffer did not accept the video: " + str(answer.get("message", "no reason given")))
    return answer["post"]["id"]
