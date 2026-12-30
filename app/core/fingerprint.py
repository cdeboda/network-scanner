"""Read-only questions asked of a device that is already known to be online.

Nothing here signs in, sends control commands or changes a device. It reads the
greeting text a service offers, the first part of its web page, its HTTPS
certificate, its Windows (NetBIOS) name, and PJLink projector information.
"""
import html
import http.client
import json
import re
import select
import socket
import ssl
import struct
import time
import warnings
import zlib
from urllib.parse import urljoin, urlsplit

warnings.filterwarnings("ignore", category=DeprecationWarning)


def clean(text, limit=160):
    """Device-supplied text, reduced to one printable line."""
    text = re.sub(r"\s+", " ", str(text or ""))
    return "".join(c for c in text if c.isprintable()).strip()[:limit]


def open_ports(ip, ports, timeout, batch=6):
    """Return the ports that accept a TCP connection."""
    found = []
    ports = list(ports)
    for start in range(0, len(ports), batch):
        waiting = {}
        try:
            for port in ports[start:start + batch]:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.setblocking(False)
                waiting[sock] = port
                sock.connect_ex((ip, port))
            deadline = time.monotonic() + timeout
            while waiting:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                # Windows reports a refused connection in the third list.
                _, ready, failed = select.select([], list(waiting), list(waiting), left)
                for sock in set(ready) | set(failed):
                    port = waiting.pop(sock)
                    if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0 and sock in ready:
                        found.append(port)
                    sock.close()
        except (OSError, ValueError):
            pass
        finally:
            for sock in waiting:
                sock.close()
    return sorted(found)


def any_port(ip, ports, timeout):
    """True as soon as one port accepts a connection."""
    # Six at a time: much faster than one by one, without looking like an attack.
    return any(open_ports(ip, ports[start:start + 6], timeout) for start in range(0, len(ports), 6))


def _tls_context():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # AV gear uses self-signed certificates
    for change in (lambda: ctx.set_ciphers("ALL:@SECLEVEL=0"),
                   lambda: setattr(ctx, "minimum_version", ssl.TLSVersion.TLSv1),
                   lambda: setattr(ctx, "options", ctx.options | 0x4)):
        try:
            change()  # older AV firmware only speaks older TLS
        except (ssl.SSLError, ValueError):
            pass
    return ctx


def _der(data, pos):
    tag, length = data[pos], data[pos + 1]
    pos += 2
    if length & 0x80:
        size = length & 0x7F
        length = int.from_bytes(data[pos:pos + size], "big")
        pos += size
    return tag, pos, pos + length


def cert_subject(data):
    """Pull the readable subject out of a DER certificate."""
    names = {b"\x55\x04\x03": "CN", b"\x55\x04\x0a": "O", b"\x55\x04\x0b": "OU"}
    try:
        _, pos, _ = _der(data, 0)          # Certificate
        _, pos, _ = _der(data, pos)        # TBSCertificate
        tag, _, end = _der(data, pos)
        if tag == 0xA0:                    # version
            pos = end
        for _ in range(4):                 # serial, algorithm, issuer, validity
            _, _, pos = _der(data, pos)
        _, pos, stop = _der(data, pos)     # subject
        parts = []
        while pos < stop:
            _, inner, pos = _der(data, pos)
            _, inner, _ = _der(data, inner)
            _, oid, oid_end = _der(data, inner)
            tag, val, val_end = _der(data, oid_end)
            name = names.get(data[oid:oid_end])
            if name:
                codec = "utf-16-be" if tag == 0x1E else "utf-8"
                parts.append("%s=%s" % (name, data[val:val_end].decode(codec, "replace")))
        return clean(", ".join(parts))
    except (IndexError, ValueError):
        return ""


