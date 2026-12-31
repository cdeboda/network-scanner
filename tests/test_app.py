"""python3 -I tests/test_app.py   (no network access needed)"""
import zlib, csv, hashlib, http.server, io, json, os, re, shutil, socket, struct, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(os.path.dirname(HERE), "app")
sys.path[:0] = [APP, os.path.join(APP, "lib")]
from unittest import mock
from core import compare, devices, export, fingerprint, netutil as n, rules, scanner, store, vendors, workbook, free
from core.rules import Classifier
from core.server import App, Handler, Server
from core.store import Store, StoreError
from openpyxl import Workbook, load_workbook
DEF = os.path.join(APP, "defaults")
CLS = Classifier(json.load(open(os.path.join(DEF, "device_rules.json"), encoding="utf-8")))
WORDS = json.load(open(os.path.join(DEF, "settings.json")))["reservedWords"]

def signal_now(handler=None):
    import signal
    return signal.signal(signal.SIGINT, handler) if handler else signal.getsignal(signal.SIGINT)
def host(ip, mac="", **k):
    h = dict(ip=ip, mac=mac, vendor="", hostname="", type="Unknown", model="", ports=[], banner="", maker="", web="", foundBy="Ping"); h.update(k); return h
def rec(hosts, rng="10.40.32.0/24", **k):
    r = dict(id="b", hosts=hosts, ranges=n.parse_ranges(rng), range=rng, state="done", started="2026-12-21T10:00:00", finished="2026-12-21T10:01:00", notes=[], building="T"); r.update(k); return r
def book(rows, head=("IP", "MAC Address", "Hostname", "Manufacturer", "Model", "Type", "SN", "Room", "Other")):
    b = Workbook(); s = b.active; s.append(head)
    for r in rows: s.append(r)
    out = io.BytesIO(); b.save(out); return workbook.read(out.getvalue(), "t.xlsx", WORDS)

class Ranges(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(n.range_text([n.parse_range("10.40.8.0/24")]), "10.40.8.1-10.40.8.254")
        self.assertEqual(n.parse_range("10.40.8.10-20"), n.parse_range("10.40.8.10 \u2013 10.40.8.20"))
        self.assertEqual(n.count([n.parse_range("1.1.1.1/32")]), 1); self.assertEqual(n.count([n.parse_range("1.1.1.0/31")]), 2)
        for bad in ("", "x", "10.40.8.300", "10.40.8.9-10.40.8.1", "10.40.8.0/33"):
            with self.assertRaises(n.RangeError): n.parse_range(bad)
        self.assertEqual(n.count(n.merge(n.parse_ranges("10.0.0.1-5, 10.0.0.4-9"))), 9)
    def test_subtract(self):
        t = lambda a, b: n.range_text(n.subtract(n.parse_ranges(a), n.parse_ranges(b)))
        self.assertEqual(t("10.0.0.1-10", "10.0.0.1, 10.0.0.4-5, 10.0.0.9-20, 10.9.0.1"), "10.0.0.2-10.0.0.3, 10.0.0.6-10.0.0.8")
        self.assertEqual((t("10.0.0.1-10", ""), t("10.0.0.1-3, 10.0.0.7", "10.0.0.0/24"), t("10.0.0.1-3, 10.0.0.7-9", "10.0.0.2-8")), ("10.0.0.1-10.0.0.10", "", "10.0.0.1, 10.0.0.9"))
    def test_label(self):
        s, d = n.parse_ranges("10.40.8.0/24"), n.parse_ranges("10.40.9.0-10.40.15.254")
        self.assertEqual([scanner.label_for(n.ip_int(i), s, d) for i in ("10.40.8.9", "10.40.9.0", "10.9.0.1")], ["Static", "DHCP", ""])

class Vendor(unittest.TestCase):
    def test_lookup(self):
        v = vendors.Vendors(os.path.join(DEF, "vendors.tsv"), "/none")
        self.assertIn("Extron", v.lookup("00:05:a6:01:02:03")[0]); self.assertEqual(v.lookup("DA-11-22-33-44-55")[0], vendors.RANDOM)
        self.assertEqual(v.lookup("00-12-5F-0C-00-01", [{"prefix": "00125F", "vendor": "Crestron", "type": "AirMedia"}]), ("Crestron", "AirMedia"))
        small = next(p for p in v.table if len(p) == 9); self.assertNotIn("IEEE Reg", v.lookup(small + "000")[0])
    def test_update(self):
        class H(http.server.BaseHTTPRequestHandler):
            broken = False
            def log_message(*a): pass
            def do_GET(self):
                size = int(self.path[1:]); rows = "Registry,Assignment,Organization Name,Organization Address\r\n" + "".join('X,%0*X,"Co %d, Inc",a\r\n' % (size, i, i) for i in range(5 if H.broken and size == 9 else 31000))
                self.send_response(200); self.end_headers(); self.wfile.write(rows.encode())
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        old = vendors.SOURCES; vendors.SOURCES = tuple((a, "http://127.0.0.1:%d/%d" % (srv.server_port, s), s, m) for a, _, s, m in old)
        try:
            path = os.path.join(tempfile.mkdtemp(), "v.tsv"); v = vendors.Vendors(os.path.join(DEF, "vendors.tsv"), path)
            H.broken = True; before = v.info()
            with self.assertRaises(vendors.UpdateError): v.preview()
            self.assertEqual(v.info(), before); self.assertFalse(os.path.exists(path))
            H.broken = False; own = [{"prefix": "0005A7", "vendor": "Mine", "type": ""}]
            p = v.preview(["00-05-A6-01-02-03", "00-05-A7-01-02-03"], own); self.assertEqual(v.info(), before); self.assertFalse(os.path.exists(path))
            self.assertEqual(p["count"], 93000); self.assertEqual(len(p["added"]) - len(p["removed"]), 93000 - before["count"]); self.assertTrue(p["renamed"])
            self.assertEqual([d[0] for d in p["devices"]], ["00-05-A6-01-02-03"]); self.assertEqual(p["overridden"][0][3], "Mine")
            self.assertEqual(v.changes_csv(p["token"]).count(b"\r\n"), 1 + len(p["added"]) + len(p["removed"]) + len(p["renamed"]))
            with self.assertRaises(vendors.UpdateError): v.apply("wrong")
            self.assertTrue(v.apply(p["token"])["canUndo"]); self.assertEqual(len(v.table), 93000); self.assertEqual(vendors.Vendors(os.path.join(DEF, "vendors.tsv"), path).source, "downloaded")
            with self.assertRaises(vendors.UpdateError): v.apply(p["token"])
            back = v.undo(); self.assertEqual((back["count"], back["canUndo"]), (before["count"], False)); self.assertIn("Extron", v.lookup("00:05:a6:01:02:03")[0])
            v.preview(); v.cancel(); self.assertEqual(v.info()["count"], before["count"])
        finally: vendors.SOURCES = old; srv.shutdown()

    def test_certificate(self):
        """Only a certificate Python can't confirm goes to Windows, and Windows has the last word."""
        import ssl, urllib.error
        rows = ("Assignment,Organization Name\n" + "".join('%06X,Co %d\n' % (i, i) for i in range(10))).encode(); fetch = lambda: vendors.Vendors._fetch("MA-L", "https://x/y", 6, 10)
        bad = urllib.error.URLError(ssl.SSLCertVerificationError(1, "self-signed certificate")); web = vendors.winhttp; fake = mock.Mock(wraps=os); fake.name = "nt"
        with mock.patch.object(web, "os", fake), mock.patch("urllib.request.urlopen", side_effect=bad), mock.patch.object(vendors.winhttp, "get") as get:
            get.return_value = rows; self.assertEqual(len(fetch()), 10)
            get.side_effect = vendors.winhttp.NotTrusted("x"); self.assertRaisesRegex(vendors.UpdateError, "real IEEE website", fetch)
            get.side_effect = OSError("Windows network error 1"); self.assertRaisesRegex(vendors.UpdateError, "Could not reach", fetch)
            get.reset_mock()
            with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("no network")): self.assertRaisesRegex(vendors.UpdateError, "no network", fetch)
            get.assert_not_called()

class Rules(unittest.TestCase):
    def test_types(self):
        t = lambda user=(), **k: CLS.device_type(host("1.1.1.1", **k), user)[0]
        self.assertEqual(t(vendor="Netgear", ports=[80, 5000]), "Network equipment"); self.assertEqual(t(ports=[5000]), "Unknown")
        self.assertEqual(t(vendor="SHURE INCORPORATED"), "Shure audio equipment"); self.assertEqual(t(hostname="EBE20F89"), "Epson projector")
        self.assertEqual(t(user=[{"field": "vendor", "contains": "shure", "type": "Mic"}], vendor="SHURE"), "Mic")
        self.assertIn("computer", t(vendor="LCFC(Hefei) Electronics Technology co., ltd"))

class BuiltIn(unittest.TestCase):
    def test_listing(self):
        raw = json.load(open(os.path.join(DEF, "device_rules.json"), encoding="utf-8"))["rules"]; rows = CLS.listing()
        self.assertEqual(len({r["id"] for r in rows}), len(rows)); self.assertEqual(len(rows), len(raw) + 12)
        for r in raw:
            for w in r["words"]: self.assertRegex(w + " x", re.compile(r["match"], re.I) if not r["match"].endswith("$") or w[:5] == "Epson" else ".")
    def test_maker_and_profile(self):
        t = lambda profile="", **k: CLS.device_type(host("1.1.1.1", **k), (), {}, profile)[0]
        self.assertEqual(t(vendor="Seiko Epson Corporation", hostname="CC-D1-PROJ"), "Epson projector"); self.assertEqual(t(hostname="CC-D1-PROJ"), "Unknown")
        self.assertEqual(t(vendor="Extron Electronics", hostname="CC-D1-SW6"), "Extron AV switcher"); self.assertEqual(t(vendor="NETGEAR", hostname="CC-D1-SW6"), "Network equipment")
        cr = dict(vendor="CRESTRON ELECTRONICS, INC."); self.assertEqual(t("general", hostname="ROOM-TP1-2", **cr), "Crestron AV equipment")
        self.assertEqual(t("example-campus", hostname="ROOM-SW1-2", **cr), "Crestron AV equipment")
        self.assertEqual([t(hostname=x, **cr) for x in ("DMTX-A1-6", "DMCSCL-A2-6", "G1-DGE100")], ["Crestron transmitter", "Crestron receiver", "Crestron graphics engine"])
    def test_answers(self):
        t = lambda v="", **k: CLS.device_type(host("1.1.1.1", vendor=v, **k))[0]; hp, ep = "HP Inc.", "Seiko Epson Corporation"
        self.assertEqual([t(hp, ports=[9100]), t(hp, services="_ipp._tcp"), t("Hewlett Packard", ports=[9100, 445]), t(ep, ports=[9100]), t(ep, services="_ipp._tcp", ports=[80])], ["Printer"] * 5)
        self.assertEqual([t(hp), t(hp, services="_ipp._tcp", ports=[445]), t(hp, services="_ipp._tcp", ports=[22]), t("Dell Inc.", ports=[9100])], ["PC or meeting-room computer"] * 4)
        self.assertEqual([t(ep, pjlink=True), t(maker="EPSON", pjlink=True), t(ep, pjlink=True, ports=[9100])], ["Epson projector"] * 3); self.assertEqual(t(ep), "Epson projector or printer")
        self.assertEqual({t(v, pjlink=True) for v in ("Panasonic Connect Co., Ltd.", "Sharp Corporation", "NEC Platforms, Ltd.", "Sony Corporation")} | {t(maker="NEC", pjlink=True)}, {"Projector or display"})
        self.assertEqual([t("Sharp Corporation"), t("Samsung Electronics Co.,Ltd", pjlink=True), t("Crestron Electronics, Inc.", pjlink=True)], ["Display or consumer device"] * 2 + ["Crestron AV equipment"])
    def test_makers(self):
        t = lambda v, **k: CLS.device_type(host("1.1.1.1", vendor=v, **k))[0]
        for v, w in (("Motorola Mobility LLC, a Lenovo Company", "Phone"), ("SMART Technologies, Inc.", "Display"), ("FRONTIER SMART TECHNOLOGIES LTD", "Unknown"), ("Sony Interactive Entertainment Inc.", "PlayStation"),
                     ("Sony Corporation", "Sony TV"), ("eero inc.", "Eero"), ("D-Link International", "Network"), ("ADLINK TECHNOLOGY, INC.", "Unknown"), ("YAMAHA MOTOR CO.,LTD", "Unknown"), ("Intel Corporation", "PC"), ("PLANTRONICS, INC.", "Conferencing")):
            self.assertTrue(t(v).startswith(w), (v, t(v)))
        self.assertIn("chip maker", t("AzureWave Technology Inc.", ports=[80])); self.assertEqual(t("AzureWave Technology Inc.", ports=[9100]), "Printer")
        self.assertIn("Cast", t("AzureWave Technology Inc.", services="_googlecast._tcp"))
    def test_names(self):
        t = lambda names, user=(), **k: CLS.device_type(host("1.1.1.1", **k), user, names)[0]
        self.assertEqual(t({"crestron-av-equipment": "Crestron box"}, vendor="Crestron Electronics"), "Crestron box")
        self.assertIn("AirMedia", t({"crestron-av-equipment": "Crestron box"}, vendor="Crestron Electronics", title="AirMedia"))
        self.assertEqual(t({"printer": "P"}, ports=[9100]), "Printer"); self.assertEqual(t({"printer-port": "Q"}, ports=[9100]), "Q")
        self.assertEqual(t({"crestron-av-equipment": "x"}, [{"field": "any", "contains": "crestron", "type": "Mine"}], vendor="Crestron"), "Mine")

