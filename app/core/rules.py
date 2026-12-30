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


# Deco and Archer routers, access points and switches answer the same question, so they are left out.
TPLINK_NETWORK = re.compile(r"^(?:TP-?Link[ _-]*)?(?:Deco|Archer|Omada|TL-|AXE?\d|BE\d|XE?\d|[MR]\d|RE\d|EAP\d|ER\d|SG\d|GXE?\d|GE\d)", re.I)
SMART_HOME = _rule("tplink-smart-home", "Kasa or Tapo smart home device", "Answers as a Kasa or Tapo device",
                   lambda h, p: (h.get("smartHome") or str(h.get("vendor") or "").upper().startswith("TP-LINK")
                                 and str(h.get("server") or "").startswith("SHIP"))
                   and not TPLINK_NETWORK.search(str(h.get("model") or ""))
                   and "tplinkdeco" not in str(h.get("cert") or "").lower())


def _made_by(pattern):
    made = re.compile(pattern, re.I)
    return lambda h: any(made.search(str(h.get(f) or "")) for f in ("vendor", "maker"))


_epson, _hp = _made_by(r"\bEpson\b"), _made_by(r"\bHewlett[ -]Packard\b(?! Enterprise)|^HP\b")
_projects = _made_by(r"\bPanasonic\b|\bSharp\b|^NEC\b|^Sony\b")


def _prints(h, p):
    """Offers printing itself. A computer can announce a printer it shares, so those need more than that."""
    return 9100 in p or re.search(r"_ipp|_printer|_pdl-datastream", str(h.get("services") or "")) and not p & {22, 445, 3389}


ROKU_TV = re.compile(r"Roku[ _-]?TV\b", re.I)
# How a device answers, for makers whose name alone says little. Each is checked just before the rule named here.
ANSWERS = (
    ("epson-projector-or-printer", _rule("epson-pjlink", "Epson projector", "Epson that answers PJLink", lambda h, p: h.get("pjlink") and _epson(h))),
    ("epson-projector-or-printer", _rule("maker-prints", "Printer", "Epson or HP that offers printing", lambda h, p: (_epson(h) or _hp(h)) and _prints(h, p))),
    ("display-or-consumer-device", _rule("maker-pjlink", "Projector or display", "Panasonic, Sharp, NEC or Sony that answers PJLink", lambda h, p: h.get("pjlink") and _projects(h))),
    # Before the maker of the TV, such as TCL or Hisense.
    ("display-or-consumer-device", _rule("roku-tv", "Roku TV", "Roku that says it is a TV",
                                         lambda h, p: h.get("rokuTv") or any(ROKU_TV.search(str(h.get(f) or "")) for f in ("announced", "hostname", "model")))),
    # Every TP-Link device would match "Network equipment".
    ("network-equipment", SMART_HOME),
)
# Clues that are only used when no rule recognized a name. VAGUE ones come after the
# rules marked "last", which know no more than who made a part inside the device.
FALLBACK = (
    _rule("answers-pjlink", "Projector or display", "Answers PJLink", lambda h, p: h.get("pjlink")),
    _rule("printer-port", "Printer", "Printer port open", lambda h, p: p & {9100, 515}),
    _rule("video-port", "Camera or video device", "Video streaming port open", lambda h, p: 554 in p),
    _rule("windows-services", "Windows PC or file server", "Windows services answered",
          lambda h, p: p & {3389, 445} or h.get("netbios")),
    _rule("randomized-mac", "Phone, laptop or tablet (randomized MAC)", "Randomized MAC",
          lambda h, p: str(h.get("vendor", "")).startswith("Private or randomized")),
)
VAGUE = (
    _rule("web-port", "Device with a web page", "Web port open", lambda h, p: p & {80, 443, 8080, 8443}),
    _rule("command-line-port", "Device with a command line", "SSH or Telnet port open", lambda h, p: p & {22, 23}),
)


