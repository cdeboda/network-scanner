"""Asks a few devices for their serial number and model and saves what they answered, with private details masked.

It only reads. It contacts only the addresses that are typed in, never signs in, never tries a password,
and sends no command that changes a device. The answers a person sees on screen are not masked; the file is.
"""
import html
import http.client
import json
import os
import re
import socket
import ssl
import sys
import time
from datetime import datetime
from urllib.parse import urljoin, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
APP = HERE if os.path.isdir(os.path.join(HERE, "core")) else os.path.join(HERE, "..", "..", "app")  # packed, or in the repository
sys.path[:0] = [APP, os.path.join(APP, "lib")]
from core import fingerprint as fp  # noqa: E402  (the same questions Network Scanner asks)
from core import netutil, workbook  # noqa: E402

VERSION = "2"
MOST = 64
WAIT = 2.0
PORTS = {22: "SSH", 23: "Telnet", 80: "web", 443: "secure web", 631: "printing", 1515: "Samsung display control",
         3629: "Epson control", 4352: "PJLink", 4998: "Global Cache", 7000: "AirPlay", 8001: "Samsung", 8060: "Roku",
         8080: "web", 8443: "secure web", 9197: "Samsung media", 22022: "Biamp or Extron SSH", 22023: "Extron SSH",
         41794: "Crestron control", 41795: "Crestron console"}


# ---- Masking ----

def shape(text):
    """A serial number as a pattern: 9 for a digit, A for a letter."""
    return re.sub(r"[^\W\d_]", "A", re.sub(r"\d", "9", text))


class Mask:
    def __init__(self, rows=()):
        self.known, self.models, usual = {}, set(), set()
        for row in rows:
            usual |= {row[k].lower() for k in ("maker", "model", "type") if row[k]}
        for row in rows:
            for field, label in (("serial", ""), ("hostname", "[name]"), ("room", "[room]"), ("note", "[note]"), ("ip", "[address]")):
                value = row[field].strip()
                if len(value) >= 3 and value.lower() not in usual:
                    self.known[value.lower()] = label or "<%s>" % shape(value)
            if row["mac"]:
                self.mac(row["mac"])
            self.model(row["model"])
        self._build()

    def mac(self, value):
        digits = netutil.norm_mac(value).lower()
        if digits:
            self.known[digits] = self.known[digits[6:]] = "[MAC]"

    def add(self, value, label):
        if value and len(value) >= 3:
            self.known[value.lower()] = label
            self._build()

    def model(self, text, serials=()):
        """The words of a model may be shown, though some look like a serial number. Long plain numbers may not."""
        private = {part.lower() for serial in serials for part in re.findall(r"[A-Za-z0-9]+", serial)}
        self.models |= {w.lower() for w in re.findall(r"[A-Za-z0-9]+", text) if not re.fullmatch(r"\d{7,}", w)} - private

    def _build(self):
        words = sorted(self.known, key=len, reverse=True)
        self.words = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(map(re.escape, words)), re.I) if words else None

    def __call__(self, text, limit=300):
        text = "".join(c if c.isprintable() else " " for c in str(text or ""))
        text = re.sub(r"(?i)\b[\w.+-]+@[\w-]+\.[\w.-]+", "[mail]", text)
        text = re.sub(r"(?i)(?<![0-9a-f])[0-9a-f]{2}(?:([:-])[0-9a-f]{2})(?:\1[0-9a-f]{2}){4}(?![0-9a-f])", "[MAC]", text)
        text = re.sub(r"(?i)(?<![0-9a-f.])[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}(?![0-9a-f.])", "[MAC]", text)
        if self.words:
            text = self.words.sub(lambda m: self.known[m.group().lower()], text)
        text = re.sub(r"(?i)(?<![0-9a-f:])(?:fe80|fd[0-9a-f]{2}|2[0-9a-f]{3}):[0-9a-f:]{4,}", "[address]", text)
        text = re.sub(r"(?i)\b(?:room|rm|suite|lab|classroom)[\s.#_-]*[a-z]{0,2}\d\w*", "[room]", text)
        # A version such as 1.6.0.12 looks like an address, but addresses here start at 10.
        text = re.sub(r"(?<![\d.])(\d{2,3})(?:\.\d{1,3}){3}(?![\d.])", "[address]", text)

        def token(match):
            word = match.group()
            if match.start() and text[match.start() - 1] == "<" or not re.search(r"\d", word):
                return word
            if re.fullmatch(r"(?i)[0-9a-f]{12}", word):
                return "[MAC]"
            if word.lower() in self.models:
                return word
            digits = sum(c.isdigit() for c in word)
            return "<%s>" % shape(word) if len(word) >= 6 and digits >= 3 else word
        text = re.sub(r"[A-Za-z0-9]+", token, text)
        text = re.sub(r"(<[A9]+>)-(\d{3,})", lambda m: m.group(1) + "-<%s>" % shape(m.group(2)), text)
        return re.sub(r"\s+", " ", text).strip()[:limit]