class Announce(unittest.TestCase):
    def serve(self, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); self.addCleanup(s.close)
        def run():
            q, who = s.recvfrom(9000); s.sendto(reply(q), who)
        threading.Thread(target=run, daemon=True).start(); return s.getsockname()[1]
    def test_bonjour(self):
        enc = lambda name: b"".join(bytes([len(p.encode())]) + p.encode() for p in name) + b"\0"
        rr = lambda owner, kind, body: enc(owner) + struct.pack(">HHIH", kind, 1, 9, len(body)) + body
        cast = ["_googlecast", "_tcp", "local"]; txt = b"\x05id=ab" + bytes([17]) + b"fn=Living Room TV" + bytes([18]) + b"md=Google Nest Hub"
        body = rr("1.0.0.127.in-addr.arpa".split("."), 12, enc(["tv", "local"])) + rr(cast, 12, enc(["Chromecast-ab"] + cast)) + rr(["Chromecast-ab"] + cast, 16, txt)
        got = fingerprint.announced("127.0.0.1", .4, self.serve(lambda q: struct.pack(">HHHHHH", 0x5053, 0x8400, 0, 3, 0, 0) + body))
        self.assertEqual(got, {"host": "tv.local", "name": "Living Room TV", "services": "_googlecast._tcp.", "model": "Google Nest Hub", "firmware": "", "serial": ""})
        for junk in (b"", b"\xff" * 40, struct.pack(">HHHHHH", 0, 0, 0, 1, 0, 0) + b"\xc0\x0c"):
            self.assertEqual(fingerprint.announced("127.0.0.1", .2, self.serve(lambda q: junk))["name"], "")
        self.assertIn("Google Cast", CLS.device_type(host("1.1.1.1", **{"services": got["services"]}))[0])
    def test_tplink(self):
        scramble, ask = fingerprint._tplink_scramble, lambda old, new=None, t=.6: {k: v for k, v in fingerprint.tplink("127.0.0.1", t, (self.serve(old), self.serve(new) if new else 9)).items() if k not in ("how", "firmware")}
        def old(q):
            self.assertEqual(json.loads(scramble(q, True)), {"system": {"get_sysinfo": {}}})
            return scramble(json.dumps({"system": {"get_sysinfo": {"alias": "Porch Light", "model": "HS200(US)", "latitude_i": 407000, "longitude_i": -740000}}}).encode())
        self.assertEqual(ask(old), {"name": "Porch Light", "model": "HS200"})
        info = lambda v: fingerprint._tplink_answer(scramble(json.dumps({"system": {"get_sysinfo": {"alias": "Den", "model": "HS200(US)", "sw_ver": v}}}).encode()), True)
        self.assertEqual([info(v) for v in ("1.1.5 Build 210422 Rel.082129", "1.0.21", "", None, 5, "Build 7")], [("Den", "HS200", v) for v in ("1.1.5", "1.0.21", "", "", "", "")])
        def new(q):
            size, crc = struct.unpack(">H", q[4:6])[0], struct.unpack(">I", q[12:16])[0]; self.assertEqual((size, q[:4]), (len(q) - 16, b"\2\0\0\1"))
            self.assertEqual(crc, zlib.crc32(q[:12] + bytes.fromhex("5A6B7C8D") + q[16:])); self.assertIn("BEGIN PUBLIC KEY", json.loads(q[16:])["params"]["rsa_key"])
            return b"x" * 16 + json.dumps({"error_code": 0, "result": {"device_model": "KS225(US)", "device_type": "SMART.KASASWITCH", "mac": "x"}}).encode()
        self.assertEqual(ask(lambda q: b"junk", new), {"name": "", "model": "KS225"}); self.assertEqual(ask(old, new), {"name": "Porch Light", "model": "HS200"} )
        for junk in (b"", b"\xff" * 50, scramble(b"[]"), scramble(b'{"system": 5}'), scramble(b'{"system":{"get_sysinfo":{"alias":[1],"model":null}}}')): self.assertEqual(ask(lambda q: junk)["model"], "")
        t = lambda **k: CLS.device_type(host("1.1.1.1", **k))[0]
        for m, want in {"HS200": "Kasa smart switch", "KS220M": "Kasa smart switch", "HS103": "Kasa smart plug", "KP303": "Kasa smart power strip or double outlet", "P110M": "Tapo smart plug", "S505D": "Tapo smart switch",
                        "C210": "Tapo camera or doorbell", "KL430": "Kasa smart light"}.items():
            self.assertEqual(t(vendor="TP-Link Systems Inc.", model=m), want); self.assertEqual(t(vendor="TP-LINK TECHNOLOGIES CO.,LTD.", hostname=m + ".lan"), want)
        self.assertEqual(t(vendor="TP-Link Systems Inc.", hostname="Archer_C1200"), "Network equipment"); self.assertEqual(t(vendor="TP-Link Systems Inc."), "Network equipment"); self.assertNotIn("Tapo", t(vendor="Dell Inc.", hostname="C200"))
    def test_silent(self):
        """Devices that ignore the direct questions: Kasa over TCP, the network-wide question, and Kasa's own web server."""
        scramble = fingerprint._tplink_scramble
        def device(sock):
            c, _ = sock.accept(); c.recv(999); body = scramble(b'{"system":{"get_sysinfo":{"alias":"Den","model":"HS210(US)"}}}'); c.sendall(struct.pack(">I", len(body)) + body); c.close()
        sock = socket.create_server(("127.0.0.1", 0)); self.addCleanup(sock.close); threading.Thread(target=device, args=(sock,), daemon=True).start()
        self.assertEqual(fingerprint._tplink_tcp("127.0.0.1", sock.getsockname()[1], 1), ("Den", "HS210", "", "on port %d" % sock.getsockname()[1]))
        self.assertIn("smart home", CLS.device_type(host("1.1.1.1", vendor="TP-Link Systems Inc.", server="SHIP 2.0"))[0]); self.assertEqual(CLS.device_type(host("1.1.1.1", vendor="TP-Link Systems Inc.", server="nginx"))[0], "Network equipment")
        for m, cert, want in (("BE63", "CN=tplinkdeco.net", "Network"), ("X50-Outdoor", "", "Network"), ("", "CN=tplinkdeco.net", "Network"), ("Archer AX55", "", "Network"), ("EAP670", "", "TP-Link access point"), ("ZZ900", "", "Kasa or Tapo"), ("", "", "Kasa or Tapo"), ("KS240", "", "Kasa smart switch")):
            self.assertIn(want, CLS.device_type(host("1.1.1.1", vendor="TP-Link Systems Inc", smartHome=True, model=m, cert=cert, ports=[80, 443]))[0], m)
        nic, asked, real = {"ip": "10.1.0.9", "first": n.ip_int("10.1.0.0"), "last": n.ip_int("10.1.0.255")}, [], fingerprint.shout; self.addCleanup(setattr, fingerprint, "shout", real)
        fingerprint.shout = lambda nic, kind, s: asked.append(kind) or {"10.1.0.5": {"model": "HS200"}}
        for skip, want in (("", {"model": "HS200"}), ("10.1.0.77", {}), ("10.2.0.0/24", {"model": "HS200"})):
            scan = scanner.Scan({"range": "10.1.0.5", "skip": skip}, {}, lambda h: h); scan._nic_for = lambda v: nic
            self.assertEqual([scan._shout("tplink", "10.1.0.5"), scan._shout("tplink", "10.1.0.5")], [want, want], skip)
        self.assertEqual(asked, ["tplink"] * 2)
    def test_roku(self):
        body = [b""]
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path == "/query/device-info" else 404); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        for body[0], want in ((b"<device-info><serial-number>X1</serial-number><model-name>Roku Express 4K+</model-name>\n<model-number>3941X2</model-number><software-version>16.0.4</software-version><user-device-name>Bob &amp; Ann</user-device-name></device-info>", {"name": "Bob & Ann", "model": "Roku Express 4K+ (3941X2)", "firmware": "16.0.4", "serial": "X1", "tv": False}),
                              (b"<model-number>4200X</model-number><is-tv>true</is-tv><user-device-name/>", {"name": "", "model": "4200X", "firmware": "", "serial": "", "tv": True}), (b"\xff<a>", {"name": "", "model": "", "firmware": "", "serial": "", "tv": False})):
            self.assertEqual(fingerprint.roku("127.0.0.1", 1, web.server_port), want)
        self.assertEqual(fingerprint.roku("127.0.0.1", .5, 9), {"name": "", "model": "", "firmware": "", "serial": "", "tv": False})
    def test_printer(self):
        """Only the serial number and firmware are read from an IPP answer, and nothing from a damaged one or a placeholder."""
        field = lambda tag, name, value: struct.pack(">BH", tag, len(name)) + name + struct.pack(">H", len(value)) + value; body, asked = [b""], []
        answer = lambda device, firmware=b"7.1.2.5-202601": struct.pack(">BBHI", 2, 0, 0, 1) + b"\x01" + field(0x47, b"attributes-charset", b"utf-8") + b"\x04" + field(0x41, b"printer-device-id", device) + field(0x41, b"printer-firmware-string-version", firmware) + b"\x03"
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_POST(self): asked.append((self.path, self.rfile.read(int(self.headers["Content-Length"])))); self.send_response(200); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        for body[0], want in ((answer(b"MFG:HP;MDL:HP LaserJet;SN:ABC123;"), ("ABC123", "7.1.2.5")), (answer(b"MFG:X;SN:0000000000;", b""), ("", "")), (answer(b"MFG:X;SERN: Q7 ;"), ("Q7", "7.1.2.5")), (answer(b"nothing"), ("", "7.1.2.5")), (answer(b"SN:ABC123;")[:60], ("", "")), (b"", ("", "")), (b"<html>", ("", "")), (os.urandom(300), None)):
            got = fingerprint.printer("127.0.0.1", 1, web.server_port)
            if want: self.assertEqual((got["serial"], got["firmware"]), want)
        self.assertEqual(asked[0][0], "/ipp/print"); self.assertEqual(asked[0][1][:4], b"\x02\0\0\x0b"); self.assertIn(b"printer-device-id", asked[0][1]); self.assertEqual(fingerprint.printer("127.0.0.1", .5, 9), {"serial": "", "firmware": ""})
    def test_airplay_details(self):
        """The serial number and firmware in an AirPlay announcement, but no placeholder or made-up ID. A Samsung TV has another page with it."""
        enc = lambda name: b"".join(bytes([len(p)]) + p.encode() for p in name) + b"\0"; rr = lambda owner, kind, b: enc(owner) + struct.pack(">HHIH", kind, 1, 9, len(b)) + b; air = ["_airplay", "_tcp", "local"]
        def say(*items):
            txt = b"".join(bytes([len(i)]) + i for i in items); body = rr(air, 12, enc(["Den"] + air)) + rr(["Den"] + air, 16, txt)
            got = fingerprint.announced("127.0.0.1", .4, self.serve(lambda q: struct.pack(">HHHHHH", 0x5053, 0x8400, 0, 2, 0, 0) + body)); self.assertEqual(got["name"], "Den"); return got["serial"], got["firmware"]
        self.assertEqual(say(b"model=X1", b"serialNumber=0ABC3TEST00001X", b"fv=p20.T-ABC-2310.0"), ("0ABC3TEST00001X", "T-ABC-2310.0"))
        self.assertEqual([say(b"serialNumber=" + v)[0] for v in (b"0000000000", b"", b"12345678-1234-1234-1234-123456789abc", b"\xff\xfe")][:3], ["", "", ""]); self.assertEqual(say(b"flags"), ("", ""))
        body = [b""]
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path == "/dmr" else 404); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        for body[0], want in ((b"<device><serialNumber>0ABC3TEST00001X</serialNumber></device>", "0ABC3TEST00001X"), (b"<serialNumber></serialNumber>", ""), (b"\xff", "")): self.assertEqual(fingerprint.samsung_serial("127.0.0.1", 1, web.server_port), want)
        self.assertEqual(fingerprint.samsung_serial("127.0.0.1", .5, 9), "")
    def test_google_details(self):
        body = [b""]
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path.startswith("/setup/eureka_info?") and "build_info" in self.path else 404); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        full = lambda build: json.dumps({"name": "Den", "device_info": {"model_name": "Google Nest Mini", "mac_address": "x"}, "build_info": build}).encode()
        for body[0], want in ((full({"cast_build_revision": "1.68.cast_20260101_1000_RC1.1"}), ("Den", "Google Nest Mini", "1.68")), (full(None), ("Den", "Google Nest Mini", "")), (full({"cast_build_revision": 5}), ("Den", "Google Nest Mini", "")), (full([1]), ("", "", "")), (b"[]", ("", "", "")), (b"<html>", ("", "", ""))):
            self.assertEqual(tuple(fingerprint.google_device("127.0.0.1", 1, ((web.server_port, False),)).values()), want)
    def test_vizio(self):
        """Only the model, firmware and serial number are read. An answer of another shape gives nothing."""
        body = [b""]
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path == "/state/device/deviceinfo" else 404); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        plain = lambda ip, port, timeout, context: http.client.HTTPConnection(ip, port, timeout=timeout)
        whole = {"ITEMS": [{"VALUE": {"CAST_NAME": "Den", "MODEL_NAME": "X55-A1", "SYSTEM_INFO": {"SERIAL_NUMBER": "S1", "MODEL_NAME": "X55-A1", "VERSION": "2.6.5.0-1"}}}]}
        with mock.patch.object(fingerprint.http.client, "HTTPSConnection", plain):
            for body[0], want in ((json.dumps(whole).encode(), ("X55-A1", "2.6.5.0-1", "S1")), (b'{"ITEMS": [{"VALUE": {"MODEL_NAME": "X55-A1"}}]}', ("X55-A1", "", "")), *((junk, ("", "", "")) for junk in (b'{"ITEMS": [{"VALUE": 5}]}', b'{"ITEMS": 5}', b"[]", b"<html>"))):
                self.assertEqual(fingerprint.vizio("127.0.0.1", 1, web.server_port), {"name": "", "model": want[0], "firmware": want[1], "serial": want[2]})
        self.assertEqual(fingerprint.vizio("127.0.0.1", .5, 9)["model"], "")
    def test_samsung_and_printers(self):
        body = [b""]
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path == "/api/v2/" else 404); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        for body[0], want in ((b'{"device": {"modelName": "UE43LS003", "name": "[TV] Den", "wifiMac": "aa"}, "id": "x"}', {"name": "Den", "model": "UE43LS003"}), (b"[1]", {"name": "", "model": ""}), (b'{"device": 5}', {"name": "", "model": ""}), (b"<html>", {"name": "", "model": ""})):
            self.assertEqual(fingerprint.samsung("127.0.0.1", 1, web.server_port), want)
        m = lambda name, ports=(9100,), services="": rules.model_from(dict(announced=name, ports=ports, services=services))
        self.assertEqual(m("HP Color LaserJet Pro MFP 3301 [0A0B0C]"), "HP Color LaserJet Pro MFP 3301"); self.assertEqual(m("Brother HL-L2350DW series", (), "_ipp._tcp."), "Brother HL-L2350DW series")
        self.assertEqual([m("Front office printer 2"), m("HP Laptop 15", (445,)), m("")], ["", "", ""])
        enc = lambda name: b"".join(bytes([len(p)]) + p.encode() for p in name) + b"\0"; rr = lambda owner, kind, b: enc(owner) + struct.pack(">HHIH", kind, 1, 9, len(b)) + b; ipp = ["_ipp", "_tcp", "local"]
        got = fingerprint.announced("127.0.0.1", .4, self.serve(lambda q: struct.pack(">HHHHHH", 0x5053, 0x8400, 0, 2, 0, 0) + rr(ipp, 12, enc(["Office"] + ipp)) + rr(["Office"] + ipp, 16, b"\x09txtvers=1\x0ety=EPSON ET-27")))
        self.assertEqual((got["name"], got["model"]), ("Office", "EPSON ET-27"))
        t = lambda **k: CLS.device_type(host("1.1.1.1", vendor="Ubiquiti Inc", ports=[80, 443], **k))[0]
        self.assertEqual([t(title="UniFi Protect"), t(cert="OU=devint, CN=camera.ubnt.dev"), t(title="UniFi OS"), t(cert="CN=unifi.local"), t()], ["UniFi Protect camera"] * 2 + ["UniFi console"] * 2 + ["Network equipment"])
    def test_ubiquiti(self):
        """Only the model is read from an answer, and nothing from one that is damaged, empty or just the question."""
        field = lambda kind, text: struct.pack(">BH", kind, len(text)) + text; answer = lambda *f, v=1, c=0: struct.pack(">BBH", v, c, len(b"".join(f))) + b"".join(f); read = lambda data: fingerprint._ubiquiti_answer(data).get("model", "")
        camera = answer(field(1, b"\0\x14\x22\x0a\x0a\x01"), field(3, b"UVC.S5L.v5.6.27.67.a1b2c3d.250101.1200"), field(0x0B, b"Porch"), field(0x0C, b"UVC G5 Turret Ultra"), field(0x10, b"\xa5\x9c"))
        self.assertEqual([read(x) for x in (camera, answer(field(0x0C, b"UNVRINS")), answer(field(0x0C, b"N5N"), field(0x14, b"NanoStation M5\0")), answer(field(0x15, b"UCK-v2"), v=2, c=6), answer(field(0x0C, b"NEW1")))], ["UVC G5 Turret Ultra", "UniFi NVR Instant", "NanoStation M5", "UCK-v2", "NEW1"])
        self.assertEqual({read(x) for x in (b"", b"\x01", *fingerprint.UBIQUITI_QUESTIONS, camera[:-1], b"\x09" + camera[1:], answer(field(0x0B, b"Porch")), answer(b"\x0c\0\x50UVC"), answer(field(0x0C, b"")), b"<html>")}, {""}); [read(os.urandom(i % 90)) for i in range(3000)]
        sent = []; heard = [(camera, ("10.1.0.5", 10001)), (fingerprint.UBIQUITI_QUESTIONS[0], ("10.1.0.6", 5)), (answer(field(0x0C, b"later")), ("10.1.0.5", 10001))]
        class Sock:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def sendto(self, data, to): sent.append((data, to))
            def recvfrom(self, size):
                if heard: return heard.pop(0)
                time.sleep(.02); raise TimeoutError
            def __getattr__(self, name): return lambda *a: None
        with mock.patch.object(fingerprint.socket, "socket", lambda *a: Sock()): got = fingerprint.shout({"ip": "10.1.0.9", "last": n.ip_int("10.1.0.255")}, "ubiquiti", .1)
        self.assertEqual(got, {"10.1.0.5": {"model": "UVC G5 Turret Ultra", "firmware": "5.6.27"}}); self.assertEqual(set(sent), {(q, (to, 10001)) for q in fingerprint.UBIQUITI_QUESTIONS for to in ("10.1.0.255", "255.255.255.255")})
        t = lambda **k: CLS.device_type(host("1.1.1.1", vendor="Ubiquiti Inc", ports=[80, 443], **k))[0]
        self.assertEqual([t(title="UniFi Protect", model="UVC G5 Turret Ultra"), t(title="UniFi OS", model="UniFi NVR Instant")], ["UniFi Protect camera", "UniFi console"])
        self.assertEqual([fingerprint._ubiquiti_answer(answer(field(3, v), field(0x0C, b"X")))["firmware"] for v in (b"6.1.7", b"BZ.mt7621_6.6.65+15248.240109.0928", b"XW.ar934x.v6.1.7.32555", b"1.2", b"unknown", b"")], ["6.1.7", "6.6.65", "6.1.7", "", "", ""])
        for w, models in (("UniFi Protect camera", ("UVC G5 Turret Ultra", "G4 Doorbell Pro")), ("UniFi console", ("UniFi NVR Instant", "UNVR", "UDMPRO", "UCK-G2")), ("UniFi access point", ("U6-Pro", "U7PG2", "UAP-AC-Lite", "UAL6")), ("UniFi switch", ("USW-24-PoE", "US8P60", "USMINI")), ("Network equipment", ("UXG", "NanoStation M5", "USP-Plug", ""))):
            for m in models: self.assertEqual(t(model=m), w, m)
        self.assertNotIn("UniFi", CLS.device_type(host("1.1.1.1", vendor="Samsung Electronics", model="U7 Class"))[0])
    def test_more_announcements(self):
        """What Apple, Home Assistant, ESPHome and grouped Google speakers announce. All answers here are made up."""
        enc = lambda name: b"".join(bytes([len(p)]) + p.encode() for p in name) + b"\0"; rr = lambda owner, kind, b: enc(owner) + struct.pack(">HHIH", kind, 1, 9, len(b)) + b
        def say(*found):
            body = b"".join(rr([kind, "_tcp", "local"], 12, enc([name, kind, "_tcp", "local"])) + rr([name, kind, "_tcp", "local"], 16, b"".join(bytes([len(i)]) + i for i in items)) for kind, name, *items in found)
            got = fingerprint.announced("127.0.0.1", .4, self.serve(lambda q: struct.pack(">HHHHHH", 0x5053, 0x8400, 0, 2 * len(found), 0, 0) + body)); return got["name"], got["model"], got["firmware"]
        self.assertEqual(say(("_airplay", "Den", b"model=AppleTV14,1", b"osvers=26.2", b"srcvers=900.1")), ("Den", "Apple TV 4K (3rd generation)", "26.2")); self.assertEqual(say(("_airplay", "Desk", b"model=Mac14,2")), ("Desk", "Mac14,2", ""))
        self.assertEqual(say(("_airplay", "Den", b"model=TV-9", b"osvers=1")), ("Den", "", ""))
        ha = ("_home-assistant", "Home", b"version=2026.12.1", b"base_url=http://10.1.0.5:8123"); self.assertEqual(say(("_hap", "Porch 0A0B0C"), ha), ("Home", "", "2026.12.1")); self.assertEqual(say((ha[0], "Home", b"version=0000.0.0"))[2], "")
        self.assertEqual(say(("_esphomelib", "den", b"friendly_name=Den Light", b"version=2026.11.2", b"board=esp12e")), ("Den Light", "esp12e", "2026.11.2")); self.assertEqual(say(("_esphomelib", "door", b"project_name=maker.door", b"board=esp32", b"version=2026.1.0")), ("door", "maker.door (esp32)", "2026.1.0"))
        group, own = ("_googlecast", "Google-Cast-Group-ab", b"fn=Upstairs", b"md=Google Cast Group"), ("_googlecast", "Google-Home-Mini-cd", b"fn=Den", b"md=Google Home Mini")
        self.assertEqual([say(group, own), say(own, group), say(group)], [("Den", "Google Home Mini", "")] * 2 + [("", "", "")])
        self.assertEqual([say(("_androidtvremote2", x))[0] for x in ("0a1b2c3d4e5f6a7b", "Bedroom", "Cafe")], ["", "Bedroom", "Cafe"])
    def test_brother_and_vmware(self):
        """Pages and answers here are made up. Both worked on real devices."""
        body, asked = [b""], []
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200 if self.path.startswith("/general/information.html") else 404); self.end_headers(); self.wfile.write(body[0])
            def do_POST(self): asked.append((self.path, self.rfile.read(int(self.headers["Content-Length"])))); self.send_response(200); self.end_headers(); self.wfile.write(body[0])
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown); port = web.server_port
        for body[0], want in ((b"<dl><dt>Model&#32;Name</dt><dd>Brother X</dd><dt>Serial&#32;no.</dt><dd>A1B234567890123</dd><dt>Main&#32;Firmware&#32;Version</dt><dd>1.70</dd></dl>", ("A1B234567890123", "1.70")), (b"<td>Serial No.</td><td> A1B234567890123 </td><td>Firmware Version</td><td>ZC1807</td>", ("A1B234567890123", "ZC1807")),
                              (b"<dt>Serial no.</dt><dt>Firmware Version</dt><dd>Please log in</dd>", ("", "")), (b"<html>Login</html>", ("", "")), (b"\xff<", ("", ""))):
            self.assertEqual(tuple(fingerprint.brother("127.0.0.1", 1, ((port, False),)).values()), want)
        plain = lambda ip, port, timeout, context: http.client.HTTPConnection(ip, port, timeout=timeout)
        with mock.patch.object(fingerprint.http.client, "HTTPSConnection", plain):
            for body[0], want in ((b"<x><about><name>VMware ESXi</name><fullName>y</fullName><version>8.0.3</version><build>24000001</build></about></x>", ("VMware ESXi", "8.0.3 (build 24000001)")), (b"<about><name>VMware ESXi</name></about>", ("VMware ESXi", "")), (b"<html>", ("", ""))):
                self.assertEqual(tuple(fingerprint.vmware("127.0.0.1", 1, port).values()), want)
        self.assertEqual(asked[0][0], "/sdk"); self.assertIn(b"RetrieveServiceContent", asked[0][1]); self.assertNotIn(b"Login", asked[0][1])
    def test_names_that_tell(self):
        """TP-Link and Nest use a model or serial number as their name. New device types."""
        m = lambda name, vendor="TP-Link Systems Inc.": rules.model_from(dict(hostname=name, vendor=vendor, ports=[]))
        self.assertEqual([m("tl-sg2008p.lan"), m("eap670-0a-14-22-0a-0a-01.lan"), m("EAP225-Outdoor-0A14220A0A01"), m("ER605")], ["TL-SG2008P", "EAP670", "EAP225 OUTDOOR", "ER605"]); self.assertEqual({m("office-switch"), m("eap-den"), m("hs200.lan"), m("er605", "Dell Inc."), m("")}, {""})
        nest = lambda name, vendor="Google, Inc.": rules.nest_serial(dict(hostname=name, vendor=vendor)); self.assertEqual([nest("09aa01a000000000.lan"), nest("nest-mini"), nest("09aa01a000000000", "Dell Inc.")], ["09AA01A000000000", "", ""])
        t = lambda **k: CLS.device_type(host("1.1.1.1", **k))[0]
        self.assertEqual([t(vendor="Intel Corporate", title="pfSense - Login", ports=[443]), t(vendor="VMware, Inc.", title="Home Assistant", ports=[443, 445]), t(vendor="Dell Inc.", cert="OU=VMware ESX Server Default Certificate"), t(vendor="VMware, Inc."), t(vendor="NVIDIA Corporation", ports=[445], cert="OU=Widevine"), t(vendor="NVIDIA Corporation", ports=[445])],
                         ["Firewall", "Home Assistant", "VMware server", "Virtual machine", "NVIDIA Shield streaming device", "Windows PC or file server"])
        self.assertEqual([t(hostname="samsung-washer.lan"), t(vendor="LG Innotek", hostname="LGE_RAC_open"), t(vendor="Google, Inc.", hostname="09aa01a000000000"), t(vendor="Google, Inc.")], ["Smart appliance"] * 2 + ["Nest thermostat", "Google or Nest device"])
        self.assertEqual([t(vendor="Apple, Inc.", model=m) for m in ("Apple TV 4K (3rd generation)", "AppleTV99,1", "HomePod mini", "Mac14,2", "")], ["Apple TV"] * 2 + ["HomePod"] + ["Apple device"] * 2)
        self.assertEqual([t(vendor="TCL King", rokuTv=True), t(vendor="Hisense", announced="Den Roku TV"), t(vendor="Roku, Inc", model="Roku Express 4K+")], ["Roku TV"] * 2 + ["Roku streaming device"])
        self.assertEqual([t(vendor="TP-Link Systems Inc", model="TL-SG2008P"), t(vendor="TP-Link Systems Inc", hostname="eap670.lan"), t(vendor="TP-Link Systems Inc", hostname="hs200.lan"), t(vendor="Dell Inc.", hostname="eap670")], ["TP-Link switch", "TP-Link access point", "Kasa smart switch", "PC or meeting-room computer"])
        self.assertEqual([t(vendor="Espressif Inc.", model="ratgdo.esphome (d1_mini)"), t(vendor="Espressif Inc."), t(vendor="FN-LINK TECHNOLOGY LIMITED", server="SharkNinja", ports=[80])], ["Garage door or gate opener", "Smart home or IoT device", "Shark or Ninja appliance"])
        v = vendors.Vendors(os.path.join(DEF, "vendors.tsv"), os.path.join(tempfile.mkdtemp(), "v.tsv")); self.assertEqual(v.lookup("00-00-00-00-00-01")[0], "Unknown"); self.assertIn("XEROX", v.lookup("00-00-00-0A-0B-0C")[0].upper())
    def test_upnp(self):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(*a): pass
            def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"<root><device><friendlyName>Bob &amp; Ann</friendlyName><manufacturer>Roku</manufacturer><modelName>Ultra</modelName></device></root>")
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.shutdown)
        ask = lambda ip: fingerprint.upnp("127.0.0.1", 1, self.serve(lambda q: ("HTTP/1.1 200 OK\r\nLOCATION: http://%s:%d/d.xml\r\n\r\n" % (ip, web.server_port)).encode()))
        self.assertEqual(ask("127.0.0.1"), {"name": "Bob & Ann", "maker": "Roku", "model": "Ultra"}); self.assertEqual(ask("10.9.9.9")["name"], "")
    def test_home(self):
        t = lambda v: CLS.device_type(host("1.1.1.1", vendor=v))[0]
        for v, w in (("Google, Inc.", "Google"), ("Nintendo Co.,Ltd", "Nintendo"), ("ecobee inc", "Ecobee"), ("Espressif Inc.", "IoT"), ("Wyze Labs Inc", "Wyze"), ("Amazon Technologies Inc.", "Amazon"), ("Tuya Smart Inc.", "Smart home")): self.assertIn(w, t(v))