class Classifier:
    def __init__(self, builtin):
        self.builtin = builtin["rules"]
        self.matches = {r["id"]: (re.compile(r["match"], re.I), re.compile(r.get("vendor", ""), re.I))
                        for r in self.builtin}
        self.order = [r for r in self.builtin if not r.get("last")] + list(FALLBACK) \
            + [r for r in self.builtin if r.get("last")] + list(VAGUE)
        for before, rule in ANSWERS:
            self.order.insert(next(i for i, r in enumerate(self.order) if r["id"] == before), rule)
        self.brands = [(re.compile(b["match"], re.I), b["name"]) for b in builtin["brands"]]

    def device_type(self, host, user_rules=(), names={}, profile=""):
        """Return (type, why). names holds the user's own type names for built-in rules, by rule id."""
        for rule in user_rules:
            fields = FIELDS if rule["field"] == "any" else (rule["field"],)
            if any(rule["contains"].lower() in str(host.get(f) or "").lower() for f in fields):
                return rule["type"], rule.get("why", "Your device rule")
        if host.get("typeOverride"):
            return host["typeOverride"], "Your manufacturer correction"
        ports = set(host.get("ports") or ())
        for rule in self.order:
            why = self._why(rule, host, ports, profile)
            if why:
                return names.get(rule["id"]) or rule["type"], why
        return "Unknown", ""

    def _why(self, rule, host, ports, profile):
        """What made a built-in rule match, or ''."""
        if "test" in rule:
            return rule["why"] if rule["test"](host, ports) else ""
        if profile not in rule.get("profiles", (profile,)):
            return ""
        pattern, vendor = self.matches[rule["id"]]
        if vendor.pattern and not any(vendor.search(str(host.get(f) or "")) for f in ("vendor", "maker")):
            return ""
        for field in rule.get("fields") or FIELDS:
            if pattern.search(str(host.get(field) or "")):
                return "Matched the %s" % LABELS[field]
        return ""

    def shared_names(self, names):
        """The user's type names, by rule id, with each one given to every rule that has the same type."""
        types = {r["id"]: r["type"] for r in self.order}
        by_type = {types[key]: name for key, name in names.items() if key in types}
        return {key: names.get(key) or by_type[kind] for key, kind in types.items() if kind in by_type}

    def listing(self):
        """The built-in rules in the order they are checked, for showing to the user."""
        rows = []
        for rule in self.order:
            where = ", ".join(LABELS[f] for f in rule.get("fields", ())) or "Anything"
            if rule.get("vendor"):
                where += ", when the maker is " + rule["vendor"]
            if "test" in rule:
                where = "How the device answers" if any(rule is r for _, r in ANSWERS) else "Only when nothing above matches"
            rows.append({"id": rule["id"], "type": rule["type"], "words": rule.get("words") or [rule["why"]],
                         "where": where, "profiles": rule.get("profiles", [])})
        return rows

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


# Programs that answer for the computer they run on, such as "Spotify Desktop Launcher".
PROGRAMS = re.compile(r"\bSpotify\b", re.I)


def drop_program_names(host):
    """Forget what a program said about itself, so the computer's own name is shown."""
    if PROGRAMS.search(host.get("announced") or ""):
        host["announced"] = ""
    for field in ("maker", "model", "upnpModel"):
        if PROGRAMS.search(host.get(field) or ""):
            host[field] = ""


def nest_serial(host):
    """The serial number of a Nest thermostat or smoke alarm, which uses it as its name on the network."""
    name = (host.get("hostname") or "").split(".")[0].upper()
    return name if re.search(r"\b(Google|Nest Labs)\b", host.get("vendor") or "", re.I) and re.fullmatch(r"\d\dAA\d\d[0-9A-Z]{10}", name) else ""


def model_from(host):
    """Pick a model name when the device states one plainly."""
    if host.get("pjModel") or host.get("upnpModel"):
        return host.get("pjModel") or host["upnpModel"]
    # Printers announce their model, often with the end of the MAC address: "HP LaserJet M404 [A1B2C3]".
    if re.search(r"_ipp\b|_printer\b|_pdl", host.get("services") or "") or {9100, 515} & set(host.get("ports") or ()):
        found = re.match(r"((?:HP|Brother|Canon|EPSON|Lexmark|Xerox|RICOH|KONICA|Kyocera|Samsung)\b.*?\d.*?)\s*(?:[\[(][0-9A-F]{6}[\])])?$", host.get("announced") or "", re.I)
        if found:
            return found.group(1)
    # Business network equipment of TP-Link uses its model as its name, often with the MAC address: "EAP670-0A-14-22-0A-0A-01".
    if re.search(r"\bTP-?Link\b", host.get("vendor") or "", re.I):
        name = re.sub(r"[-_]([0-9A-F]{2}[-_]?){5}[0-9A-F]{2}$", "", (host.get("hostname") or "").split(".")[0], flags=re.I).upper()
        if re.fullmatch(r"TL-[A-Z]{1,3}\d{2,5}[A-Z]{0,4}|(EAP|ER|OC)\d{3,4}[A-Z]{0,2}([-_](HD|OUTDOOR|WALL|EXTENDER))?", name):
            return name if name.startswith("TL-") else re.sub("[-_]", " ", name)
    found = re.search(r"Extron Electronics,\s*([^,]{2,60}),", host.get("banner") or "", re.I)
    return found.group(1).strip() if found else ""