def web(ip, port, secure, timeout):
    """Read a device's web page title, server name, login realm and certificate."""
    result = {"title": "", "server": "", "realm": "", "cert": ""}
    path = "/"
    deadline = time.monotonic() + timeout * 4
    for _ in range(4):
        conn = None
        try:
            if secure:
                conn = http.client.HTTPSConnection(ip, port, timeout=timeout, context=_tls_context())
            else:
                conn = http.client.HTTPConnection(ip, port, timeout=timeout)
            conn.connect()
            if secure and not result["cert"]:
                result["cert"] = cert_subject(conn.sock.getpeercert(True) or b"")
            conn.request("GET", path, headers={"User-Agent": "Mozilla/5.0 NetworkScanner",
                                               "Accept": "text/html,*/*", "Connection": "close"})
            resp = conn.getresponse()
            result["server"] = result["server"] or clean(resp.getheader("Server"))
            realm = re.search(r'realm="?([^",]+)', resp.getheader("WWW-Authenticate") or "", re.I)
            if realm:
                result["realm"] = clean(realm.group(1))
            target = resp.getheader("Location")
            if resp.status in (301, 302, 303, 307, 308) and target:
                parts = urlsplit(urljoin("http%s://%s:%d%s" % ("s" if secure else "", ip, port, path), target))
                if parts.hostname != ip:
                    return result
                secure = parts.scheme == "https"
                port = parts.port or (443 if secure else 80)
                path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                continue
            # A 401 or 403 page still often names the device, so read it too.
            body = b""
            while len(body) < 65536 and time.monotonic() < deadline:
                chunk = resp.read1(8192)
                if not chunk:
                    break
                body += chunk
                if b"</title>" in body.lower():
                    break
            title = re.search(r"<title[^>]*>(.*?)</title>", body.decode("utf-8", "replace"), re.I | re.S)
            if title:
                result["title"] = clean(html.unescape(title.group(1)))
            return result
        except (OSError, ValueError, http.client.HTTPException):
            return result
        finally:
            if conn:
                conn.close()
    return result


def greeting(ip, port, timeout):
    """Read the text a Telnet or SSH service sends on its own. Sends nothing."""
    data = b""
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            deadline = time.monotonic() + timeout
            while len(data) < 2048:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                sock.settimeout(min(left, 0.5) if data else left)
                chunk = sock.recv(1024)
                if not chunk:
                    break
                data += chunk
    except OSError:
        pass
    data = re.sub(rb"\xff\xfa.*?\xff\xf0|\xff[\xfb-\xfe].|\xff.", b"", data, flags=re.S)
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", data.decode("utf-8", "replace"))
    return clean(text, 240)


def pjlink(ip, timeout):
    """Read name, maker and model from a PJLink projector without a password."""
    result = {}
    try:
        with socket.create_connection((ip, 4352), timeout=timeout) as sock:
            sock.settimeout(timeout)
            stream = sock.makefile("rb")

            def line():
                raw = b""
                while len(raw) < 256:
                    char = stream.read(1)
                    if not char or char == b"\r":
                        break
                    raw += char
                return clean(raw.decode("utf-8", "replace"))

            hello = line()
            if not hello.upper().startswith("PJLINK"):
                return {}
            result["pjlink"] = "Yes"
            if not hello.upper().startswith("PJLINK 0"):
                result["pjlink"] = "Yes, password protected"
                return result
            for key, command in (("name", "NAME"), ("maker", "INF1"), ("model", "INF2")):
                sock.sendall(("%%1%s ?\r" % command).encode())
                reply = line()
                head, _, value = reply.partition("=")
                if head.upper() == "%1" + command and not value.upper().startswith("ERR"):
                    result[key] = value.strip()
    except OSError:
        pass
    return result