class Campus(unittest.TestCase):
    def test_real_vendor_names(self):
        names = set(vendors.read_list(os.path.join(DEF, "vendors.tsv"))[1].values())
        for v, w in (("Grandstream Networks, Inc.", "phone"), ("YEALINK(XIAMEN) NETWORK TECHNOLOGY CO.,LTD.", "phone"), ("Polycom", "phone"), ("Avaya Inc", "Avaya"),
                     ("CYBERDATA CORPORATION", "Intercom"), ("HID Corporation", "Door"), ("Trane", "Heating"), ("SIEMENS BUILDING", "Heating"), ("Johnson Controls, Inc.", "Heating"),
                     ("Honeywell Life Safety", "Fire"), ("Honeywell", "Building"), ("The Sapling Company", "Clock"), ("Primex Wireless", "Clock"), ("Verifone, Inc.", "Payment"), ("UKG", "time clock"),
                     ("Zebra Technologies Inc.", "Zebra"), ("Datalogic ADC, Inc.", "Barcode"), ("Tripp Lite", "UPS"), ("APC by Schneider Electric", "UPS"), ("Kone OYj", "Elevator"), ("Verkada Inc", "Camera"),
                     ("Bosch Security Systems, Inc.", "Security"), ("Super Micro Computer, Inc.", "Server"), ("Ruckus Wireless", "Network"), ("Palo Alto Networks", "Network"), ("Cisco Systems, Inc", "Network"),
                     ("Extron Electronics", "Extron"), ("Seiko Epson Corporation", "Epson"), ("Lutron Electronics Co., Inc.", "Lighting"), ("Neatframe AS", "Conferencing"), ("Neat Electronics", "Unknown")):
            self.assertIn(v, names); self.assertIn(w, CLS.device_type(host("1.1.1.1", vendor=v))[0], v)
        self.assertEqual(CLS.device_type(host("1.1.1.1", vendor="Cisco Systems, Inc", hostname="SEP00112233AABB.x.edu"))[0], "Cisco desk phone")