def compare(found, listed):
    """How a serial number that was found relates to the one in the list."""
    if not listed:
        return "the list has none"
    a, b = (re.sub(r"[^A-Z0-9]", "", s.upper()) for s in (found, listed))
    if a == b:
        return "same as the list"
    if len(a) > 4 and len(b) > 4 and (a in b or b in a):
        return "partly the same as the list (lengths %d and %d)" % (len(a), len(b))
    for one, other in ((a, b), (b, a)):
        if re.fullmatch(r"[0-9A-F]+", one) and other.isdigit() and int(one, 16) == int(other):
            return "same as the list after converting it (hexadecimal and decimal)"
    same = len(os.path.commonprefix([a, b]))
    return "DIFFERENT from the list (pattern there <%s>, first %d characters equal)" % (shape(b), same)


def model_in(what, said):
    """The model in an answer, or ""."""
    said = str(said).strip()
    if what.startswith("Crestron discovery"):
        said = said.partition(" [")[0] if " [" in said else ""
    elif what == "PJLink model":
        said = said.partition("=")[2]
    elif what == "Extron model (1I)":
        said = re.sub(r"^Inf\w*\*", "", said)
    elif what == "UPnP modelNumber":  # often only a version
        said = said if re.search(r"[A-Za-z]", said) and re.search(r"\d", said) else ""
    elif what != "UPnP modelName" and not what.endswith(" model"):
        return ""
    said = said.strip()
    return "" if re.fullmatch(r"(?i)E\d\d|ERR\w|refused|\(no answer\)", said) else said


def models(answers):
    """Every model a device reported, once, with where it came from."""
    found = {}
    for what, said, _ in answers:
        if value := model_in(what, said):
            found.setdefault(value, "Crestron discovery" if what.startswith("Crestron") else what)
    return found


def compare_model(found, row):
    """How a model that was found relates to the one in the list. The maker's name in front doesn't matter."""
    maker = re.sub(r"[^A-Z0-9]", "", row.get("maker", "").upper())
    a, b = (re.sub(r"[^A-Z0-9]", "", s.upper()) for s in (found, row.get("model", "")))
    if not b:
        return "the list has none"
    a, b = (s[len(maker):] if maker and s.startswith(maker) and s != maker else s for s in (a, b))
    if a == b:
        return "same as the list"
    return "similar to the list" if a and (a in b or b in a) else "DIFFERENT from the list"


# ---- Questions. Each returns a list of (what, answer, serial number or "") ----

def talk(sock, seconds, enough=None, quiet=0.6):
    """Read until the device has been quiet for a while. Refuses every Telnet option, as Biamp needs."""
    data, end = b"", time.monotonic() + seconds
    while len(data) < 65536 and (left := end - time.monotonic()) > 0:
        sock.settimeout(min(left, quiet) if data else left)
        try:
            chunk = sock.recv(4096)
        except TimeoutError:
            break
        if not chunk:
            break
        for kind, option in re.findall(rb"\xff([\xfb\xfd])(.)", chunk, re.S):
            sock.sendall(b"\xff" + (b"\xfe" if kind == b"\xfb" else b"\xfc") + option)
        data += re.sub(rb"\xff[\xfb-\xfe].", b"", chunk, flags=re.S)
        if enough and enough in data:
            break
    return data


