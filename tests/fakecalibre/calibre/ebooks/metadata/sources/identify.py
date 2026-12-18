"""identify() for a few known ASINs, the way Calibre's Amazon.com source answers."""
KNOWN = {"B00LOOK001": ("The Looked-Up Book", ["Ada Lookup", "Bo Second"]),
         "B00MOBY001": ("Moby-Dick; or, The Whale", ["Herman Melville"]),
         "B00UNKN001": ("Unknown", [])}


class Metadata:
    def __init__(self, title, authors):
        self.title, self.authors = title, authors

    def is_null(self, field):
        return getattr(self, field) in (None, "", "Unknown")


def identify(log, abort, title=None, authors=None, identifiers=None, timeout=30, allowed_plugins=None):
    asin = (identifiers or {}).get("amazon")
    log("Server: auto")
    if allowed_plugins != frozenset(["Amazon.com"]):
        return []
    if asin == "B00BLOCK01":
        log("Amazon is asking for a sign in, probably because too many books were downloaded.")
        return []
    if asin == "B00CRASH01":
        raise RuntimeError("the browser went away")
    if asin in KNOWN:
        return [Metadata(*KNOWN[asin])]
    return []