class Compare(unittest.TestCase):
    def test_all(self):
        A, B, C, D = ("00-05-A6-00-00-0%d" % i for i in range(1, 5))
        b = book([("10.40.32.1", A, "H1", "Extron", "M", "T", "S1", "R1", None), ("10.40.32.2", None, None, "Epson", "L520U", "Projector", None, "R2", None),
                  ("10.40.32.3", B, "H3", "Extron", "M", "T", "S1", "R", None), ("10.40.32.4", None, None, None, None, None, None, "R4", None),
                  ("10.40.32.5", None, "TLP", "Extron", None, "Touchpanel", None, "R", "reserved - not yet set"), ("10.40.32.6", None, None, None, None, "Power", None, "R", "future upgrade"),
                  ("10.40.32.7", D, None, "Extron", None, None, None, None, None), ("10.40.32.8", None, None, "Samsung", None, None, None, None, None),
                  ("10.40.32.9", "00-10-7F-00-00-09", None, "Crestron", None, None, None, None, None), ("10.40.99.1", "00-10-7F-00-00-10", None, "Crestron", None, None, None, None, None),
                  ("10.40.32.11", None, None, "Samsung", None, None, None, None, None)])
        r = compare.with_list(rec([host("10.40.32.1", A), host("10.40.32.2", "9C-AE-D3-00-00-01", vendor="Seiko Epson Corporation"), host("10.40.32.30", B), host("10.40.32.4", "00-00-01-00-00-01"),
              host("10.40.32.5", C, vendor="Extron Electronics"), host("10.40.32.9", "00-10-7F-00-00-AA"), host("10.40.32.40", "00-00-01-00-00-02"), host("10.40.32.11", C.replace("03", "33"), vendor="Extron Electronics")]), b, CLS)
        got = {i["ip"]: i["status"] for i in r["items"]}
        self.assertEqual(got, {"10.40.32.1": "ok", "10.40.32.2": "fill", "10.40.32.30": "moved", "10.40.32.4": "open", "10.40.32.5": "online", "10.40.32.6": "reserved",
                               "10.40.32.7": "notseen", "10.40.32.8": "unconfirmed", "10.40.32.9": "different", "10.40.32.40": "new", "10.40.32.11": "different"})
        self.assertTrue(any("S1" in p for p in b["problems"]))
        x = load_workbook(io.BytesIO(export.compare_xlsx(r, lambda h: compare.found_values(h, CLS))))
        self.assertIn(("Sheet", 3, "10.40.32.2", "R2", "MAC address", "9C-AE-D3-00-00-01"), list(x["Missing details"].values))
        part = compare.with_list(rec([], state="cancelled"), b, CLS); self.assertEqual(part["items"], [])
    def test_previous(self):
        old = rec([host("1.1.1.1", "00-00-01-00-00-01"), host("1.1.1.2", "00-00-01-00-00-02"), host("1.1.1.3")], id="a")
        p = compare.with_previous(rec([host("1.1.1.1", "00-00-01-00-00-01"), host("1.1.1.9", "00-00-01-00-00-02"), host("1.1.1.4")], rng="1.1.1.0/24"), old)
        self.assertEqual(p["changes"], {"1.1.1.9": "Previously at 1.1.1.2", "1.1.1.4": "Not in last scan"}); self.assertEqual([h["ip"] for h in p["gone"]], ["1.1.1.3"]); self.assertEqual(p["same"], {"1.1.1.1": "No change"})
        p = compare.with_previous(rec([host("1.1.1.1"), host("1.1.1.3"), host("1.1.1.2", "00-00-01-00-00-07")], rng="1.1.1.0/24"), old); self.assertEqual((p["same"], p["changes"]), ({"1.1.1.1": "Same IP", "1.1.1.3": "Same IP"}, {"1.1.1.2": "Different device at this IP"}))
    def test_never_seen(self):
        old, t = rec([host("1.1.1.2", "00-00-01-00-00-02")], id="a"), "2026-12-21T10:00:00"
        r = rec([host("1.1.1.4", firstSeen=t), host("1.1.1.5", firstSeen="2026-12-01T10:00:00"), host("1.1.1.2", "00-00-01-00-00-07", firstSeen=t), host("1.1.1.6", firstSeen="2026-12-22T09:00:00", checked="2026-12-22T09:00:00"), host("1.1.1.7", firstSeen="2026-12-23T09:00:00")], rng="1.1.1.0/24")
        self.assertEqual(compare.with_previous(r, old)["changes"], {"1.1.1.4": "New device", "1.1.1.5": "Returned", "1.1.1.2": "New device at this IP", "1.1.1.6": "New device", "1.1.1.7": "Not in last scan"})
    def test_formula_safe(self):
        r = rec([host("1.1.1.1", title="=cmd|' /C calc'!A0", hostname="a\x07b")])
        cell = [c for c in load_workbook(io.BytesIO(export.scan_xlsx(r)))["Devices"][2] if c.value and "cmd" in str(c.value)][0]
        self.assertEqual(cell.data_type, "s"); self.assertIn("'=cmd", export.scan_csv(r).decode("utf-8-sig"))
    def test_note_lines(self):
        r = rec([host("1.1.1.1", note="Line one\nLine two")])
        cell = [c for c in load_workbook(io.BytesIO(export.scan_xlsx(r)))["Devices"][2] if "Line" in str(c.value)][0]
        self.assertEqual((cell.value, cell.alignment.wrap_text), ("Line one\nLine two", True)); self.assertIn("Line one\nLine two", export.scan_csv(r).decode("utf-8-sig"))
    def test_bad_book(self):
        for data in (b"nope", b"PK\x03\x04junk"):
            with self.assertRaises(workbook.WorkbookError): workbook.read(data, "x")

class Proxy(unittest.TestCase):
    def test_proxy_arp(self):
        s = scanner.Scan({"range": "10.0.0.1-9"}, {}, lambda h: h)
        for i in range(1, 8): s._put(host("10.0.0.%d" % i, "00-00-01-00-00-01", foundBy="ARP"))
        s._put(host("10.0.0.9", "00-00-01-00-00-02", foundBy="ARP")); s._drop_proxy_answers()
        self.assertEqual(list(s.hosts), ["10.0.0.9"]); self.assertEqual(len(s.notes), 1)

class Stall(unittest.TestCase):
    def test_stuck_worker(self):
        conf = dict(json.load(open(os.path.join(DEF, "settings.json"))), pingTimeout=100, pingAttempts=1, workers=4, portList=[])
        old, scanner.STALL_SECONDS = scanner.STALL_SECONDS, 1; hang = threading.Event()
        s = scanner.Scan({"range": "10.0.0.1-9"}, conf, lambda h: h)
        s._discover = lambda v, stage: hang.wait(30) and None
        try: s.thread.start(); s.thread.join(8); self.assertFalse(s.thread.is_alive()); self.assertEqual(s.state, "error"); self.assertIn("kept", s.error)
        finally: scanner.STALL_SECONDS = old; hang.set()

class Known(unittest.TestCase):
    M = "00-05-A6-01-02-03"
    def test_store(self):
        path = os.path.join(tempfile.mkdtemp(), "devices.json"); key = "mac:0005A6010203"
        old = [rec([host("10.0.0.5", self.M), host("10.0.0.9")], started="2026-12-01T10:00:00", profileKey="a"), rec([host("10.0.0.6", self.M)], started="2026-12-05T10:00:00", profileKey="a")]
        d = devices.Devices(path, iter(old)); self.assertEqual(d.last_seen(self.M, "", "a"), "2026-12-05T10:00:00"); self.assertEqual(d.last_seen("", "10.0.0.9", "a"), "2026-12-01T10:00:00")
        self.assertEqual(d.last_seen(self.M, "", "b"), "")
        d.edit(key, "  Rack  amp ", "x" * 3000); d.add(rec([host("10.9.0.6", self.M)], started="2026-12-07T10:00:00", profileKey="b"))
        d.add(rec([host("10.0.0.7", self.M)], started="2026-11-01T10:00:00", profileKey="a"))
        d = devices.Devices(path, iter(())); h = d.label(host("10.0.0.77", self.M), "a")
        self.assertEqual((h["myName"], len(h["note"]), h["firstSeen"], h["lastSeen"]), ("Rack amp", 2000, "2026-11-01T10:00:00", "2026-12-05T10:00:00"))
        self.assertEqual([k["ips"] for k in d.known("a") if k["id"] == key], [["10.0.0.6"]])
        for bad in ("", None, "mac:zz", "ip:../x:1"):
            with self.assertRaises(StoreError): d.edit(bad, "a", "")
        d.forget(key); self.assertEqual(d.known("b"), [])
        open(path, "w").write("{broken"); self.assertEqual(devices.Devices(path, iter(old)).last_seen(self.M, "", "a"), "2026-12-05T10:00:00"); self.assertTrue(os.path.exists(path + ".damaged"))

    def test_several_addresses(self):
        """Checking one address keeps the device's others. A full scan, or a move, does not."""
        d = devices.Devices(os.path.join(tempfile.mkdtemp(), "devices.json"), iter(())); ips = lambda: d.known("a")[0]["ips"]
        see = lambda day, rng, *found, **k: d.add(rec([host(ip, self.M) for ip in found], rng=rng, started="2026-12-%02dT10:00:00" % day, profileKey="a", **k))
        see(1, "10.0.0.0/24", "10.0.0.2", "10.0.0.10"); see(2, "10.0.0.10", "10.0.0.10"); self.assertEqual(ips(), ["10.0.0.2", "10.0.0.10"])
        see(3, "10.0.0.0/24", "10.0.0.10", state="cancelled"); self.assertEqual(ips(), ["10.0.0.2", "10.0.0.10"]); see(4, "10.0.0.0/24", "10.0.0.10"); self.assertEqual(ips(), ["10.0.0.10"])
        see(5, "10.0.0.99", "10.0.0.99"); self.assertEqual(ips(), ["10.0.0.99"])
    def test_model_is_kept(self):
        """A device that misses the question once keeps its model. One known only by its address does not."""
        d = devices.Devices(os.path.join(tempfile.mkdtemp(), "d.json"), []); see = lambda day, mac, **k: d.add({"started": "2026-12-0%dT10:00:00" % day, "state": "done", "profileKey": "a", "hosts": [host("10.1.0.5", mac, **k)]})
        for mac, kept in (("00-14-22-0A-0A-01", "HS200"), ("", None)):
            see(1, mac, model="HS200", serial="S1" if mac else "", hostname="den"); see(2, mac); got = [x for x in d.known("a") if x["mac"] == mac][0]; self.assertEqual((got.get("model"), got.get("serial"), got.get("hostname")), (kept, kept and "S1", None))
        see(3, "00-14-22-0A-0A-01", model="HS220"); self.assertEqual([x["model"] for x in d.known("a") if x["mac"]], ["HS220"])
    def test_likely_same(self):
        d = devices.Devices(os.path.join(tempfile.mkdtemp(), "devices.json"), iter(())); mac = lambda i: "DA-00-00-00-00-%02X" % i
        def see(day, *found): d.add(rec([host("10.0.0.%d" % i, m, hostname=name, **k) for i, m, name, k in found], started="2026-12-%02dT10:00:00" % day, profileKey="a"))
        see(1, (1, mac(1), "Pats-Phone.local", {}), (2, mac(2), "tablet-x", {}), (3, mac(3), "iPhone", {}), (4, "00-05-A6-00-00-04", "amp", {}), (5, mac(5), "10-0-0-5.lan", {}), (6, mac(6), "sam", {"model": "A"}))
        see(2, (11, mac(11), "pats-phone", {}), (2, mac(2), "tablet-x", {}), (12, mac(12), "tablet-x", {}), (13, mac(13), "iPhone", {}), (14, "00-05-A6-00-00-14", "amp", {}), (15, mac(15), "10-0-0-5.lan", {}), (16, mac(16), "sam", {"model": "B"}))
        see(3, (21, mac(21), "Pats-Phone", {})); got = d.likely_same("a")
        self.assertEqual({k[-2:]: (v["mac"][-2:], v["newer"], v["when"][8:10]) for k, v in got.items()}, {"01": ("0B", True, "02"), "0B": ("01", False, "01"), "15": ("0B", False, "02")}); self.assertEqual(d.likely_same("b"), {})

class Damage(unittest.TestCase):
    def setUp(self): self.data = os.path.join(tempfile.mkdtemp(), "data"); os.mkdir(self.data); self.app = App(APP, self.data, "t")
    def test_damaged_files(self):
        for name, text in (("settings.json", ""), ("vendor_corrections.json", "{}"), ("global_rules.json", "[1]"), ("devices.json", "\0")):
            with open(os.path.join(self.data, name), "w") as f: f.write(text)
        s = App(APP, self.data, "t").state(); self.assertEqual(s["damaged"], ["settings", "manufacturer corrections", "global rules", "device names and notes"]); self.assertEqual(s["settings"]["activeProfile"], "general")
        self.assertEqual(open(os.path.join(self.data, "vendor_corrections.json.damaged")).read(), "{}"); self.assertEqual(App(APP, self.data, "t").state()["damaged"], [])
    def finish(self, fails):
        real, left = os.replace, [fails]
        def busy(a, b):
            if left[0]: left[0] -= 1; raise PermissionError(13, "in use", b)
            return real(a, b)
        s = mock.Mock(hosts={"x": 1}, state="done", notes=[], saved=False, record=lambda: rec([host("10.0.0.5")], id="20261201-000000-001", profileKey="general"))
        with mock.patch("core.store.os.replace", busy), mock.patch("core.store.time.sleep"): self.app.finish(s)
        return s
    def test_busy_file(self):
        s = self.finish(6); self.assertEqual((s.saved, s.notes, len(self.app.store.scans())), (True, [], 1)); self.assertRegex(self.finish(99).notes[0], "could not be saved.* OneDrive"); self.assertFalse([x for _, _, f in os.walk(self.data) for x in f if x.endswith(".tmp")])
        h = Handler.__new__(Handler); h._allowed = lambda: True; h._send = mock.Mock(); h._guard(mock.Mock(side_effect=PermissionError(13, "in use", "/secret"))); self.assertEqual((h._send.call_args[1]["status"], "secret" in str(h._send.call_args)), (400, False))
    def test_delete_during_check(self):
        self.finish(0); self.app.refreshing = True; self.assertRaises(StoreError, self.app.delete_scan, "20261201-000000-001"); self.app.refreshing = False; self.app.delete_scan("20261201-000000-001"); self.assertEqual(self.app.store.scans(), [])

    def test_half_emoji(self):
        path = os.path.join(self.data, "x.json"); store.write_json(path, {"a": "b\ud83d"}); self.assertEqual(store.read_json(path), {"a": "b?"})
    def test_scan_not_saved(self):
        import types
        def fail(record): raise ValueError("odd")
        scan = types.SimpleNamespace(thread=threading.Thread(), hosts={"1": 1}, state="done", saved=False, notes=[], filed=threading.Event(), record=dict)
        scan.thread.start()
        with mock.patch.object(self.app.store, "save_scan", fail), mock.patch("sys.stderr", io.StringIO()): self.app.finish(scan)
        self.assertIn("could not be saved", scan.notes[0]); self.assertTrue(scan.filed.is_set())

class Installer(unittest.TestCase):
    def test_removes_read_only_folders(self):
        """A copy of folders that OneDrive marks read-only can still be deleted."""
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools")); import install
        with install.temporary() as folder:
            deep = folder / "data" / "scans"; deep.mkdir(parents=True); (deep / "a.json").write_text("{}"); os.chmod(deep / "a.json", 0o400); os.chmod(deep, 0o500); os.chmod(folder / "data", 0o500)
        self.assertFalse(folder.exists())

class ArpFirst(unittest.TestCase):
    def test_recheck(self):
        """A device silent in the first pass is found by the recheck, and one that only answers ping is kept."""
        calls = {}; answers = {"10.0.0.1": 1, "10.0.0.2": 2}
        def arp(ip, *a, **k):
            calls[ip] = calls.get(ip, 0) + 1
            return "00-05-A6-00-00-0" + ip[-1] if calls[ip] >= answers.get(ip, 99) else ""
        nic = dict(ip="10.0.0.9", first=n.ip_int("10.0.0.1"), last=n.ip_int("10.0.0.30"), mac="00-05-A6-00-00-09", name="t", prefix=27, gateway="", mask="255.255.255.224")
        with mock.patch.object(scanner.osnet, "adapters", lambda: [nic]), mock.patch.object(scanner.osnet, "live_arp", lambda: True), mock.patch.object(scanner.osnet, "arp", arp), \
             mock.patch.object(scanner.osnet, "ping", lambda ip, *a, **k: (True, 64, 1.0) if ip == "10.0.0.3" else (False, None, None)), mock.patch.object(scanner.Scan, "_describe", lambda self, h: None, create=True):
            s = scanner.Scan({"range": "10.0.0.1-6"}, dict(json.load(open(os.path.join(DEF, "settings.json"))), portList=[]), lambda h: h); s.thread.start(); s.thread.join(30)
        self.assertEqual((s.state, sorted(s.hosts)), ("done", ["10.0.0.1", "10.0.0.2", "10.0.0.3"]), s.error)
    def test_extra_check(self):
        """The extra check of silent addresses follows the setting."""
        conf = json.load(open(os.path.join(DEF, "settings.json")))
        for on in (False, True):
            stages = []
            with mock.patch.object(scanner.osnet, "adapters", lambda: []), mock.patch.object(scanner.Scan, "_discover", lambda self, v, stage: stages.append(stage)):
                s = scanner.Scan({"range": "10.0.0.1"}, dict(conf, portList=[], extraCheck=on), lambda h: h); s.thread.start(); s.thread.join(30)
            self.assertEqual((s.state, stages), ("done", ["first"] + ["thorough"] * on))