def words(data):
    return re.sub(r"\s+", " ", data.decode("latin-1")).strip()


def crestron(ip, likely, port=41794):
    """The question Crestron Toolbox asks to list devices. The answer ends in: MODEL [vVERSION (DATE), #SERIAL] @E-MAC"""
    ask = (b"\x14\x00\x00\x00\x01\x04\x00\x03\x00\x00" + b"scanner").ljust(266, b"\0")
    for bound in (False, True) if likely else (False,):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            if bound:  # some devices may answer only to this port. Not tried first: Windows can ask about the firewall.
                try:
                    sock.bind(("", port))
                except OSError:
                    return [("Crestron discovery", "no answer, and port %d is in use, perhaps by Crestron Toolbox" % port, "")]
            sock.sendto(ask, (ip, port))
            end = time.monotonic() + WAIT
            while (left := end - time.monotonic()) > 0:
                sock.settimeout(left)
                try:
                    data, sender = sock.recvfrom(4096)
                except (TimeoutError, ConnectionError):
                    break
                if sender[0] != ip or data[:1] != b"\x15":
                    continue
                name = data[10:266].split(b"\0")[0].decode("latin-1").strip()
                info = data[266:].replace(b"\0", b" ").decode("latin-1").strip()
                serial = re.search(r"[#%]([^\]\s]+)", info)
                return [("name", name, ""), ("Crestron discovery, %d bytes" % len(data), info, serial.group(1) if serial else "")]
    return []


def telnet(ip):
    """Extron and Biamp answer questions on Telnet when no password is set. Others only get their greeting read."""
    with socket.create_connection((ip, 23), timeout=WAIT) as sock:
        hello = talk(sock, 5, b"Tesira Text Protocol Server\r\n", 1.2)
        found = [("Telnet greeting", words(hello) or "(silent)", "")]
        if re.search(rb"(?i)password|login|user ?name", hello):
            return found + [("Telnet", "asks for a password, so nothing was asked", "")]
        if b"extron" in hello.lower():
            for what, ask in (("model (1I)", b"1I"), ("part number (N)", b"N"), ("firmware (Q)", b"Q"), ("serial number (99I)", b"99I")):
                sock.sendall(ask)
                reply = words(talk(sock, WAIT))
                good = "99I" in what and re.fullmatch(r"(?:Inf99\*)?([A-Za-z0-9-]{5,20})", reply)
                found.append(("Extron " + what, reply or "(no answer)", good.group(1) if good else ""))
        elif b"tesira" in hello.lower():
            for ask in ("version", "serialNumber"):
                sock.sendall(b"DEVICE get %s\n" % ask.encode())
                reply = words(talk(sock, WAIT, b'"\r\n'))
                value = re.search(r'\+OK "value":"([^"]*)"', reply)
                found.append(("Biamp " + ask, reply or "(no answer)", value.group(1) if value and ask == "serialNumber" else ""))
    return found


def pjlink(ip):
    with socket.create_connection((ip, 4352), timeout=WAIT) as sock:
        hello = words(talk(sock, WAIT, b"\r"))
        if not hello.upper().startswith("PJLINK 0"):
            return [("PJLink", "asks for a password" if hello.upper().startswith("PJLINK 1") else hello or "(silent)", "")]
        found = []
        for what, ask in (("class", "%1CLSS"), ("maker", "%1INF1"), ("model", "%1INF2"), ("firmware", "%2SVER"), ("serial number", "%2SNUM")):
            sock.sendall(ask.encode() + b" ?\r")
            reply = words(talk(sock, WAIT, b"\r"))
            value = reply.partition("=")[2].strip()
            good = ask == "%2SNUM" and value and not value.upper().startswith("ERR")
            found.append(("PJLink " + what, reply or "(no answer)", value if good else ""))
        return found


