"""Read-only questions asked of a device that is already known to be online.

Nothing here signs in, sends control commands or changes a device. It reads the
greeting text a service offers, the first part of its web page, its HTTPS
certificate, its Windows (NetBIOS) name, and PJLink projector information.
"""
import html
import http.client
import re
import select
import socket
import ssl
import struct
import time
import warnings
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
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            if sock.connect_ex((ip, port)) == 0:
                return True
        except OSError:
            pass
        finally:
            sock.close()
    return False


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

    Returns {"host", "name", "services"}. The question goes only to this device.
    """
    result = {"host": "", "name": "", "services": ""}
    reverse = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    query = struct.pack(">HHHHHH", 0x5053, 0, 1 + len(NAMED_SERVICES), 0, 0, 0)
    for name in (reverse,) + NAMED_SERVICES:
        query += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
        query += struct.pack(">HH", 12, 0x8001)  # PTR, unicast reply wanted
    names = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(query, (ip, port))
            deadline = time.monotonic() + timeout
            while (left := deadline - time.monotonic()) > 0:
                sock.settimeout(left)
                data, sender = sock.recvfrom(9000)
                if sender[0] == ip:
                    try:
                        _read_announcement(data, reverse, names, result)
                    except (IndexError, ValueError, struct.error):
                        pass
    except OSError:
        pass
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
        elif kind == 16 and "._googlecast._tcp" in owner:
            end, item = pos + size, pos
            while item < end:  # the friendly name is the fn= entry
                text = data[item + 1:item + 1 + data[item]]
                if text.startswith(b"fn="):
                    names["_googlecast._tcp.local"] = clean(text[3:].decode("utf-8", "replace"))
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