class Free(unittest.TestCase):
    def look(self, scans, rows=(), known=(), rng="10.40.8.0/24", probed=None, **k):
        self.h = free.History(scans, known); self.items = free.assess(n.parse_ranges(rng), self.h, probed or {}, free.list_rows(book(rows) if rows else None), **k); return {i["ip"].split(".")[-1]: i for i in self.items}
    def test_groups(self):
        a = rec([host("10.40.8.10", "00-05-A6-00-00-01"), host("10.40.8.11", "00-05-A6-00-00-02"), host("10.40.8.12"), host("10.40.8.13")], rng="10.40.8.0/24", started="2026-12-01T10:00:00")
        b = rec([host("10.40.8.10", "00-05-A6-00-00-01"), host("10.40.8.13")], rng="10.40.8.1-100", started="2026-12-02T10:00:00")
        rows = [["10.40.8.10", "00-05-A6-00-00-01", "amp", "", "", "", "", "", ""], ["10.40.8.20", "", "tv", "", "", "", "", "12", ""], ["10.40.8.21", "", "", "", "", "Display", "", "", WORDS.split(",")[0]], ["10.40.8.30", "", "", "", "", "", "", "204", ""]]
        known = [dict(host("10.40.8.99", "00-05-A6-00-00-02"), ips=["10.40.8.99"], lastSeen="2026-12-02T10:00:00")]
        r = self.look([a, b], rows, known, skip=n.parse_ranges("10.40.8.5"), dhcp=n.parse_ranges("10.40.8.200-254")); st = lambda x: r[x]["status"]
        self.assertEqual([st(x) for x in ("10", "11", "12", "13", "20", "21", "30", "5", "200", "7", "150")], ["taken", "before", "before", "unlisted", "listed", "reserved", "free", "skip", "dhcp", "free", "free"])
        self.assertEqual((r["11"]["now"], r["7"]["scans"], r["150"]["scans"], r["99"]["status"]), ("10.40.8.99", 2, 1, "unlisted"))
        s = free.summary(self.items, self.h, n.parse_ranges("10.40.8.0/24")); self.assertEqual((s["scans"], s["last"], sum(s["counts"].values()), s["total"]), (2, "2026-12-02T10:00:00", 254, 254))
        self.assertIn(("10.40.8.30", "10.40.8.30", 1, "Room 204"), [(x["first"], x["last"], x["count"], x["hint"]) for x in s["groups"]["free"]]); self.assertEqual(sum(x["count"] for x in s["groups"]["free"]), s["counts"]["free"])
        self.assertIn(b"10.40.8.30,Likely free,2", export.free_csv(self.items)); self.assertTrue(export.free_xlsx(self.items, [("a", "b")]))
    def test_not_scanned_is_never_free(self):
        stopped = rec([host("10.40.8.10")], rng="10.40.8.0/24", state="cancelled"); r = self.look([stopped]); self.assertEqual((r["10"]["status"], r["11"]["status"], self.h.scans), ("unlisted", "unscanned", []))
        self.assertEqual(self.look([])["9"]["status"], "unscanned"); edge = self.look([rec([], rng="10.40.8.0-10.40.9.255")], rng="10.40.8.250-10.40.9.3"); self.assertEqual((edge["255"]["status"], edge["0"]["status"], edge["1"]["status"]), ("edge", "edge", "free"))
        self.assertRaises(n.RangeError, self.look, [], rng="10.0.0.0/8")
    def test_check_now(self):
        a = rec([host("10.40.8.10")], rng="10.40.8.0/24"); late = "2026-12-22T09:00:00"
        r = self.look([a], probed={"10.40.8.10": (late, None), "10.40.8.11": (late, host("10.40.8.11")), "10.40.8.12": (late, None)}); self.assertEqual([r[x]["status"] for x in ("10", "11", "12")], ["before", "unlisted", "free"])
        self.assertEqual(self.look([], probed={"10.40.8.12": (late, None)})["12"]["status"], "free")
        a["hosts"][0]["silent"] = late; self.assertEqual(self.look([a])["10"]["status"], "before")

class Restore(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(); self.data = os.path.join(self.root, "data"); os.mkdir(self.data); self.app = App(APP, self.data, "t"); self.b = self.app.backups
        self.app.store.save_scan(rec([host("10.0.0.5")], id="20261201-000000-001", profile="General", profileKey="general")); self.app.store.save_settings({"theme": "dark"}); self.app.devices._save(); self.first = self.tree(); self.name = self.b.make(self.app.store)
        self.app.store.save_scan(rec([host("10.0.0.6")], id="20261202-000000-001", profile="General", profileKey="general")); self.app.store.save_settings({"theme": "light"}); self.app.store.save_global_rules([{"field": "any", "contains": "x", "type": "y"}]); self.now = self.tree()
    def tearDown(self): shutil.rmtree(self.root)
    def tree(self): return {os.path.relpath(os.path.join(d, x), self.data): open(os.path.join(d, x), "rb").read() for d, _, names in os.walk(self.data) for x in names}
    def test_restore(self):
        self.assertNotEqual(self.first, self.now); saved = self.app.restore(self.name)["saved"]; self.assertEqual(self.tree(), self.first); self.assertEqual(self.app.store.settings()["theme"], "dark"); self.assertEqual(len(self.app.store.scans()), 1)
        self.assertEqual([(x["name"], x["before"], x["scans"], x["problem"]) for x in self.b.list()], [(saved, "a restore", 2, ""), (self.name, "", 1, "")] if saved > self.name else self.b.list()); self.assertFalse(os.path.exists(self.b.work)); self.assertFalse(self.app.closed)
        self.app.restore(saved); self.assertEqual(self.tree(), self.now)  # and back again
    def test_stopped_anywhere(self):
        """Stop at every rename. The next start must have all of the old data or all of the backup's, and lose nothing."""
        real, ends = os.rename, set()
        class Stop(BaseException): pass
        for second in (None, 0, 1, 2, 3):  # also stop the clean-up itself
            for step in range(60):
                count = [0]
                def stop(limit):
                    count[0] = 0
                    def go(a, b):
                        if count[0] == limit: raise Stop()
                        count[0] += 1; return real(a, b)
                    return go
                stopped = False
                with mock.patch("os.rename", stop(step)):
                    try: self.app.restore(self.name)
                    except Stop: stopped = True
                if second is not None and stopped:
                    with mock.patch("os.rename", stop(second)):
                        try: App(APP, self.data, "t")
                        except Stop: pass
                self.app = App(APP, self.data, "t"); self.b = self.app.backups; t = self.tree(); self.assertIn(t, (self.now, self.first)); ends.add(t == self.now); self.assertFalse(os.path.exists(self.b.work))
                if not stopped: self.assertEqual(t, self.first)
                for x in self.b.list():
                    if x["before"]: self.last = x["name"]
                if t == self.first: self.app.restore(self.last); self.assertEqual(self.tree(), self.now)
                for x in self.b.list():
                    if x["before"]: self.b.delete(x["name"])
                if not stopped: break
        self.assertEqual(ends, {True, False})
    def test_file_in_use(self):
        """Windows refuses to move a file another program has open."""
        real = os.rename
        for bad in ("devices.json", "scans", "settings.json"):
            def busy(a, b):
                if os.path.basename(a) == bad and os.path.dirname(a) == self.data: raise PermissionError(13, "in use")
                return real(a, b)
            with mock.patch("os.rename", busy), mock.patch("time.sleep"):
                with self.assertRaisesRegex(StoreError, "left as it was: in use"): self.app.restore(self.name)
            self.assertEqual(self.tree(), self.now); self.assertFalse(self.app.closed); self.assertEqual(self.app.store.settings()["theme"], "light")
    def test_unsafe_or_damaged(self):
        good = zipfile.ZipFile(os.path.join(self.b.folder, self.name)); items = {x: good.read(x) for x in good.namelist()}; before = len(self.b.list())
        def pack(change):
            out = io.BytesIO(); z = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED); [z.writestr(k, v) for k, v in {**items, **change}.items() if v is not None]; z.close(); return out.getvalue()
        bad = [b"not a zip", b"", pack({})[:-40], pack({"data/settings.json": None}), pack({"data/settings.json": b"{"}), pack({"data/settings.json": b"[]"}), pack({"data/global_rules.json": b"{}"}), pack({"data/profiles/general.json": None, "data/profiles/example-campus.json": None}),
               pack({"data/../evil.json": b"{}"}), pack({"data/scans/../../evil.json": b"{}"}), pack({"data/c:evil.json": b"{}"}), pack({"data/..\\evil.json": b"{}"}), pack({"data/profiles/nul.json": b"{}"}), pack({"data/SETTINGS.json": b"{}"}), pack({"data//x.json": b"{}"})]
        broken = pack({}); bad += [broken[:i] + bytes([broken[i] ^ 1]) + broken[i + 1:] for i in (broken.index(b"data/devices.json") + 6, broken.rindex(b"data/devices.json") + 6, broken.index(b"data/settings.json") + 30)]
        for n, body in enumerate(bad):
            with self.assertRaises(StoreError, msg=n): self.b.add(body, "x.zip")
            self.assertEqual(self.tree(), self.now); self.assertFalse(os.path.exists(self.b.work))
        self.assertEqual(len(self.b.list()), before); self.assertEqual(sorted(os.listdir(self.root)), ["backups", "data"])
        name = self.b.add(pack({"data/run.exe": b"MZ", "elsewhere.json": b"{}"}), "../../My: backup.zip"); self.assertNotIn("/", name); self.app.restore(name); self.assertEqual(self.tree(), self.first)
        self.assertEqual(self.b.add(items and open(os.path.join(self.b.folder, self.name), "rb").read(), "again.zip"), self.name)  # the same file is not kept twice
        open(os.path.join(self.b.folder, "other.zip"), "wb").write(b"zz"); self.assertTrue([x for x in self.b.list() if x["name"] == "other.zip"][0]["problem"])
        with self.assertRaises(StoreError): self.app.restore("other.zip")
    def test_backup_that_does_not_open(self):
        with mock.patch.object(self.app, "state", side_effect=[KeyError("x"), None]):
            with self.assertRaisesRegex(StoreError, "left as it was"): self.app.restore(self.name)
        self.assertEqual(self.tree(), self.now)
    def test_not_during_a_scan(self):
        self.app.refreshing = True
        with self.assertRaisesRegex(StoreError, "scan is finished"): self.app.restore(self.name)
        self.assertEqual(self.tree(), self.now)