def epson(ip):
    """Epson's own control port. The question SNO? is a reading one, like the lamp hours."""
    with socket.create_connection((ip, 3629), timeout=WAIT) as sock:
        sock.sendall(b"ESC/VP.net\x10\x03\x00\x00\x00\x00")
        hello = talk(sock, WAIT)
        if hello[:10] != b"ESC/VP.net" or len(hello) < 16:
            return [("Epson control", "unexpected greeting of %d bytes: %s" % (len(hello), words(hello)), "")]
        if hello[14] != 0x20:
            return [("Epson control", {0x41: "asks for a password", 0x43: "wrong password", 0x53: "busy"}.get(hello[14], "refused, code %02X" % hello[14]), "")]
        sock.sendall(b"SNO?\r")
        reply = words(talk(sock, 4, b":"))
        value = re.search(r"SNO=([^\s:]+)", reply)
        return [("Epson SNO?", reply or "(no answer)", value.group(1) if value else "")]


def display(ip):
    """Samsung professional displays. These numbers are the reading form of the commands, without a value to set."""
    found = []
    with socket.create_connection((ip, 1515), timeout=WAIT) as sock:
        first = b""
        try:
            sock.settimeout(0.7)
            first = sock.recv(64)
        except TimeoutError:
            pass
        if first.startswith(b"MDCSTART"):
            return [("Samsung display control", "secured, asks for a PIN", "")]
        for number in (0xFE, 0x01, 0x00):  # any display, or the two usual display numbers
            for what, code in (("model", 0x8A), ("firmware", 0x0E), ("serial number", 0x0B)):
                body = bytes((code, number, 0))
                sock.sendall(b"\xaa" + body + bytes((sum(body) % 256,)))
                data = talk(sock, WAIT)
                start = data.find(b"\xaa\xff")
                if start < 0 or len(data) < start + 7:
                    if not found:
                        break
                    found.append(("Samsung display " + what, "(no answer)", ""))
                    continue
                size, said, value = data[start + 3], data[start + 4:start + 5], data[start + 6:]
                value = words(value[:max(0, size - 2)].split(b"\0")[0])
                good = said == b"A"
                found.append(("Samsung display " + what, value if good else "refused", value if good and code == 0x0B else ""))
            if found:
                return found
    return [("Samsung display control", "no answer to the model question", "")]


def fetch(ip, port, secure, path, limit=400_000):
    """One page, following redirects only on the same device. Returns (status, server, text, path)."""
    for _ in range(4):
        conn = (http.client.HTTPSConnection(ip, port, timeout=WAIT * 2, context=fp._tls_context()) if secure
                else http.client.HTTPConnection(ip, port, timeout=WAIT * 2))
        try:
            conn.request("GET", path, headers={"User-Agent": "Mozilla/5.0 NetworkScanner", "Accept": "*/*", "Connection": "close"})
            reply = conn.getresponse()
            target = reply.getheader("Location")
            if reply.status in (301, 302, 303, 307, 308) and target:
                parts = urlsplit(urljoin("http%s://%s:%d%s" % ("s" * secure, ip, port, path), target))
                if parts.hostname != ip:
                    return reply.status, "", "", "(sends the browser elsewhere)"
                secure = parts.scheme == "https"
                port, path = parts.port or (443 if secure else 80), (parts.path or "/") + ("?" + parts.query if parts.query else "")
                continue
            body, end = b"", time.monotonic() + 8
            while len(body) < limit and time.monotonic() < end and (chunk := reply.read1(16384)):
                body += chunk
            return reply.status, reply.getheader("Server") or "", body.decode("utf-8", "replace"), path
        finally:
            conn.close()
    return 0, "", "", "(too many redirects)"


NEAR = re.compile(r"""(?i)(serial[\s_-]*(?:number|no\.?|num)?|\bs/n)((?:["'\s:=>]|</?\w+[^>]{0,60}>|&nbsp;){1,40})([A-Za-z0-9][A-Za-z0-9-]{4,24})""")


