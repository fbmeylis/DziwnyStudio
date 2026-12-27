"""Starts the studio inside the Android app. Everything else is the same code as on the Mac."""
import os
import threading


def start(root, ffmpeg, secret, tests=""):
    """`tests` is only used by the automatic test, which runs against stand-ins for the real services."""
    os.environ.update(STUDIO_PHONE="1", STUDIO_ROOT=root, STUDIO_FFMPEG=ffmpeg, STUDIO_SECRET=secret)
    os.environ.update(pair.split("=", 1) for pair in tests.split())
    import app
    import pipeline
    pipeline.begin()
    threading.Thread(target=app.serve, daemon=True).start()


def opened():
    import pipeline
    pipeline.opened()


def when_working(bridge):
    """Tells the app when a job begins, so that it asks Android to let it go on in the background."""
    import pipeline
    pipeline.on_work[0] = bridge.begin


def now():
    """What the message in the status bar says, or nothing when all work is done."""
    import pipeline
    for d in reversed(pipeline.everything()):
        if d["status"] in pipeline.BUSY:
            return "%s\n%s" % (d["title"] or "New video", d["step"])
    return ""


def finished(since):
    """What was finished or went wrong after that moment: title and result, one per line."""
    import pipeline
    word = {"ready": "Ready to review", "sent": "Sent to Buffer", "error": "Needs attention"}
    return "\n".join("%s\t%s" % (d["title"], word[d["status"]]) for d in pipeline.everything()
                     if d["status"] in word and d.get("done", 0) > since)