class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = os.path.join(tempfile.mkdtemp(), "data"); os.mkdir(cls.data); Handler.app = cls.app = App(APP, cls.data, "t"); cls.srv = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start(); cls.base = "http://127.0.0.1:%d" % cls.srv.server_port
    def call(self, path, body=None, **head):
        q = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), head if head else {"X-Network-Scanner": "1"})
        try:
            with urllib.request.urlopen(q) as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
    def test_security(self):
        self.assertEqual(self.call("/api/state", Host="evil.example")[0], 403); self.assertEqual(self.call("/api/quit", {}, Origin="http://evil.example")[0], 403)
        for p in ("/../main.py", "/%2e%2e/main.py", "/..%5cmain.py", "/api/scan/..%2f..%2fsettings"): self.assertIn(self.call(p)[0], (400, 404), p)
        self.assertFalse(self.app.quit.is_set())
    def test_flow(self):
        code, raw = self.call("/api/scan/start", {"range": "10.0.0.0/8"}); self.assertEqual(code, 400)
        self.assertIn("confirm", json.loads(self.call("/api/scan/start", {"range": "10.0.0.0/19"})[1])); self.assertIn("confirm", json.loads(self.call("/api/scan/start", {"range": "8.8.8.8"})[1]))
        code, raw = self.call("/api/scan/start", {"range": "127.0.0.1", "building": "B/1 & x", "profileKey": "example-campus"}); sid = json.loads(raw)["id"]
        for _ in range(100):
            s = json.loads(self.call("/api/live")[1]);
            if s["state"] != "running": break
            time.sleep(.1)
        self.assertEqual((s["state"], s["found"]), ("done", 1)); r = json.loads(self.call("/api/scan/" + sid)[1]); self.assertTrue(r["newest"]); h = r["hosts"][0]; self.assertTrue(h["lastSeen"])
        self.assertEqual(self.call("/api/device", {"id": h["id"], "name": "=Loop", "note": "hi"})[0], 200)
        self.assertEqual(json.loads(self.call("/api/scan/refresh", {"id": sid, "ip": "127.0.0.1"})[1]), {"answered": True})
        r = json.loads(self.call("/api/scan/" + sid)[1])["hosts"][0]; self.assertEqual((r["myName"], r["range"]), ("=Loop", h["range"])); self.assertIn("checked", r)
        known = json.loads(self.call("/api/devices?profile=example-campus")[1]); self.assertEqual([(k["myName"], k["ips"]) for k in known], [("=Loop", ["127.0.0.1"])])
        with mock.patch.object(scanner.Scan, "_discover", lambda *a: None): self.assertEqual(json.loads(self.call("/api/scan/refresh", {"id": sid, "ip": "127.0.0.1"})[1]), {"answered": False})
        r = json.loads(self.call("/api/scan/" + sid)[1])["hosts"]; self.assertEqual((len(r), bool(r[0]["silent"])), (1, True)); self.assertEqual(self.call("/api/scan/refresh", {"id": sid, "ip": "1.2.3.4"})[0], 400)
        note = lambda t, i=sid: self.call("/api/scan/remark", {"id": i, "text": t}); mine = lambda: json.loads(self.call("/api/scan/" + sid)[1]).get("remark")
        self.assertEqual(json.loads(note("  after\nswitch ")[1])["scans"][0]["remark"], "after switch"); self.assertEqual(mine(), "after switch")
        self.call("/api/scan/refresh", {"id": sid, "ip": "127.0.0.1"}); self.assertEqual(mine(), "after switch")  # checking a device again keeps it
        self.assertEqual((note("x" * 201)[0], note("x", "nope")[0], mine()), (400, 400, "after switch")); self.assertEqual((note("")[0], mine()), (200, None))
        self.app.refreshing = True; self.assertEqual(note("x")[0], 400); self.app.refreshing = False
        q = "?range=127.0.0.1-9&dhcp=&profile=example-campus"; f = json.loads(self.call("/api/free" + q)[1]); self.assertEqual((f["counts"]["unscanned"], f["counts"]["free"], f["scans"]), (8, 0, 1))
        before = self.app.store.scan(sid); c = json.loads(self.call("/api/free/check", {"range": "127.0.0.1-2", "profileKey": "example-campus"})[1]); self.assertEqual(([i["ip"] for i in c["items"]], c["checked"]), (["127.0.0.1", "127.0.0.2"],) * 2); self.assertTrue(c["items"][0]["live"]); self.assertEqual(self.app.store.scan(sid), before)
        self.assertEqual([self.call("/api/free/check", {"range": x})[0] for x in ("8.8.8.8", "10.0.0.0/22", "", "x")], [400] * 4); self.assertEqual(json.loads(self.call("/api/free/look?range=10.0.0.0/22&profile=x")[1])["items"], [])
        self.assertEqual([self.call("/api/export/free." + x + q + "&place=Main")[0] for x in ("csv", "xlsx")], [200, 200]); self.app.probed.clear()
        with mock.patch.object(self.app, "skip_list", lambda key: "10.0.0.5, 127.0.0.2"), mock.patch.object(scanner.Scan, "_discover", lambda *a: None):  # skipped addresses count toward the limit
            self.assertEqual([self.call("/api/free/check", {"range": x})[0] for x in ("10.0.0.0-10.0.1.0", "10.0.0.0-255")], [400, 200]); c = json.loads(self.call("/api/free/check", {"range": "127.0.0.2-3"})[1]); self.assertEqual((c["checked"], c["items"][0]["status"]), (["127.0.0.3"], "skip"))
        self.app.probed.clear()
        self.app.devices.add(rec([host("127.0.0.2", "00-05-A6-01-02-03")], started="2026-12-01T10:00:00", profileKey="example-campus"))
        old, self.app.current_book = self.app.current_book, lambda: book([["127.0.0.2", "00-05-A6-01-02-03", "amp", "", "", "", "", "", ""]])
        r = json.loads(self.call("/api/scan/" + sid)[1]); r["ranges"] = n.parse_ranges("127.0.0.1-3"); r["range"] = "127.0.0.1-127.0.0.3"; self.app.store.save_scan(r)
        items = json.loads(self.call("/api/compare/" + sid)[1])["items"]; self.assertEqual([i["lastSeen"] for i in items if i["ip"] == "127.0.0.2"], ["2026-12-01T10:00:00"])
        self.assertIn(b"PK", self.call("/api/export/%s/compare.xlsx" % sid)[1][:2]); self.app.current_book = old
        self.assertIn("'=Loop", self.call("/api/export/%s/scan.csv" % sid)[1].decode("utf-8-sig"))
        for f in ("scan.xlsx", "scan.csv"): self.assertEqual(self.call("/api/export/%s/%s" % (sid, f))[0], 200)
        self.assertEqual(self.call("/api/compare/" + sid)[0], 400); self.assertEqual(json.loads(self.call("/api/state")[1])["scans"][0]["id"], sid)
    def test_skip(self):
        """Skipped addresses are never contacted, by a scan or by Check again, and are not called missing."""
        st = self.app.store; key = json.loads(self.call("/api/profile/save", {"key": "", "profile": {"name": "Skips", "skip": "127.0.0.2, 127.0.0.4-5"}})[1])["key"]
        self.assertEqual(self.call("/api/profile/save", {"key": key, "profile": {"name": "Skips", "skip": "nope"}})[0], 400)
        c = json.loads(self.call("/api/check?range=127.0.0.1-5&profile=" + key)[1]); self.assertEqual((c["total"], c["skipped"]), (2, 3))
        st.save_scan(rec([host("127.0.0.2"), host("127.0.0.3")], rng="127.0.0.1-127.0.0.5", id="20200101-000000-001", profileKey=key))
        asked, real = [], scanner.Scan._discover
        def spy(self, value, stage): asked.append(value & 255); return real(self, value, stage) if value & 255 == 1 else None
        with mock.patch.object(scanner.Scan, "_discover", spy):
            sid = json.loads(self.call("/api/scan/start", {"range": "127.0.0.1-5", "profileKey": key, "skip": ""})[1])["id"]; self.app.live.thread.join(30); self.app.live.filed.wait(5)
            self.assertEqual(set(asked), {1, 3}); r = json.loads(self.call("/api/scan/" + sid)[1])
            self.assertEqual((r["range"], r["skipped"], [g["ip"] for g in r["previous"]["gone"]]), ("127.0.0.1-127.0.0.5", 3, ["127.0.0.3"])); self.assertIn("3 addresses", " ".join(r["notes"]))
            r["hosts"].append(host("127.0.0.4")); st.save_scan(r); asked.clear()
            self.assertEqual(self.call("/api/scan/refresh", {"id": sid, "ip": "127.0.0.4"})[0], 400); self.assertEqual(self.call("/api/scan/start", {"range": "127.0.0.4", "profileKey": key})[0], 400)
            path = st._file(st._profile_files()[key]); open(path, "w").write("{broken"); self.assertEqual(self.call("/api/scan/start", {"range": "127.0.0.1", "profileKey": key})[0], 400); self.assertEqual(asked, [])
        os.remove(path)
    def test_program_names(self):
        """Spotify answers for the computer it runs on. Its name is dropped, also from scans saved earlier."""
        pc = host("10.6.0.5", "00-14-22-01-02-03", hostname="DEN-PC", announced="Spotify Desktop Launcher", maker="Spotify AB", model="Spotify Desktop"); tv = host("10.6.0.6", "00-14-22-01-02-04", announced="Living Room TV", maker="Sony", model="X90")
        r = rec([pc, tv], rng="10.6.0.0/24", id="20261203-000000-001", profileKey="general"); self.app.store.save_scan(r); self.app.devices.add(r)
        for rows in (json.loads(self.call("/api/scan/" + r["id"])[1])["hosts"], [d for d in json.loads(self.call("/api/devices?profile=general")[1]) if d["ip"].startswith("10.6.0.")]):
            self.assertEqual([[h.get(k, "") for k in ("hostname", "announced", "maker", "model")] for h in sorted(rows, key=lambda h: h["ip"])], [["DEN-PC", "", "", ""], ["", "Living Room TV", "Sony", "X90"]])
    def test_profile_file(self):
        """The file follows the profile's name. The key, which scans and rules use, does not change."""
        st, folder = self.app.store, os.path.join(self.data, "profiles")
        files = lambda: sorted(f[:-5] for f in os.listdir(folder)); start = files()
        save = lambda name, key="", **k: json.loads(self.call("/api/profile/save", {"key": key, "profile": {"name": name, **k}})[1])["key"]
        home = save("Home Net", skip="10.40.8.8"); self.assertEqual((home, files()), ("home-net", sorted(start + ["home-net"])))
        self.assertEqual(save("Beach House", home, skip="10.40.8.8"), home); self.assertEqual(files(), sorted(start + ["beach-house"]))
        self.assertEqual(st.profiles()[home]["name"], "Beach House"); self.assertEqual(self.app.skip_list(home), "10.40.8.8")
        st.save_settings({"activeProfile": home}); self.assertEqual(st.settings()["activeProfile"], home)
        other = save("Home Net"); self.assertEqual((other, files()), ("home-net-2", sorted(start + ["beach-house", "home-net"])))
        save("BEACH house!", other); self.assertEqual(files(), sorted(start + ["beach-house", "beach-house-2"])); save("Beach House", other); self.assertEqual(files(), sorted(start + ["beach-house", "beach-house-2"]))
        path = lambda n: os.path.join(folder, n + ".json"); body = open(path("beach-house"), encoding="utf-8").read()
        open(path("beach-house - Copy"), "w", encoding="utf-8").write(body); self.assertEqual(st._profile_files()[home], "beach-house"); self.assertIn("beach-house - Copy", st.profiles()); os.remove(path("beach-house - Copy"))
        open(path("beach-house"), "w", encoding="utf-8").write(body[:-9]); self.assertTrue(st.profiles()[home]["problem"]); self.assertRaises(StoreError, self.app.skip_list, home)
        open(path("beach-house"), "w", encoding="utf-8").write("{"); self.assertRaises(StoreError, self.app.skip_list, home); open(path("beach-house"), "w", encoding="utf-8").write(body)
        with mock.patch("os.replace", side_effect=[None, PermissionError]) as m: os.rename(path("beach-house"), path("x")); os.rename(path("x"), path("beach-house")); self.assertEqual(save("Locked", home), home); self.assertEqual(m.call_count, 2)
        self.assertIn("beach-house", files()); [os.remove(os.path.join(folder, f)) for f in os.listdir(folder) if f.endswith(".tmp")]
        for k in (home, other): self.assertEqual(self.call("/api/profile/delete", {"key": k})[0], 200)
        self.assertEqual(files(), start); self.assertIn(st.settings()["activeProfile"], st.profiles())
        save("AV network", "example-campus"); self.assertIn("av-network", files()); self.assertIn("example-campus", st.profiles()); save("Example Campus AV", "example-campus"); self.assertIn("example-campus-av", files())
    def test_global_rules(self):
        r = rec([host("10.77.0.9", "00-14-22-0B-0A-01", hostname="STUDIO-CAM1"), host("10.77.0.10", "", ports=[9100])], rng="10.77.0.0/24", id="20261205-000000-001", profileKey="general"); self.app.store.save_scan(r)
        kinds = lambda: [(h["type"], h["typeWhy"]) for h in json.loads(self.call("/api/scan/" + r["id"])[1])["hosts"]]; rule = {"field": "hostname", "contains": "studio", "type": "Studio camera"}; before = kinds()
        self.assertEqual(json.loads(self.call("/api/global-rules", {"items": [rule]})[1]), [rule]); self.assertEqual(kinds()[0], ("Studio camera", "Your global rule")); self.assertEqual(json.loads(self.call("/api/state")[1])["globalRules"], [rule])
        general = json.loads(self.call("/api/state")[1])["profiles"]["general"]; mine = lambda rules: self.call("/api/profile/save", {"key": "general", "profile": dict(general, rules=rules)})
        mine([dict(rule, type="Mine")]); self.assertEqual(kinds()[0], ("Mine", "Your device rule")); mine([]); self.assertEqual(self.call("/api/global-rules", {"items": [{"contains": "x"}]})[0], 400); self.assertEqual(kinds()[0][0], "Studio camera")
        self.call("/api/global-rules", {"items": []}); self.assertEqual(kinds(), before)
        # a name given to one "Printer" rule counts for all of them
        self.call("/api/settings", {"typeNames": {"printer": "Print device"}}); self.assertEqual(kinds()[1][0], "Print device"); self.call("/api/settings", {"typeNames": {}}); self.assertEqual(kinds(), before)
    def test_location_here(self):
        nic = lambda ip, bits: dict(ip=ip, first=n.ip_int(ip) >> (32 - bits) << (32 - bits), last=n.ip_int(ip) | (1 << (32 - bits)) - 1)
        a = dict(name="A", static="10.40.8.0/24", dhcp="10.40.9.0-10.40.11.254", block="10.40.8.1-10.40.15.254"); b = dict(name="B", static="10.40.16.0/24", dhcp="", block=""); at = lambda *nics: n.location_here([a, b], list(nics))
        self.assertEqual([at(nic(*x)) for x in (("10.40.8.20", 24), ("10.40.10.50", 24), ("10.40.13.9", 26), ("10.40.17.9", 21), ("10.40.17.9", 24), ("192.168.1.5", 24), ("10.99.0.1", 8))], ["A", "A", "A", "B", "", "", ""])
        self.assertEqual(at(nic("192.168.1.5", 24), nic("10.40.16.7", 24)), "B"); self.assertEqual(at(), ""); self.assertEqual(n.location_here([dict(name="X", static="zz")], [nic("10.40.8.20", 24)]), "")
        state = json.loads(self.call("/api/state")[1]); self.assertEqual({k: state[k] for k in ("adapters", "here")}, json.loads(self.call("/api/here")[1])); self.assertEqual(set(state["here"]), set(state["profiles"]))
    def test_no_site_in_app(self):
        """No real site's names or ranges in the app. The words to look for are private too, so they stay out of Git."""
        try:
            with open(os.path.join(HERE, "private_words.txt"), encoding="utf-8") as handle: words = handle.read().strip()
        except FileNotFoundError: words = r"10\.40\.|Example Campus"
        for folder, dirs, names in os.walk(APP):
            dirs[:] = [d for d in dirs if d not in ("lib", "__pycache__")]
            for name in names:
                if name == "vendors.tsv": continue
                with open(os.path.join(folder, name), encoding="utf-8") as handle: self.assertNotRegex(name + handle.read(), words)
        for name in ("README.md", "CHANGELOG.md"):
            with open(os.path.join(os.path.dirname(APP), name), encoding="utf-8") as handle: self.assertNotRegex(handle.read(), words)
        self.assertEqual(os.listdir(os.path.join(DEF, "profiles")), ["general.json"])
    def test_about(self):
        about = json.loads(self.call("/api/about")[1]); version = open(os.path.join(os.path.dirname(DEF), "VERSION.txt")).readline().strip()
        self.assertIn("# Network Scanner", about["readme"]); self.assertRegex(about["changelog"], r"\A# Changelog\s+## (Unreleased|%s - \d{4}-\d\d-\d\d)\n" % re.escape(version)); self.assertRegex(about["built"], r"^(unreleased|\d{4}-\d\d-\d\d)$"); self.assertTrue(about["python"].startswith("3.")); self.assertTrue(about["system"]); self.assertEqual(about["app"], APP); self.assertRegex(about["openpyxl"], r"^3\."); self.assertEqual(about["canOpen"], hasattr(os, "startfile"))  # only Windows has it
        with mock.patch("os.startfile", create=True, side_effect=OSError("no")): self.assertEqual(self.call("/api/open-data", {})[0], 400)
        if not hasattr(os, "startfile"): self.assertEqual(self.call("/api/open-data", {})[0], 400)
        with mock.patch("os.startfile", create=True) as start: self.assertEqual(self.call("/api/open-data", {"path": "C:/Windows"})[0], 200); start.assert_called_once_with(self.data)
    def test_newest(self):
        """Check for updates compares versions as numbers and only ever links to this project."""
        from core import updates
        self.app.version, old = "1.9.0", self.app.version; self.addCleanup(setattr, self.app, "version", old); ask = lambda: self.call("/api/newest", {"again": True})
        with mock.patch.object(updates.winhttp, "fetch") as fetch:
            for tag, newer in (("v1.10.0", True), ("v1.9.0", False), ("v1.8.9", False)):
                fetch.return_value = json.dumps([{"tag_name": tag, "body": "- **New:** x\r\n\r\nFor GitHub only", "published_at": "2026-12-28T10:00:00Z", "html_url": "https://example.com/"}]).encode()
                got = json.loads(ask()[1]); self.assertEqual((got["newest"], got["newer"], got["date"]), (tag[1:], newer, "2026-12-28")); self.assertEqual(got["page"], "https://github.com/cdeboda/network-scanner/releases/tag/" + tag)
            self.assertNotIn("1.9.0", str(fetch.call_args))
            fetch.return_value = json.dumps([{"tag_name": "v" + v, "body": "- %s\n\nx" % v, "prerelease": v == "3.0.0"} for v in ("1.9.1", "1.8.0", "2.0.0", "1.10.0", "3.0.0")]).encode(); got = json.loads(ask()[1])
            self.assertEqual((got["newest"], got["versions"], got["notes"]), ("2.0.0", 3, "## 2.0.0\n- 2.0.0\n## 1.10.0\n- 1.10.0\n## 1.9.1\n- 1.9.1"))
            count = fetch.call_count; self.assertEqual(json.loads(self.call("/api/newest", {})[1]), got); self.assertEqual(fetch.call_count, count)  # the check at the start asks once
            for bad in (b"<html>", b"[]", b"null", b"{}", b'[{"tag_name": null}]', b'[{"tag_name": "v1.2.3/../x"}]'): fetch.return_value = bad; self.assertEqual(ask()[0], 400)
            for error in (OSError("x"), updates.winhttp.NotTrusted("x"), urllib.error.HTTPError("u", 403, "", None, None), urllib.error.HTTPError("u", 500, "", None, None)): fetch.side_effect = error; self.assertEqual(ask()[0], 400)
    def test_update_steps(self):
        """The page can ask what an update is doing, and a failed one leaves the app usable."""
        from core import updates
        step = lambda: json.loads(self.call("/api/update")[1]); seen = []; self.assertEqual(step(), {})
        def download(root, version, wanted, tell):
            seen.append(step()); tell("app-only", 5, 10); seen.append(step()); return {}
        with mock.patch.object(updates, "download", download), mock.patch.object(self.app.backups, "make", side_effect=lambda *a: seen.append(step()) or (_ for _ in ()).throw(StoreError("no room"))):
            for _ in range(2): self.assertEqual(self.call("/api/update", {"version": "9.9.9"})[0], 400)
        self.assertEqual(seen, [{}, {"step": "app-only", "done": 5, "size": 10}, {"step": "backup"}] * 2); self.assertEqual((self.app.closed, self.app.update), ("", None))
    def test_devices_export(self):
        r = rec([host("10.66.0.9", "00-14-22-0A-0A-01", hostname="=cmd|x", model="M1", serial="SN-77", firmware="7.1"), host("10.66.0.5", "DA-14-22-0A-0A-02"), host("10.66.0.7", "DA-14-22-0A-0A-03")], rng="10.66.0.0/24", id="20261204-000000-001", profileKey="general")
        self.app.store.save_scan(r); self.app.devices.add(r); known = json.loads(self.call("/api/devices?profile=general")[1]); mine = next(d for d in known if d["ip"] == "10.66.0.7")
        self.call("/api/device", {"id": mine["id"], "name": "My iPad", "note": ""}); get = lambda: load_workbook(io.BytesIO(self.call("/api/export/devices.xlsx?profile=general")[1]))
        book = get(); rows = [x for x in book["Devices"].iter_rows(values_only=True)]; self.assertEqual(rows[0][:4], ("IP", "Custom Name", "MAC Address", "MAC Manufacturer")); self.assertEqual(len(rows), len(known) + 1)
        ips = [x[0] for x in rows[1:] if x[0].startswith("10.66.")]; self.assertEqual(ips, ["10.66.0.5", "10.66.0.7", "10.66.0.9"]); row = next(x for x in rows if x[0] == "10.66.0.9"); self.assertIn("=cmd|x", row); self.assertEqual(row[rows[0].index("Serial Number")], "SN-77"); self.assertEqual(row[rows[0].index("Firmware Version")], "7.1"); self.assertEqual(row[-1], "2026-12-21 10:00:00")
        self.assertTrue(all(c.data_type != "f" for line in book["Devices"].iter_rows() for c in line))
        self.call("/api/settings", {"hideRandom": True}); book = get(); self.call("/api/settings", {"hideRandom": False}); self.assertEqual([x[0] for x in book["Devices"].iter_rows(values_only=True) if x[0].startswith("10.66.")], ["10.66.0.7", "10.66.0.9"])
        self.assertIn("Left out", [x[0] for x in book["About this list"].iter_rows(values_only=True)]); self.assertEqual(self.call("/api/export/devices.xlsx?profile=nope")[0], 200)
        for hide in (True, False):  # the CSV has the same devices and columns, with a quote before anything that looks like a formula
            self.call("/api/settings", {"hideRandom": hide}); rows = [["" if c is None else str(c) for c in r] for r in get()["Devices"].iter_rows(values_only=True)]
            self.assertEqual(list(csv.reader(io.StringIO(self.call("/api/export/devices.csv?profile=general")[1].decode("utf-8-sig")))), [["'" + c if c[:1] == "=" else c for c in r] for r in rows])
    def test_rest_of_block(self):
        rest = lambda static, block: json.loads(self.call("/api/profile/rest", {"rows": [{"static": static, "block": block}]})[1])[0]
        self.assertEqual(rest("10.40.8.0/24", "10.40.8.1-10.40.15.254"), "10.40.9.0-10.40.15.254"); self.assertEqual(rest("10.50.32.0/24", "10.50.32.0/21"), "10.50.33.0-10.50.39.254")
        self.assertEqual(rest("10.40.10.0/24", "10.40.8.1-10.40.15.254"), "10.40.8.1-10.40.9.255, 10.40.11.0-10.40.15.254"); self.assertEqual(rest("10.1.1.10-50", "10.1.1.0/24"), "10.1.1.1-10.1.1.9, 10.1.1.51-10.1.1.254")
        self.assertEqual([rest(*x) for x in (("", "10.40.8.0/21"), ("10.40.8.0/24", ""), ("10.9.0.0/24", "10.40.8.0/21"), ("zz", "10.40.8.0/21"), ("10.40.8.0/24", "10.40.8.0/24"))], [""] * 5)
        for b in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles", "example-campus.json")))["buildings"]: self.assertTrue(rest(b["static"], b["block"]), b["name"])
    def test_scan_folders(self):
        """Scans sit in their profile's folder, move with it, and are found wherever they are."""
        data = tempfile.mkdtemp(); st = Store(DEF, data); root = os.path.join(data, "scans"); prof = lambda name, key="": st.save_profile(key, {"name": name})
        tree = lambda: sorted(os.path.relpath(os.path.join(f, x), root).replace(os.sep, "/") for f, _, names in os.walk(root) for x in names); ids = lambda: [s["id"] for s in st.scans()]
        old = lambda i, **k: json.dump(rec([host("10.7.0.5")], id=i, **k), open(os.path.join(root, i + ".json"), "w"))
        home = prof("Home Net"); old("s1", profileKey=home, profile="Home Net"); old("s2", profileKey="gone", profile="Old Site"); old("s3"); open(os.path.join(root, "s4.json"), "w").write("{bad")
        st = Store(DEF, data); self.assertEqual(tree(), ["home-net/s1.json", "old-site/s2.json", "other/s3.json", "s4.json"]); self.assertEqual(ids(), ["s3", "s2", "s1"])
        st.save_scan(rec([], id="s5", profileKey=home, profile="Home Net")); st.save_scan(rec([], id="s1", profileKey=home)); self.assertEqual(tree()[:2], ["home-net/s1.json", "home-net/s5.json"])
        other = prof("Old Site"); prof("Beach", home); self.assertEqual(tree(), ["beach/s1.json", "beach/s5.json", "old-site/s2.json", "other/s3.json", "s4.json"]); self.assertFalse(os.path.exists(os.path.join(root, "home-net")))
        prof("Moved", other); self.assertIn("old-site/s2.json", tree())  # that scan is the deleted profile's, not this one's
        with mock.patch("core.store.os.replace", side_effect=PermissionError): st._sort_scans("beach")
        old("s1", profileKey=home); self.assertEqual(len(ids()), 4); st.delete_scan("s1"); self.assertNotIn("s1", ids()); self.assertRaises(StoreError, st.scan, "s1")
        old("s5", profileKey=home); shutil.copyfile(os.path.join(root, "beach", "s5.json"), os.path.join(root, "s5.json")); st = Store(DEF, data); self.assertNotIn("s5.json", tree()); self.assertEqual(st.scan("s5")["profileKey"], home)
        st.delete_profile(home); self.assertEqual(st.scan("s5")["id"], "s5"); st.delete_scan("s5"); self.assertFalse(os.path.exists(os.path.join(root, "beach"))); self.assertRaises(StoreError, st.scan, "../s2")
        self.assertIn("data/scans/other/s3.json", zipfile.ZipFile(io.BytesIO(st.backup())).namelist()); shutil.rmtree(data)
    def test_backup(self):
        name = json.loads(self.call("/api/backups/make", {})[1])["name"]; code, raw = self.call("/api/backups/file?name=" + name); self.assertEqual(code, 200); z = zipfile.ZipFile(io.BytesIO(raw)); names = z.namelist()
        self.assertTrue({"data/settings.json", "data/devices.json", "data/profiles/general.json"} <= set(names)); self.assertTrue(all(x.startswith("data/") and ".." not in x for x in names))
        self.assertEqual(z.read("data/settings.json"), open(os.path.join(self.data, "settings.json"), "rb").read()); self.assertEqual(self.call("/api/backups/file?name=" + name, Host="evil.example")[0], 403)
        for bad in ("..%2fdata%2fsettings.json", "nope.zip", ""): self.assertEqual(self.call("/api/backups/file?name=" + bad)[0], 400)
        self.assertEqual(self.call("/api/backups/delete", {"name": "../data/settings.json"})[0], 400); self.assertEqual(json.loads(self.call("/api/backups/delete", {"name": name})[1]), [])
    def test_renamed_profile(self):
        """Scans stay together by profile key, whatever the profile is called now."""
        st = self.app.store
        for i, name in (("20261201-000000-001", "Old name"), ("20261202-000000-001", "New name")):
            st.save_scan(rec([host("10.7.0.5")], rng="10.7.0.0/24", id=i, profile=name, profileKey="k1"))
        new = st.scan("20261202-000000-001"); self.assertEqual(st.previous(new)["id"], "20261201-000000-001"); self.assertTrue(self.app.newest_for(new))
        self.assertIsNone(st.previous(dict(new, profileKey="k2"))); self.assertEqual({s["profileKey"] for s in st.scans() if s["range"] == new["range"]}, {"k1"})
    def test_look(self):
        page = lambda: self.call("/")[1].split(b">")[1]
        self.assertIn(b'data-choice="system"', page()); self.assertEqual(self.call("/api/settings", {"theme": "x"})[0], 400)
        self.assertEqual(self.call("/api/settings", {"theme": "dark"})[0], 200); self.assertIn(b'data-choice="dark"', page())
        self.assertIn(b'data-color="default" data-size="default"', page()); self.assertEqual([self.call("/api/settings", x)[0] for x in ({"themeColor": '"><script>'}, {"textSize": 3}, {"themeColor": "blue", "textSize": "xlarge"})], [400, 400, 200])
        self.assertEqual([self.call("/api/settings", {"gettingStarted": x})[0] for x in ("no", "hide", "auto")], [400, 200, 200])
        self.assertIn(b'data-choice="dark" data-color="blue" data-size="xlarge"', page())
        path = os.path.join(self.app.store.data, "settings.json"); now = json.load(open(path))
        for saved, shown in (("orange", "rose"), ("gray", "slate"), ("nothing", "default"), (["x"], "default")):  # a color from an older version or a backup
            json.dump(dict(now, themeColor=saved), open(path, "w")); self.assertIn(b'data-color="%s"' % shown.encode(), page())
        json.dump(now, open(path, "w")); self.call("/api/settings", {"themeColor": "default", "textSize": "default"})
        self.assertEqual(json.loads(self.call("/api/settings", {"typeNames": {"printer": "  My  printer ", "x": " "}})[1])["typeNames"], {"printer": "My printer"}); self.call("/api/settings", {"typeNames": {}})
        got = json.loads(self.call("/api/settings", {"columnWidths": {"hosts": {"ip": 5, "mac": 200.4, "x": "bad"}, "y": 3}})[1])
        self.assertEqual(got["columnWidths"], {"hosts": {"ip": 40, "mac": 200}}); self.assertEqual(json.loads(self.call("/api/settings", {"columnWidths": None})[1])["columnWidths"], {})
        for sent, kept in ((700.6, 700), (5, 480), (99999, 4000), (0, 0), ("tall", 0), (None, 0)):
            self.assertEqual(json.loads(self.call("/api/settings", {"settingsHeight": sent})[1])["settingsHeight"], kept)
        got = json.loads(self.call("/api/settings", {"columnOrder": {"hosts": ["mac", "ip", "mac", 5], "y": 3}})[1]); self.assertEqual(got["columnOrder"], {"hosts": ["mac", "ip", "5"]})
        self.assertIs(json.loads(self.call("/api/settings", {"compactDevices": 1})[1])["compactDevices"], True); self.assertIs(json.loads(self.call("/api/state")[1])["settings"]["checkUpdates"], False); self.call("/api/settings", {"compactDevices": False})
        self.assertIs(json.loads(self.call("/api/settings", {"hideRandom": 1})[1])["hideRandom"], True); self.call("/api/settings", {"hideRandom": False})
        self.assertEqual(json.loads(self.call("/api/settings", {"columnOrder": None})[1])["columnOrder"], {})
    def test_store(self):
        self.assertEqual(self.call("/api/settings", {"workers": 0})[0], 400); self.assertEqual(self.call("/api/settings", {"ports": "80, x"})[0], 400)
        self.assertEqual(self.call("/api/profile/save", {"key": "../x", "profile": {"name": "a"}})[0], 400)
        self.assertEqual(self.call("/api/profile/save", {"profile": {"name": "Z", "buildings": [{"name": "B", "dhcp": "zzz"}]}})[0], 400)
        k = json.loads(self.call("/api/profile/save", {"profile": {"name": "CON", "buildings": [{"name": "B", "dhcp": "10.1.0.0/24, 10.2.0.5-9"}]}})[1])["key"]
        self.assertEqual(k, "profile-con"); self.assertEqual(self.call("/api/profile/delete", {"key": k})[0], 200)
        self.assertEqual(self.call("/api/corrections", {"items": [{"prefix": "0", "vendor": "x"}]})[0], 400)