def page(ip, port, secure, path, listed):
    """Look for a serial number on a page: beside the word "serial", or the one from the list anywhere."""
    status, server, text, end = fetch(ip, port, secure, path)
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    where = "page %s on port %d" % (path, port)
    found = [(where, "status %s, server %s, title %s, %d characters%s" % (
        status, server or "none", fp.clean(html.unescape(title.group(1)), 80) if title else "none", len(text),
        ", ends at " + end if end != path else ""), "")]
    near = [m for m in NEAR.finditer(text) if re.search(r"\d", m.group(3))]
    for match in near[:3]:
        found.append((where + ", beside " + fp.clean(match.group(1)), match.group(3), match.group(3) if fp._serial(match.group(3)) else ""))
    if listed and len(listed) > 4 and not near and (spot := text.upper().find(listed.upper())) >= 0:
        found.append((where + ", serial number of the list found", text[max(0, spot - 60):spot + len(listed) + 10], text[spot:spot + len(listed)]))
    return found


def upnp(ip, listed):
    ask = "M-SEARCH * HTTP/1.1\r\nHOST: %s:1900\r\nMAN: \"ssdp:discover\"\r\nST: upnp:rootdevice\r\nMX: 1\r\n\r\n" % ip
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(WAIT)
        sock.sendto(ask.encode(), (ip, 1900))
        data, sender = sock.recvfrom(4096)
    place = re.search(rb"^location:\s*(\S+)", data, re.I | re.M)
    parts = urlsplit(place.group(1).decode("ascii", "ignore")) if place else None
    if sender[0] != ip or not parts or parts.scheme != "http" or parts.hostname != ip:
        return []
    _, _, text, _ = fetch(ip, parts.port or 80, False, (parts.path or "/") + ("?" + parts.query if parts.query else ""))
    said = {tag: html.unescape(value).strip() for tag, value in re.findall(r"<(manufacturer|modelName|modelNumber|serialNumber)>([^<]*)</\1>", text)}
    return [("UPnP " + tag, value, fp._serial(value) if tag == "serialNumber" else "") for tag, value in said.items()]


def simple(label, answer):
    """The answer of one of Network Scanner's own questions."""
    return [(label + " " + key, value, value if key == "serial" else "")
            for key, value in answer.items() if value and key in ("model", "firmware", "serial")]


def ask(ip, row):
    """All questions that fit one device. Returns (open ports, answers)."""
    listed, ports = row.get("serial", ""), fp.open_ports(ip, PORTS, 1.2)
    about = " ".join((row.get("maker", ""), row.get("model", ""))).lower()
    plan = [("Crestron discovery", lambda: crestron(ip, "crestron" in about or 41794 in ports or 41795 in ports))]
    for port, name, question in ((23, "Telnet", telnet), (4352, "PJLink", pjlink), (3629, "Epson control", epson), (1515, "Samsung display control", display)):
        if port in ports:
            plan.append((name, lambda question=question: question(ip)))
    if 631 in ports:
        plan.append(("Printer", lambda: simple("printer", fp.printer(ip, WAIT))))
    if 8060 in ports:
        plan.append(("Roku", lambda: simple("Roku", fp.roku(ip, WAIT))))
    if 8001 in ports:
        plan.append(("Samsung", lambda: simple("Samsung", fp.samsung(ip, WAIT))))
    if 9197 in ports:
        plan.append(("Samsung media", lambda: simple("Samsung media", {"serial": fp.samsung_serial(ip, WAIT)})))
    plan += [("Bonjour", lambda: simple("Bonjour", fp.announced(ip, WAIT))), ("UPnP", lambda: upnp(ip, listed))]
    for port, secure in ((443, True), (80, False), (8443, True), (8080, False)):
        if port in ports:
            plan.append(("web page on port %d" % port, lambda port=port, secure=secure: page(ip, port, secure, "/", listed)))
    answers, details = [], False
    for name, question in plan:  # grows by one below
        try:
            got = question()
        except (OSError, http.client.HTTPException, ValueError, IndexError) as error:
            quiet = isinstance(error, (TimeoutError, ConnectionError)) and name in ("UPnP", "Crestron discovery")
            got = [] if quiet else [(name, "failed: " + type(error).__name__, "")]
        answers += got
        if (name, question) == plan[-1] and not details:
            # A page with device details, for makers that have one. Asked once, without signing in.
            details = True
            said = about + " ".join("%s %s" % (what, text) for what, text, _ in answers if what != "name" and "failed" not in str(text)).lower()
            path = "/Device/DeviceInfo" if re.search(r"crestron(?! discovery)|crestron discovery, ", said) else "/DeviceInformationX" if "cisco" in said else ""
            place = next(((p, s) for p, s in ((443, True), (80, False)) if p in ports), None)
            if path and place:
                plan.append(("page " + path, lambda: page(ip, *place, path, listed)))
        time.sleep(0.15)
    return ports, answers