# Newer Kasa and Tapo devices only answer a question that carries a public key. The private half
# of this one was thrown away: the parts of the answer it would unlock are not needed.
TPLINK_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAvg7HU5jBFKVzQNQ3xLWy
XQGqEcC8nAQgVLN1QywsNZ6OH9SBXOVGpbWx9+5AWvvzUK+dh01cDEDXeYHd/Hmy
aF8D1KqL8uHYyArjusBDwdCSeNjRxDKORa99UhtH2TF/06goGuXacv2F69Lb0tap
8cMvn6i/eIuYh+LerW5V7WjncrILl+Ym5Zr8Gn/UURaI8FT8kVqrr2scEj2vuTHy
40zrgDYUw6sa93bPxE4sxFr4p30rz985G1WCXXQ4G4dChbdzx5y5sw2pTvql6Wvk
hGrmPmd+bIwWEZL943W/s3yOQZ6pvhoMhWPx2nEMOxLygK799lWs5FycxMkaRwn/
DwIDAQAB
-----END PUBLIC KEY-----
"""


def _tplink_scramble(data, reading=False):
    key, out = 171, bytearray()
    for byte in data:
        out.append(byte ^ key)
        key = byte if reading else out[-1]
    return bytes(out)


def _tplink_question():
    body = json.dumps({"params": {"rsa_key": TPLINK_KEY}}).encode()
    head = struct.pack(">BBHHBBI", 2, 0, 1, len(body), 17, 0, 0x4E533031)
    check = zlib.crc32(head + struct.pack(">I", 0x5A6B7C8D) + body)
    return head + struct.pack(">I", check) + body


def tplink(ip, timeout, ports=(9999, 20002)):
    """Ask a Kasa or Tapo device for its model, firmware version and the name given in its app.

    Both questions only read. Older devices answer the first with much more, including where the
    home is, so everything else is dropped here.
    """
    result = {"name": "", "model": "", "firmware": "", "how": ""}
    questions = _tplink_questions()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            start = time.monotonic()
            deadline = start + timeout
            sends = [start, start + timeout / 3]  # Wi-Fi drops packets, so ask a second time
            while (now := time.monotonic()) < deadline:
                if sends and now >= sends[0]:
                    sends.pop(0)
                    for port, question in zip(ports, questions):
                        try:
                            sock.sendto(question, (ip, port))
                        except ConnectionResetError:
                            pass
                sock.settimeout(max(0.01, (sends[0] if sends else deadline) - time.monotonic()))
                try:
                    data, sender = sock.recvfrom(8192)
                except (TimeoutError, ConnectionResetError):  # Windows reports a closed port as a reset
                    continue
                if sender[0] != ip or sender[1] not in ports:
                    continue
                name, model, firmware = _tplink_answer(data, sender[1] == ports[0])
                result["firmware"] = result["firmware"] or firmware
                result["name"], result["model"] = result["name"] or name, model if name and model else result["model"] or model
                if model:
                    result["how"] = result["how"] or "on port %d" % sender[1]
                    if name:
                        break
                    sends, deadline = [], min(deadline, time.monotonic() + 0.3)  # the other may know the name
    except OSError:
        pass
    if not result["model"]:
        result["name"], result["model"], result["firmware"], result["how"] = _tplink_tcp(ip, ports[0], timeout / 2)
    return result


def _tplink_questions():
    return _tplink_scramble(b'{"system":{"get_sysinfo":{}}}'), _tplink_question()


def _tplink_tcp(ip, port, timeout):
    """The same question as port 9999 above, over TCP. Returns (name, model, firmware, what happened)."""
    ask, data = _tplink_questions()[0], b""
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.sendall(struct.pack(">I", len(ask)) + ask)
            deadline = time.monotonic() + timeout
            while len(data) < 4 or len(data) < 4 + min(65536, struct.unpack(">I", data[:4])[0]):
                sock.settimeout(max(0.01, deadline - time.monotonic()))
                part = sock.recv(8192)
                if not part:
                    break
                data += part
    except ConnectionRefusedError:
        return "", "", "", "refused"
    except OSError:
        if not data:
            return "", "", "", ""
    name, model, firmware = _tplink_answer(data[4:], True)
    return name, model, firmware, "on port %d" % port if model else ""


UBIQUITI_QUESTIONS = b"\x01\0\0\0", b"\x02\x08\0\0"  # the two versions of its discovery service, on port 10001
UBIQUITI_MODELS = {"UNVRINS": "UniFi NVR Instant"}  # short names that say little. Others are shown as the device says them


def _ubiquiti_answer(data):
    """The model and firmware version in an answer of Ubiquiti's discovery service, or {}.

    The answer holds much more, such as names and MAC addresses. Everything else is dropped here.
    """
    if len(data) < 4 or data[0] > 2:
        return {}
    end, pos, found = 4 + struct.unpack(">H", data[2:4])[0], 4, {}
    if end > len(data):
        return {}
    while pos + 3 <= end:
        kind, size = struct.unpack(">BH", data[pos:pos + 3])
        pos += 3 + size
        if pos > end:
            break
        if kind in (0x03, 0x0C, 0x14, 0x15):  # firmware, short name, model, product name
            found[kind] = clean(data[pos - size:pos].decode("utf-8", "replace").replace("\0", " "), 60)
    model = found.get(0x14) or found.get(0x15) or found.get(0x0C) or ""
    # A console says "6.1.7". A camera names the whole build, like "UVC.S5L.v5.6.27.67.a1b2c3d.250101.1200".
    version = re.search(r"(?:^|[._])v(\d+\.\d+\.\d+)|(?:^|_)(\d+\.\d+\.\d+)", found.get(0x03, ""))
    return {"model": UBIQUITI_MODELS.get(model, model), "firmware": version.group(1) or version.group(2) if version else ""} if model else {}


def shout(nic, kind, seconds):
    """Ask a whole local network at once and return {ip: answer}, for devices that ignore a direct question.

    kind "names" asks for Bonjour names, "tplink" asks Kasa and Tapo devices, and "ubiquiti" asks UniFi and other
    Ubiquiti devices.
    """
    heard = {}
    everyone = socket.inet_ntoa(struct.pack(">I", nic["last"]))
    if kind == "names":
        letters = [(("224.0.0.251", 5353), _names_question(NAMED_SERVICES))]
    elif kind == "ubiquiti":
        # UniFi cameras answer only what is sent to 255.255.255.255, and only the first question.
        letters = [((to, 10001), q) for to in {everyone, "255.255.255.255"} for q in UBIQUITI_QUESTIONS]
    else:
        letters = [((to, port), q) for to in {everyone, "255.255.255.255"}
                   for port, q in zip((9999, 20002), _tplink_questions())]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((nic["ip"], 0))
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(nic["ip"]))
            start = time.monotonic()
            sends = [start, start + seconds * 0.3, start + seconds * 0.6]
            while (now := time.monotonic()) < start + seconds:
                if sends and now >= sends[0]:
                    sends.pop(0)
                    for to, question in letters:
                        try:
                            sock.sendto(question, to)
                        except OSError:
                            pass
                sock.settimeout(max(0.01, (sends[0] if sends else start + seconds) - time.monotonic()))
                try:
                    data, (ip, port) = sock.recvfrom(9000)
                except (TimeoutError, ConnectionResetError):
                    continue
                if kind == "names":
                    answer, names = heard.setdefault(ip, (dict(SILENT), {}))
                    try:
                        _read_announcement(data, None, names, answer)
                    except (IndexError, ValueError, struct.error):
                        pass
                elif kind == "ubiquiti":
                    answer = _ubiquiti_answer(data)
                    if answer:  # a device can answer both questions, and leave the version out of one
                        old = heard.setdefault(ip, answer)
                        old["firmware"] = old["firmware"] or answer["firmware"]
                else:
                    name, model, firmware = _tplink_answer(data, port == 9999)
                    if model:
                        old = heard.setdefault(ip, {"name": "", "model": model, "firmware": ""})
                        old["name"], old["firmware"] = old["name"] or name, old["firmware"] or firmware
    except OSError:
        pass
    if kind == "names":
        return {ip: _named(answer, names) for ip, (answer, names) in heard.items()}
    return heard


def google_device(ip, timeout, ports=((8443, True), (8008, False))):
    """Read the name, model and firmware that a Google or Nest speaker, display or Chromecast gives without a login."""
    for port, secure in ports:
        kind = http.client.HTTPSConnection if secure else http.client.HTTPConnection
        conn = kind(ip, port, timeout=timeout, **({"context": _tls_context()} if secure else {}))
        try:
            conn.request("GET", "/setup/eureka_info?params=name,device_info,build_info", headers={"Connection": "close"})
            reply = conn.getresponse()
            info = json.loads(reply.read(65536)) if reply.status == 200 else {}
            model = clean((info.get("device_info") or {}).get("model_name"), 60)
            name = clean(info.get("name"), 80)
            if model or name:
                version = re.match(r"\d+(\.\d+)+", str((info.get("build_info") or {}).get("cast_build_revision") or ""))  # of "1.68.cast_..."
                return {"name": name, "model": model, "firmware": version.group() if version else ""}
        except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError, RecursionError):
            pass
        finally:
            conn.close()
    return {"name": "", "model": "", "firmware": ""}


def _serial(value):
    """A serial number, or "" for a placeholder such as "00000000" and for a made-up ID."""
    text = clean(value, 60)
    if re.fullmatch(r"(?i)(uuid:)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", text):
        return ""
    return text if re.search(r"[1-9A-Za-z]", text) and text.lower() not in ("unknown", "none", "n/a", "not set") else ""


def printer(ip, timeout, port=631):
    """Read the serial number and firmware a printer gives over IPP, the question every computer asks before it prints."""
    def field(tag, name, value):
        return struct.pack(">BH", tag, len(name)) + name + struct.pack(">H", len(value)) + value

    question = (struct.pack(">BBHI", 2, 0, 0x000B, 1) + b"\x01" + field(0x47, b"attributes-charset", b"utf-8") +
                field(0x48, b"attributes-natural-language", b"en") +
                field(0x45, b"printer-uri", b"ipp://%s:%d/ipp/print" % (ip.encode(), port)) +
                field(0x44, b"requested-attributes", b"printer-device-id") +
                field(0x44, b"", b"printer-firmware-string-version") + b"\x03")
    conn, said = http.client.HTTPConnection(ip, port, timeout=timeout), {}
    try:
        conn.request("POST", "/ipp/print", question, {"Content-Type": "application/ipp", "Connection": "close"})
        reply = conn.getresponse()
        data = reply.read(65536) if reply.status == 200 else b""
        pos = 8
        while pos < len(data) and data[pos] != 3:
            if data[pos] < 0x10:  # the start of a group
                pos += 1
                continue
            size = struct.unpack(">H", data[pos + 1:pos + 3])[0]
            name, pos = data[pos + 3:pos + 3 + size], pos + 3 + size
            size = struct.unpack(">H", data[pos:pos + 2])[0]
            said.setdefault(name, data[pos + 2:pos + 2 + size].decode("utf-8", "replace"))
            pos += 2 + size
    except (OSError, http.client.HTTPException, struct.error):
        pass
    finally:
        conn.close()
    # Like "MFG:HP;MDL:HP LaserJet;SN:ABC123;". Only the serial number of it is used.
    keys = dict(part.strip().split(":", 1) for part in said.get(b"printer-device-id", "").split(";") if ":" in part)
    version = re.match(r"\w+(\.\w+)*", said.get(b"printer-firmware-string-version", "").strip())
    return {"serial": next((s for s in (_serial(keys.get(k)) for k in ("SN", "SERN", "SERIALNUMBER")) if s), ""),
            "firmware": clean(version.group(), 40) if version else ""}


def roku(ip, timeout, port=8060):
    """Read the name, model, firmware and serial number a Roku gives without a login. A model is like "Roku Express 4K+ (3941X2)".

    The answer also has other IDs and the Wi-Fi name, which are dropped here.
    """
    conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", "/query/device-info", headers={"Connection": "close"})
        reply = conn.getresponse()
        text = reply.read(65536).decode("utf-8", "replace") if reply.status == 200 else ""
    except (OSError, http.client.HTTPException):
        text = ""
    finally:
        conn.close()
    said = {tag: clean(html.unescape(value), 80) for tag, value in re.findall(r"<([a-z-]+)>([^<]*)</\1>", text)}
    name, number = said.get("model-name", ""), said.get("model-number", "")
    return {"name": said.get("user-device-name") or said.get("friendly-device-name", ""),
            "model": "%s (%s)" % (name, number) if name and number and number not in name else name or number,
            "firmware": said.get("software-version", ""), "serial": _serial(said.get("serial-number"))}


def samsung(ip, timeout, port=8001):
    """Read the name and model a Samsung TV gives without a login. Everything else it says is dropped."""
    conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", "/api/v2/", headers={"Connection": "close"})
        reply = conn.getresponse()
        info = json.loads(reply.read(65536))["device"] if reply.status == 200 else {}
        return {"name": re.sub(r"^\[TV\]\s*", "", clean(info.get("name"), 80)), "model": clean(info.get("modelName"), 60)}
    except (OSError, http.client.HTTPException, ValueError, KeyError, AttributeError, TypeError, RecursionError):
        return {"name": "", "model": ""}
    finally:
        conn.close()


def samsung_serial(ip, timeout, port=9197):
    """Read the serial number in the description a Samsung TV has for other players at home."""
    conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", "/dmr", headers={"Connection": "close"})
        reply = conn.getresponse()
        text = reply.read(65536).decode("utf-8", "replace") if reply.status == 200 else ""
    except (OSError, http.client.HTTPException):
        text = ""
    finally:
        conn.close()
    found = re.search(r"<serialNumber>([^<]*)</serialNumber>", text)
    return _serial(html.unescape(found.group(1))) if found else ""


def vizio(ip, timeout, port=7345):
    """Read the model, firmware and serial number a Vizio TV gives without pairing.

    The answer also has other IDs, such as one for advertising, which are dropped here.
    """
    conn = http.client.HTTPSConnection(ip, port, timeout=timeout, context=_tls_context())
    try:
        conn.request("GET", "/state/device/deviceinfo", headers={"Connection": "close"})
        reply = conn.getresponse()
        items = json.loads(reply.read(65536))["ITEMS"] if reply.status == 200 else []
        for value in (item["VALUE"] for item in items):
            system = value.get("SYSTEM_INFO") or {}
            model = clean(value.get("MODEL_NAME") or system.get("MODEL_NAME"), 60)
            if model:
                return {"name": "", "model": model, "firmware": clean(system.get("VERSION"), 40), "serial": _serial(system.get("SERIAL_NUMBER"))}
    except (OSError, http.client.HTTPException, ValueError, KeyError, AttributeError, TypeError, RecursionError):
        pass
    finally:
        conn.close()
    return {"name": "", "model": "", "firmware": "", "serial": ""}


def _tplink_answer(data, older):
    """Returns (name, model, firmware). The newer answer has no name or firmware."""
    try:
        if older:
            info = json.loads(_tplink_scramble(data, True))["system"]["get_sysinfo"]
            name, model, firmware = info.get("alias"), info.get("model"), str(info.get("sw_ver") or "")
        else:
            info = json.loads(data[16:])["result"]
            name, model, firmware = "", info.get("device_model"), ""
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return "", "", ""
    version = re.match(r"\d+(\.\d+)+", firmware)  # of "1.1.5 Build 210422 Rel.082129"
    return clean(name, 80), clean(str(model or "").split("(")[0], 40), version.group() if version else ""  # HS200(US) is an HS200


def netbios(ip, timeout):
    """Return (name, mac) from a NetBIOS node status request."""
    query = (struct.pack(">HHHHHH", 0x5053, 0, 1, 0, 0, 0) + b"\x20" + b"CK" + b"A" * 30 +
             b"\x00" + struct.pack(">HH", 0x21, 1))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(query, (ip, 137))
            data, sender = sock.recvfrom(2048)
            if sender[0] != ip or len(data) < 57:
                return "", ""
            total, pos, name = data[56], 57, ""
            for _ in range(total):
                raw, suffix, flags = data[pos:pos + 15], data[pos + 15], data[pos + 16]
                if suffix == 0 and not flags & 0x80 and not name:
                    name = clean(raw.decode("ascii", "replace"))
                pos += 18
            return name, data[pos:pos + 6].hex()
    except (OSError, IndexError):
        return "", ""


def dns_name(ip):
    try:
        name = socket.gethostbyaddr(ip)[0]
        return "" if name == ip else clean(name)
    except (OSError, UnicodeError):
        return ""


# Services whose advertised name is one a person chose, most useful first.
NAMED_SERVICES = ("_googlecast._tcp.local", "_airplay._tcp.local", "_sonos._tcp.local", "_ipp._tcp.local",
                  "_printer._tcp.local", "_hap._tcp.local", "_androidtvremote2._tcp.local",
                  "_spotify-connect._tcp.local", "_raop._tcp.local")


SILENT = {"host": "", "name": "", "services": "", "model": "", "firmware": "", "serial": ""}  # nothing announced


def _dns_labels(data, pos):
    """Read a DNS name. Returns (labels, position after it)."""
    labels, end = [], None
    for _ in range(64):  # also stops names that point at themselves
        size = data[pos]
        if size & 0xC0 == 0xC0:
            end = pos + 2 if end is None else end
            pos = (size & 0x3F) << 8 | data[pos + 1]
        elif size == 0:
            return labels, pos + 1 if end is None else end
        else:
            labels.append(data[pos + 1:pos + 1 + size].decode("utf-8", "replace"))
            pos += 1 + size
    raise ValueError("bad DNS name")


def announced(ip, timeout, port=5353):
    """Ask a device directly for its Bonjour (mDNS) names.

    Returns {"host", "name", "services", "model", "firmware", "serial"}. The question goes only to this device.
    """
    result = dict(SILENT)
    reverse = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    query = _names_question((reverse,) + NAMED_SERVICES)
    names = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(query, (ip, port))
            deadline = time.monotonic() + timeout
            while (left := deadline - time.monotonic()) > 0:
                sock.settimeout(left)
                data, sender = sock.recvfrom(9000)
                if sender[0] == ip:
                    deadline = min(deadline, time.monotonic() + 0.3)  # allow for a second packet
                    try:
                        _read_announcement(data, reverse, names, result)
                    except (IndexError, ValueError, struct.error):
                        pass
    except OSError:
        pass
    return _named(result, names)


def _names_question(wanted):
    query = struct.pack(">HHHHHH", 0x5053, 0, len(wanted), 0, 0, 0)
    for name in wanted:
        query += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
        query += struct.pack(">HH", 12, 0x8001)  # PTR, unicast reply wanted
    return query


def _named(result, names):
    found = [s for s in NAMED_SERVICES if s in names]
    result["services"] = " ".join(s[:-6] + "." for s in found)
    if found:
        result["name"] = names[found[0]]
    return result


def _read_announcement(data, reverse, names, result):
    _, _, questions, *counts = struct.unpack_from(">HHHHHH", data)
    pos = 12
    for _ in range(questions):
        pos = _dns_labels(data, pos)[1] + 4
    for _ in range(sum(counts)):
        labels, pos = _dns_labels(data, pos)
        kind, _, _, size = struct.unpack_from(">HHIH", data, pos)
        pos += 10
        owner = ".".join(labels).lower()
        if kind == 12 and owner == reverse:
            result["host"] = clean(".".join(_dns_labels(data, pos)[0]))
        elif kind == 12 and owner in NAMED_SERVICES:
            instance = (_dns_labels(data, pos)[0] or [""])[0]
            # AirPlay audio names look like A1B2C3D4E5F6@Kitchen.
            names.setdefault(owner, clean(instance.split("@", 1)[-1]))
        elif kind == 16 and "._airplay._tcp" in owner:
            end, item = pos + size, pos
            while item < end:
                key, _, value = data[item + 1:item + 1 + data[item]].decode("utf-8", "replace").partition("=")
                if key.lower() == "serialnumber":
                    result["serial"] = _serial(value)
                elif key.lower() == "fv":  # like "p20.T-ABC-2310.0", where the first part is the version of AirPlay
                    result["firmware"] = clean(re.sub(r"^p\d+\.", "", value), 40)
                item += 1 + data[item]
        elif kind == 16 and re.search(r"\._(googlecast|ipp|printer)\._tcp", owner):
            cast, end, item = "._googlecast._tcp" in owner, pos + size, pos
            while item < end:  # Cast: the friendly name is fn= and the model is md=. Printers: the model is ty=.
                text = data[item + 1:item + 1 + data[item]]
                if not cast:
                    if text.startswith(b"ty=") and not result["model"]:
                        result["model"] = clean(text[3:].decode("utf-8", "replace"), 60)
                elif text.startswith(b"fn="):
                    names["_googlecast._tcp.local"] = clean(text[3:].decode("utf-8", "replace"))
                elif text.startswith(b"md="):
                    result["model"] = clean(text[3:].decode("utf-8", "replace"), 60)
                item += 1 + data[item]
        pos += size


def upnp(ip, timeout, port=1900):
    """Ask a device directly for its UPnP description: name, maker, model."""
    ask = ("M-SEARCH * HTTP/1.1\r\nHOST: %s:%d\r\nMAN: \"ssdp:discover\"\r\n"
           "ST: upnp:rootdevice\r\nMX: 1\r\n\r\n" % (ip, port)).encode()
    result = {"name": "", "maker": "", "model": ""}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(ask, (ip, port))
            data, sender = sock.recvfrom(4096)
        found = re.search(rb"^location:\s*(\S+)", data, re.I | re.M)
        if sender[0] != ip or not found:
            return result
        parts = urlsplit(found.group(1).decode("ascii", "ignore"))
        if parts.scheme != "http" or parts.hostname != ip:  # never follow it elsewhere
            return result
        conn = http.client.HTTPConnection(ip, parts.port or 80, timeout=timeout)
        try:
            conn.request("GET", (parts.path or "/") + ("?" + parts.query if parts.query else ""),
                         headers={"User-Agent": "Mozilla/5.0 NetworkScanner", "Connection": "close"})
            reply, body = conn.getresponse(), b""
            deadline = time.monotonic() + timeout * 2
            while len(body) < 65536 and time.monotonic() < deadline:
                chunk = reply.read1(8192)
                if not chunk:
                    break
                body += chunk
        finally:
            conn.close()
        text = body.decode("utf-8", "replace")
        for key, tag in (("name", "friendlyName"), ("maker", "manufacturer"), ("model", "modelName")):
            value = re.search(r"<%s>(.*?)</%s>" % (tag, tag), text, re.S)
            if value:
                result[key] = clean(html.unescape(value.group(1)))
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return result
