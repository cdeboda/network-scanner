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


class Classifier:
    def __init__(self, builtin):
        self.rules = [(re.compile(r["match"], re.I), r["type"], r.get("brand", ""), r.get("fields"))
                      for r in builtin["rules"]]
        self.brands = [(re.compile(b["match"], re.I), b["name"]) for b in builtin["brands"]]

    def device_type(self, host, user_rules=()):
        """Return (type, why)."""
        for rule in user_rules:
            fields = FIELDS if rule["field"] == "any" else (rule["field"],)
            if any(rule["contains"].lower() in str(host.get(f) or "").lower() for f in fields):
                return rule["type"], "Your device rule"
        if host.get("typeOverride"):
            return host["typeOverride"], "Your manufacturer correction"
        for pattern, kind, _brand, fields in self.rules:
            for field in fields or FIELDS:
                if pattern.search(str(host.get(field) or "")):
                    return kind, "Matched the %s" % LABELS[field]
        ports = set(host.get("ports") or ())
        if host.get("pjlink"):
            return "Projector or display", "Answers PJLink"
        if 9100 in ports or 515 in ports:
            return "Printer", "Printer port open"
        if 554 in ports:
            return "Camera or video device", "Video streaming port open"
        if 3389 in ports or 445 in ports or host.get("netbios"):
            return "Windows PC or file server", "Windows services answered"
        if str(host.get("vendor", "")).startswith("Private or randomized"):
            return "Phone, laptop or tablet (randomized MAC)", "Randomized MAC"
        if ports & {80, 443, 8080, 8443}:
            return "Device with a web page", "Web port open"
        if ports & {22, 23}:
            return "Device with a command line", "SSH or Telnet port open"
        return "Unknown", ""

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