# ---- The report ----

def report(results, mask, listed):
    """The text for the file. results is a list of (row, ports, answers)."""
    lines = ["Serial number test %s, %s" % (VERSION, datetime.now().strftime("%Y-%m-%d")),
             "Private details are masked. In a pattern, 9 is a digit and A is a letter.", "Excel list used: %s" % ("yes" if listed else "no"), "", "SUMMARY"]
    for number, (row, ports, answers) in enumerate(results, 1):
        serials = [(what, serial) for what, _, serial in answers if serial]
        lines.append("%2d. %s: %s" % (number, about(row, mask), "; ".join(dict.fromkeys(
            "<%s> from %s, %s" % (shape(serial), what, compare(serial, row.get("serial", ""))) for what, serial in serials))
            or ("no serial number" if answers or ports else "no answer at all")))
        for value, what in models(answers).items():
            lines.append("    Model %s from %s, %s" % (mask(value), what, compare_model(value, row)))
    for number, (row, ports, answers) in enumerate(results, 1):
        lines += ["", "DEVICE %d: %s" % (number, about(row, mask)),
                  "  Open: %s" % (", ".join("%d %s" % (p, PORTS[p]) for p in ports) or "none of the %d ports tried" % len(PORTS))]
        for what, said, serial in answers:
            shown = "<%s> (%d characters)" % (shape(serial), len(serial)) if serial and str(said) == serial else mask(said)
            lines.append("  %s: %s" % (mask(what), "[name]" if what == "name" and said else shown))
    return "\n".join(lines) + "\n"


def about(row, mask):
    text = " ".join(x for x in (row.get("maker", ""), row.get("model", "")) if x)
    return text[:60] if text else "not in the list" if not row.get("listed") else "no maker in the list"


def leaks(text, rows, ips):
    """How often something private of the list or an asked address is still in the text. Should always be 0."""
    low, count = text.lower(), 0
    for value in {r["serial"].lower() for r in rows if len(r["serial"]) > 5} | {r["ip"] for r in rows if r["ip"]} | set(ips):
        count += len(re.findall(r"(?<![a-z0-9.])%s(?![a-z0-9.])" % re.escape(value), low))
    bare = re.sub(r"[^0-9a-z]", "", low)
    return count + sum(netutil.norm_mac(r["mac"]).lower() in bare for r in rows if r["mac"])


# ---- The window ----

def choose_list():
    print("1. Your Excel list (optional, recommended)\n")
    print("   Drag the file onto this window, then press Enter. Or just press Enter to go without.")
    while True:
        path = input("   > ").strip().strip("\"'& ").strip()
        if not path:
            return []
        try:
            rows = workbook.read(path, os.path.basename(path))["rows"]
            print("   Read %d rows. The file is only read, never changed.\n" % len(rows))
            return rows
        except workbook.WorkbookError as error:
            print("   %s Try again, or press Enter to go without." % error)