class Update(unittest.TestCase):
    """Install update on a pretend install. Nothing goes online: _fetch answers instead of GitHub."""
    ROOT = os.path.dirname(HERE)
    def setUp(self):
        from core import updates
        self.u = updates; self.root = os.path.join(tempfile.mkdtemp(), "Network Scanner"); self.addCleanup(shutil.rmtree, os.path.dirname(self.root), True)
        shutil.copytree(APP, os.path.join(self.root, "app"), ignore=shutil.ignore_patterns("__pycache__")); os.makedirs(os.path.join(self.root, "data")); os.makedirs(os.path.join(self.root, "backups"))
        for name in ("Network Scanner.bat", "README.md", "CHANGELOG.md"): shutil.copy(os.path.join(self.ROOT, name), self.root)
        self.save("app/VERSION.txt", "1.0.0\n2026-01-01"); self.save("app/dropped.py", "x"); self.save("data/mine.json", "{}"); os.mkdir(os.path.join(self.root, "python")); self.save("python/python.exe", "old"); self.save("python/gone.py", "x"); self.old = self.now()
        self.new = {n: c for n, c in self.old.items() if n.startswith("app/") and n != "app/dropped.py"}; self.new.update({"app/VERSION.txt": b"1.1.0\r\n2026-01-02\r\n", "CHANGELOG.md": b"# Changelog\r\n"})
    def save(self, name, text):
        with open(os.path.join(self.root, *name.split("/")), "w") as f: f.write(text)
    def now(self): return {n: c for n, c in self.u._tree(self.root).items() if not n.startswith(("data/", "backups/")) and "__pycache__" not in n}
    def zip(self, files):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, content in files.items(): z.writestr(name, content)
        return out.getvalue()
    def get(self, raw, version="1.1.0", digest=None, wanted="1.1.0", fulls=()):
        """fulls: (version, full zip) of the releases that have one."""
        zips = {"Network-Scanner-%s-app-only.zip" % version: raw, **{"Network-Scanner-%s-full.zip" % v: z for v, z in fulls}}; sha = lambda z: "sha256:" + hashlib.sha256(z).hexdigest()
        newest = {"tag_name": "v" + version, "assets": [{"name": "Network-Scanner-%s-app-only.zip" % version, "digest": digest or sha(raw), "size": len(raw)}]}; recent = [{"tag_name": "v" + v, "assets": [{"name": "Network-Scanner-%s-full.zip" % v, "digest": sha(z), "size": len(z)}]} for v, z in fulls]
        answer = lambda url, *rest: json.dumps(newest if url == self.u.NEWEST else recent).encode() if url in (self.u.NEWEST, self.u.RECENT) else zips[url.split("/")[-1]]
        def fetch(url, kind, limit, seconds, arrived=None):
            body = answer(url)
            if arrived: arrived(len(body))
            return body
        self.told = []
        with mock.patch.object(self.u, "_fetch", fetch): return self.u.download(self.root, "1.0.0", wanted, lambda *now: self.told.append(now))
    def test_python(self):
        """A newer Python comes from the newest full zip that isn't newer than the release, and only when it is the right one."""
        new = {**self.new, "app/PYTHON.txt": b"3.99.0 x"}; full = lambda v, mark=b"3.99.0 x": self.zip({"Network Scanner/" + n: c for n, c in {**new, "app/VERSION.txt": v, "app/PYTHON.txt": mark, "python/python.exe": v}.items()})
        got = self.get(self.zip(new), fulls=[("1.0.5", full(b"1.0.5")), ("1.0.9", full(b"1.0.9")), ("1.2.0", full(b"1.2.0"))]); self.assertEqual(got, {**new, "python/python.exe": b"1.0.9"})
        self.assertEqual([(k, d == s if d else 0) for k, d, s in self.told], [("app-only", 0), ("app-only", True), ("full", 0), ("full", True)]); self.assertGreater(min(s for _, _, s in self.told), 0)
        for fulls in ((), [("1.0.9", full(b"1.0.9", b"3.98.0 x"))]): self.assertRaisesRegex(self.u.UpdateError, "newer Python", self.get, self.zip(new), fulls=fulls)
        self.assertRaisesRegex(self.u.UpdateError, "not a Network Scanner update", self.get, self.zip(new), fulls=[("1.0.9", self.zip(new))])
    def test_download(self):
        """Anything but the release that was shown is refused, and the folder stays as it was."""
        self.assertEqual(self.get(self.zip(self.new)), self.new); no = lambda text, *a, **k: self.assertRaisesRegex(self.u.UpdateError, text, self.get, *a, **k)
        no("changed on the way", self.zip(self.new), digest="sha256:" + "0" * 64); no("can't be installed from here", self.zip(self.new), digest="md5:1"); no("has changed", self.zip(self.new), wanted="1.0.9"); no("has changed", self.zip(self.new), version="1.0.0", wanted="1.0.0")
        no("not version", self.zip({**self.new, "app/VERSION.txt": b"1.2.0"})); no("not a Network Scanner update", b"PK")
        for name in ("data/settings.json", "python/python.exe", "app/../data/x", "/app/x", "app\\..\\data\\x", "app/a:b", "APP/main.py", "Data/x", "backups/x.zip", ".git/x", "app"): no("not a Network Scanner update", self.zip({**self.new, name: b"x"}))
        no("not a Network Scanner update", self.zip({n: c for n, c in self.new.items() if n != "app/main.py"})); self.assertEqual(self.now(), self.old)
        os.mkdir(os.path.join(self.root, ".git")); no("made with Git", self.zip(self.new))
        newest = json.dumps([{"tag_name": "v1.1.0", "assets": [{"name": "Network-Scanner-1.1.0-app-only.zip", "digest": "sha256:" + "0" * 64, "size": 1}]}]).encode()
        with mock.patch.object(self.u, "_fetch", lambda *a: newest):
            git = self.u.check(self.root, "1.0.0"); os.rmdir(os.path.join(self.root, ".git")); plain = self.u.check(self.root, "1.0.0")
        self.assertEqual([(n["gitCopy"], n["canInstall"]) for n in (git, plain)], [(True, False), (False, True)])
    def install(self, files):
        """Installs, then quits the app that was started. Returns what it said about itself, and the exit code."""
        real, said, before = self.u._start, [], signal_now()
        def start(root, port):
            process, found = real(root, port); said.append(self.u._hello(found) if found else {})
            if found: urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/api/quit" % found, b"{}", {"X-Network-Scanner": "1"})).read()
            return process, found
        with mock.patch.object(self.u, "_start", start), mock.patch.object(self.u, "_python", return_value=sys.executable), mock.patch("builtins.print"):
            try: return said, self.u.install(self.root, files, 8740, False)
            finally: signal_now(before)
    def test_arrived(self):
        """A download is read in pieces and says how much has arrived. The page reads it from the app."""
        data = os.urandom(150000); web = self.u.winhttp
        for limit, whole in ((10**6, data), (100000, data[:100000]), (150000, data)):
            far = []; self.assertEqual(web._body(io.BytesIO(data).read, limit, far.append), whole); self.assertEqual((far, web._body(io.BytesIO(data).read, limit, None)), ([65536, 100000] if limit == 100000 else [65536, 131072, 150000], whole))
        for size, wanted in ((5, 5), (None, 0), (-1, 0), ("5", 0)): self.assertEqual(self.u._asset({"tag_name": "v1.1.0", "assets": [{"name": "Network-Scanner-1.1.0-full.zip", "digest": "sha256:" + "a" * 64, "size": size}]}, "full"), ("a" * 64, wanted))
        self.assertEqual(self.u._asset({"tag_name": "v1.1.0"}, "full"), ("", 0))
    def test_steps(self):
        """The black window names each step. The bar ends at 100%, also when only some files change, and is left out of a file."""
        class Window(io.StringIO):
            def isatty(self): return True
        for out in (Window(), io.StringIO()):
            self.u._put(self.old, self.root)
            with mock.patch("sys.stdout", out): self.u._put({**self.new, "app/added.py": b"x"}, self.root, text="Step"); self.u._put(self.old, self.root, text="Back")
            text = out.getvalue(); self.assertEqual(self.now(), self.old)
            if out.isatty(): self.assertEqual([p.split("\r")[-1].strip() for p in text.split("\n")], ["Step", "[%s] 100%%" % ("#" * 40), "Back", "[%s] 100%%" % ("#" * 40), ""])
            else: self.assertEqual(text, "Step\nBack\n")
        with mock.patch("sys.stdout", None): self.u._put(self.new, self.root, text="Step")
        with mock.patch("sys.stdout", io.StringIO()) as out, mock.patch.object(self.u, "_start", side_effect=[(mock.Mock(returncode=0, wait=lambda: 0), 8740)]): before = signal_now(); self.assertEqual(self.u.install(self.root, self.new, 8740, False), 0); signal_now(before)
        self.assertEqual(out.getvalue().splitlines(), ["", "Installing version 1.1.0. Keep this window open.", "Step 1 of 3: saving a copy of the version you have", "Step 2 of 3: copying the new files", "Step 3 of 3: starting the new version"])
    def test_install(self):
        for i in range(7): self.save("backups/Network_Scanner_backup_2026-01-0%d_10-00-00_before_update.zip" % (i + 1), "x")
        self.save("backups/Network_Scanner_backup_2025-01-01_10-00-00.zip", "mine"); os.chmod(os.path.join(self.root, "app", "main.py"), 0o400)
        said, code = self.install(self.new); self.assertEqual(([s["version"] for s in said], code), (["1.1.0"], 0)); now = self.now()
        self.assertEqual(now, {**{n: c for n, c in self.old.items() if n != "app/dropped.py"}, **self.new})
        self.assertTrue(os.path.exists(os.path.join(self.root, "data", "mine.json"))); left = sorted(os.listdir(os.path.join(self.root, "backups"))); self.assertEqual((len(left), left[0], left[1][23:33]), (6, "Network_Scanner_backup_2025-01-01_10-00-00.zip", "2026-01-03"))
    def test_put_back(self):
        """A version that does not start, and a file that can't be written halfway, both give the old version back."""
        said, code = self.install({**self.new, "app/main.py": b"raise SystemExit(3)", "extra/new.txt": b"x"}); self.assertEqual(([s.get("version") for s in said], code), ([None, "1.0.0"], 0)); self.assertEqual(self.now(), self.old)
        real = self.u._write
        def broken(files, root, *one):
            if root == self.root: marks.append(self.u.UNFINISHED in files or os.path.exists(os.path.join(root, self.u.UNFINISHED)))
            if root == self.root and files.get("app/VERSION.txt") == self.new["app/VERSION.txt"]: real(dict(list(files.items())[:1]), root); raise PermissionError("in use")
            real(files, root, *one)
        marks = []
        with mock.patch.object(self.u, "_write", broken): said, code = self.install(self.new)
        self.assertEqual(([s["version"] for s in said], code), (["1.0.0"], 0)); self.assertEqual(self.now(), self.old)
        self.assertGreater(len(marks), 2); self.assertTrue(all(marks))  # every change to the folder happens while the launcher could undo it
    def test_launcher(self):
        """The launcher knows the names that the updater uses."""
        with open(os.path.join(self.ROOT, "Network Scanner.bat")) as f: text = f.read()
        self.assertIn('if exist "%s"' % self.u.UNFINISHED, text); self.assertIn("\\busy", text); self.assertIn("\\old\\app", text); self.assertTrue(text.isascii())
    @unittest.skipIf(os.name == "nt", "needs a real Python in the pretend install, so tools/update_check.py does this on Windows")
    def test_hand_over(self):
        """With a newer Python, a copy of the old version finishes the update, or puts app and python back together."""
        new = {**self.new, "python/python.exe": b"new", "python/added.py": b"x"}; temp = os.path.join(os.path.dirname(self.root), "temp"); os.mkdir(temp)
        for files, version, after in ((new, "1.1.0", {**{n: c for n, c in self.old.items() if n not in ("app/dropped.py", "python/gone.py")}, **new}), ({**new, "app/main.py": b"raise SystemExit(3)"}, "1.0.0", self.old)):
            self.u._put(self.old, self.root); before = signal_now()
            with mock.patch.object(tempfile, "tempdir", temp), mock.patch("builtins.print"):
                try: self.assertEqual(self.u.install(self.root, files, 8737, False), 0)
                finally: signal_now(before)
                end = time.time() + 60; said = {}
                while said.get("version") != version and time.time() < end:
                    time.sleep(0.2); port, said = next(((p, h) for p, h in ((p, self.u._hello(p)) for p in self.u.PORTS) if h.get("folder") == os.path.join(self.root, "data")), (0, {}))
                while os.path.exists(os.path.join(self.root, self.u.UNFINISHED)) and time.time() < end: time.sleep(0.1)  # it goes just after the app answers
                self.assertEqual((said.get("version"), self.now()), (version, after))
                urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/api/quit" % port, b"{}", {"X-Network-Scanner": "1"})).read()
                while not all(os.path.exists(os.path.join(temp, x, "done")) for x in os.listdir(temp)) and time.time() < end: time.sleep(0.2)
                time.sleep(1); self.u.clean(); self.assertEqual(os.listdir(temp), [])
    def test_open_connections(self):
        """A connection the browser keeps open must not reach the old version after it stopped."""
        import http.client
        app = App(os.path.join(self.root, "app"), os.path.join(self.root, "data"), "1.0.0"); server = Server(("127.0.0.1", 0), type("H", (Handler,), {"app": app})); threading.Thread(target=server.serve_forever, daemon=True).start()
        page = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5); page.request("GET", "/api/hello"); page.getresponse().read(); server.stop(); page.auto_open = 0
        with self.assertRaises((OSError, http.client.HTTPException)): page.request("GET", "/api/hello"); page.getresponse()
        for error, stopping, shown in ((BrokenPipeError(10058, "x"), True, False), (BrokenPipeError(10058, "x"), False, True), (ConnectionResetError(10054, "x"), False, True), (KeyError("x"), True, True)):
            server.stopping = stopping
            with mock.patch("sys.stderr", io.StringIO()) as said:
                try: raise error
                except Exception: server.handle_error(None, ("127.0.0.1", 1))
            self.assertEqual("Traceback" in said.getvalue(), shown)
    def test_request(self):
        """The request backs up the data and closes the app to everything else, but not during a scan."""
        app = App(os.path.join(self.root, "app"), os.path.join(self.root, "data"), "1.0.0")
        with mock.patch.object(self.u, "download", return_value=self.new) as download:
            app.refreshing = True; self.assertRaisesRegex(StoreError, "scan is finished", app.install_update, "1.1.0"); download.assert_not_called(); app.refreshing = False
            with mock.patch.object(app.backups, "make", side_effect=StoreError("full")): self.assertRaises(StoreError, app.install_update, "1.1.0")
            self.assertEqual((app.closed, app.update), ("", None)); app.install_update("1.1.0"); self.assertTrue(app.closed); self.assertEqual(app.update, self.new)
            self.assertEqual([b["before"] for b in app.backups.list()], ["an update"]); self.assertRaises(StoreError, app.install_update, "1.1.0")
