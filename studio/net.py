"""One place for web requests, so every failure turns into a plain message."""
import time
import requests
from config import Problem


def call(service, method, url, tries=3, timeout=120, ok=(200, 201, 202), **kw):
    last = None
    for attempt in range(tries):
        try:
            r = requests.request(method, url, timeout=timeout, **kw)
        except requests.RequestException:
            last = "%s could not be reached. Check your internet connection." % service
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code in ok:
            return r
        if r.status_code in (429, 500, 502, 503, 504, 529) and attempt < tries - 1:
            try:
                wait = float(r.headers.get("Retry-After", 3 * (attempt + 1)))
            except ValueError:
                wait = 3 * (attempt + 1)
            if wait <= 30:
                time.sleep(wait)
                continue
        raise Problem(explain(service, r))
    raise Problem(last or "%s did not answer." % service)


def explain(service, r):
    if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in r.text[:300].lower()):
        return "%s refused the key (%s). Check it in Settings. %s" % (service, r.status_code, detail(r))
    if r.status_code == 429:
        return "%s says you have hit its limit for now. Try again later." % service
    return "%s gave an error (%s). %s" % (service, r.status_code, detail(r))


def detail(r):
    try:
        d = r.json()
    except ValueError:
        return ""
    for key in ("error", "detail", "message", "errors"):
        v = d.get(key) if isinstance(d, dict) else None
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict):
            v = v.get("message") or v.get("msg")
        if isinstance(v, str):
            return v[:300]
    return ""