def choose_devices(rows):
    print("2. Which devices?\n")
    print("   Type addresses separated by commas, for example 192.168.1.20, 192.168.1.30-35.")
    if rows:
        print("   Or type a room exactly as it is in the list.")
    print("   At most %d at a time." % MOST)
    while True:
        text = input("   > ").strip()
        if not text:
            continue
        room = [r["ip"] for r in rows if r["ip"] and r["room"].lower() == text.lower()]
        if room:
            sheets = {r["sheet"] for r in rows if r["ip"] in room and r["room"].lower() == text.lower()}
            if len(sheets) > 1:
                sheets = sorted(sheets)
                print("   That room is on more than one sheet: " + ", ".join("%d %s" % x for x in enumerate(sheets, 1)))
                pick = input("   Which number? > ").strip()
                if not pick.isdigit() or not 1 <= int(pick) <= len(sheets):
                    continue
                room = [r["ip"] for r in rows if r["ip"] and r["sheet"] == sheets[int(pick) - 1] and r["room"].lower() == text.lower()]
            ips = list(dict.fromkeys(room))
        else:
            try:
                ranges = netutil.parse_ranges(text)
            except netutil.RangeError as error:
                print("   No room has that name, and it isn't an address." if rows and not re.match(r"\d+\.", text) else "   %s" % error)
                continue
            if not ranges or not netutil.all_private(ranges):
                print("   Only addresses of a private network are possible, such as 10.x or 192.168.x.")
                continue
            if netutil.count(ranges) > MOST:
                print("   That is %d addresses. Choose at most %d." % (netutil.count(ranges), MOST))
                continue
            ips = [netutil.int_ip(n) for a, b in netutil.merge(ranges) for n in range(a, b + 1)]
        if len(ips) > MOST:
            print("   That room has %d devices. Only the first %d are asked." % (len(ips), MOST))
        return ips[:MOST]


def main():
    print("\nSerial number test\n==================\n")
    print("Asks a few devices for their serial number and model. It only reads: it never signs in,")
    print("never tries a password and changes nothing.\n")
    rows = choose_list()
    by_ip = {r["ip"]: dict(r, listed=True) for r in reversed(rows) if r["ip"]}
    mask, results, asked = Mask(rows), [], []
    while True:
        ips = choose_devices(rows)
        print("\n   Asking %d device%s, one at a time, about 5 to 20 seconds each. Ctrl+C stops.\n" % (len(ips), "s" * (len(ips) != 1)))
        try:
            for ip in ips:
                row = by_ip.get(ip, {})
                print("   %2d. %-15s %s ... " % (len(results) + 1, ip, about(row, mask)), end="", flush=True)
                ports, answers = ask(ip, row)
                results.append((row, ports, answers))
                asked.append(ip)
                for what, said, _ in answers:
                    if what == "name":
                        mask.add(str(said), "[name]")
                    if "Crestron discovery" in what and (mac := re.search(r"(?i)@E-([0-9a-f]{12})", said)):
                        mask.mac(mac.group(1))
                        mask._build()
                serials, reported = list(dict.fromkeys(s for _, _, s in answers if s)), models(answers)
                for value in reported:
                    mask.model(value, serials)
                print("; ".join("%s (%s)" % (s, compare(s, row.get("serial", ""))) for s in serials)
                      or ("no serial number" if answers or ports else "no answer"))
                for value in reported:
                    print("       model %s (%s)" % (value, compare_model(value, row)))
        except KeyboardInterrupt:
            print("stopped")
        if input("\n   Ask more devices? Type y and press Enter, or just press Enter to finish. > ").strip().lower() not in ("y", "yes"):
            break
        print()
    if not results:
        return
    text = report(results, mask, bool(rows))
    path = os.path.join(os.path.dirname(HERE), "Result %s.txt" % datetime.now().strftime("%Y-%m-%d %H.%M.%S"))
    left = leaks(text, rows, asked)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    print("\nSaved: %s" % path)
    if left:
        print("CAREFUL: %d private details may still be in it. Look it over before you share it." % left)
    else:
        print("Look it over, then share only this file. The serial numbers above are shown only here.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