class Release(unittest.TestCase):
    """build.py, Setup.bat and tools/check_release.py. A small made-up package stands in for Python."""
    ROOT = os.path.dirname(HERE)
    def setUp(self):
        sys.path[:0] = [self.ROOT, os.path.join(self.ROOT, "tools")]; self.addCleanup(lambda: [sys.path.remove(x) for x in (self.ROOT, os.path.join(self.ROOT, "tools"))])
        import build, check_release
        self.build, self.check, self.dir = build, check_release, tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir)
        package = os.path.join(self.dir, "p.nupkg")
        with zipfile.ZipFile(package, "w") as z:
            for name in ("tools/python.exe", "tools/Lib/ssl.py", "tools/Lib/__pycache__/ssl.pyc", "tools/Lib/test/a.py", "tools/include/a.h", "python.nuspec"): z.writestr(name, name)
        with mock.patch.object(build, "PYTHON_SHA256", hashlib.sha256(open(package, "rb").read()).hexdigest()), mock.patch.object(build.re, "search", return_value=mock.Mock(group=lambda n: "%s - %s" % tuple(build.version_and_date()))), mock.patch("builtins.print"):
            build.main(self.dir, package)
        self.zips = [os.path.join(self.dir, "Network-Scanner-%s-%s.zip" % (build.version_and_date()[0], kind)) for kind in ("full", "app-only")]
        with zipfile.ZipFile(package) as z: self.python = dict(build.python_files(z))
    def test_one_place(self):
        """Setup.bat and build.py read the same file, so the version, SHA-256 and parts left out can't differ."""
        with open(os.path.join(self.ROOT, "tools", "python-package.json"), encoding="utf-8") as f: package = json.load(f)
        self.assertEqual((self.build.PYTHON_VERSION, self.build.PYTHON_SHA256, list(self.build.SKIP_LIB)), (package["version"], package["sha256"], package["leaveOut"]))
        for name in ("build.py", "tools/setup-windows.ps1"):
            with open(os.path.join(self.ROOT, name), encoding="utf-8") as f: text = f.read()
            self.assertIn("python-package.json", text); self.assertNotIn(package["version"], text); self.assertNotIn(package["sha256"], text)
            for part in package["leaveOut"]: self.assertNotIn(part, text)
    def test_python_mark(self):
        with open(os.path.join(APP, "PYTHON.txt")) as f: self.assertEqual(f.read().strip(), self.build.python_mark())
    def test_zips(self):
        full, small = (zipfile.ZipFile(z).namelist() for z in self.zips)
        self.assertEqual([x for x in full if "/python/" in x], ["Network Scanner/python/python.exe", "Network Scanner/python/Lib/ssl.py"])
        self.assertEqual({x.split("/")[1] for x in full}, {"app", "data", "python", "Network Scanner.bat", "README.md", "CHANGELOG.md"})
        self.assertEqual({x.split("/")[0] for x in small}, {"app", "Network Scanner.bat", "README.md", "CHANGELOG.md"})
    def test_check(self):
        """Anything that isn't the app or Python stops a release."""
        allowed = {x for x in zipfile.ZipFile(self.zips[1]).namelist()} | {"Setup.bat"}; full, small = self.zips
        self.assertEqual(self.check.problems(full, "Network Scanner/", allowed, self.python) + self.check.problems(small, "", allowed, self.python), [])
        for path, top, names in ((full, "Network Scanner/", ("data/scans/a.json", "backups/a.zip", "list.xlsx", "app/devices.json", "python/extra.py", "Setup.bat")), (small, "", ("data/settings.json", "app/list.xlsx", "Setup.bat"))):
            with zipfile.ZipFile(path, "a") as z:
                for name in names: z.writestr(top + name, "x")
            self.assertEqual(len(self.check.problems(path, top, allowed, self.python)), len(names))
    def test_notes(self):
        self.assertTrue(self.check.notes("1.14.1").startswith("- ")); self.assertNotIn("## ", self.check.notes("1.14.1")); self.assertNotIn("column headings", self.check.notes("1.14.1"))
if __name__ == "__main__": unittest.main()
