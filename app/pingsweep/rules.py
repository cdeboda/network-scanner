"""Guess what a device is from what the scan learned about it."""
import re

FIELDS = ("vendor", "hostname", "title", "server", "realm", "cert", "banner", "maker", "model", "netbios",
          "announced", "services")


def check_rule(rule):
    """Return a cleaned user rule, or raise ValueError."""
    field = rule.get("field") or "any"
    if field != "any" and field not in FIELDS:
        raise ValueError("Unknown rule field: %s" % field)
    text = str(rule.get("contains") or "").strip()
    kind = str(rule.get("type") or "").strip()
    if not text or not kind:
        raise ValueError("Each device rule needs both the text to look for and a device type.")
    return {"field": field, "contains": text[:100], "type": kind[:100]}


def _rule(key, kind, why, test):
    return {"id": key, "type": kind, "why": why, "test": test}


# Clues that are only used when no rule recognized a name.
FALLBACK = (
    _rule("answers-pjlink", "Projector or display", "Answers PJLink", lambda h, p: h.get("pjlink")),
    _rule("printer-port", "Printer", "Printer port open", lambda h, p: p & {9100, 515}),
    _rule("video-port", "Camera or video device", "Video streaming port open", lambda h, p: 554 in p),
    _rule("windows-services", "Windows PC or file server", "Windows services answered",
          lambda h, p: p & {3389, 445} or h.get("netbios")),
    _rule("randomized-mac", "Phone, laptop or tablet (randomized MAC)", "Randomized MAC",
          lambda h, p: str(h.get("vendor", "")).startswith("Private or randomized")),
    _rule("web-port", "Device with a web page", "Web port open", lambda h, p: p & {80, 443, 8080, 8443}),
    _rule("command-line-port", "Device with a command line", "SSH or Telnet port open", lambda h, p: p & {22, 23}),
)


class Classifier:
    def __init__(self, builtin):
        self.builtin = builtin["rules"]
        self.rules = [(re.compile(r["match"], re.I), r["type"], r["id"], r.get("fields"))
                      for r in builtin["rules"]]
        self.brands = [(re.compile(b["match"], re.I), b["name"]) for b in builtin["brands"]]

    def device_type(self, host, user_rules=(), names={}):
        """Return (type, why). names holds the user's own type names for built-in rules, by rule id."""
        for rule in user_rules:
            fields = FIELDS if rule["field"] == "any" else (rule["field"],)
            if any(rule["contains"].lower() in str(host.get(f) or "").lower() for f in fields):
                return rule["type"], "Your device rule"
        if host.get("typeOverride"):
            return host["typeOverride"], "Your manufacturer correction"
        for pattern, kind, key, fields in self.rules:
            for field in fields or FIELDS:
                if pattern.search(str(host.get(field) or "")):
                    return names.get(key) or kind, "Matched the %s" % LABELS[field]
        for rule in FALLBACK:
            if rule["test"](host, set(host.get("ports") or ())):
                return names.get(rule["id"]) or rule["type"], rule["why"]
        return "Unknown", ""

    def listing(self):
        """The built-in rules in the order they are checked, for showing to the user."""
        rows = [{"id": r["id"], "type": r["type"], "words": r["words"],
                 "where": "Anything" if not r.get("fields") else ", ".join(LABELS[f] for f in r["fields"])}
                for r in self.builtin]
        return rows + [{"id": r["id"], "type": r["type"], "words": [r["why"]], "where": "Only when nothing above matches"}
                       for r in FALLBACK]

    def brand(self, *texts):
        """Return a known AV brand named in the text, or ''."""
        joined = " ".join(str(t or "") for t in texts)
        for pattern, name in self.brands:
            if pattern.search(joined):
                return name
        return ""


LABELS = {"vendor": "MAC manufacturer", "hostname": "hostname", "title": "web page title",
          "server": "web server name", "realm": "web login name", "cert": "HTTPS certificate",
          "banner": "service greeting", "maker": "maker the device reports",
          "model": "reported model", "netbios": "Windows name",
          "announced": "name the device announces", "services": "services the device announces"}


def model_from(host):
    """Pick a model name when the device states one plainly."""
    if host.get("pjModel") or host.get("upnpModel"):
        return host.get("pjModel") or host["upnpModel"]
    found = re.search(r"Extron Electronics,\s*([^,]{2,60}),", host.get("banner") or "", re.I)
    return found.group(1).strip() if found else ""
