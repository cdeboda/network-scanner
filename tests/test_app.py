"""python3 -I tests/test_app.py   (no network access needed)"""
import csv, http.server, io, json, os, socket, struct, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(os.path.dirname(HERE), "app")
sys.path[:0] = [APP, os.path.join(APP, "lib")]
from pingsweep import compare, export, fingerprint, netutil as n, scanner, vendors, workbook
from pingsweep.rules import Classifier
from pingsweep.server import App, Handler, Server
from pingsweep.store import Store, StoreError
from openpyxl import Workbook, load_workbook
DEF = os.path.join(APP, "defaults")
CLS = Classifier(json.load(open(os.path.join(DEF, "device_rules.json"), encoding="utf-8")))
WORDS = json.load(open(os.path.join(DEF, "settings.json")))["reservedWords"]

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
            with self.assertRaises(vendors.UpdateError): v.update()
            self.assertEqual(v.info(), before); self.assertFalse(os.path.exists(path))
            H.broken = False; self.assertEqual(v.update()["count"], 93000); self.assertEqual(vendors.Vendors(os.path.join(DEF, "vendors.tsv"), path).source, "downloaded")
        finally: vendors.SOURCES = old; srv.shutdown()

class Rules(unittest.TestCase):
    def test_types(self):
        t = lambda user=(), **k: CLS.device_type(host("1.1.1.1", **k), user)[0]
        self.assertEqual(t(vendor="Netgear", ports=[80, 5000]), "Network equipment"); self.assertEqual(t(ports=[5000]), "Unknown")
        self.assertEqual(t(vendor="SHURE INCORPORATED"), "Shure audio equipment"); self.assertEqual(t(hostname="EBE20F89"), "Epson projector")
        self.assertEqual(t(user=[{"field": "vendor", "contains": "shure", "type": "Mic"}], vendor="SHURE"), "Mic")
        self.assertIn("computer", t(vendor="LCFC(Hefei) Electronics Technology co., ltd"))

class Announce(unittest.TestCase):
    def serve(self, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); self.addCleanup(s.close)
        def run():
            q, who = s.recvfrom(9000); s.sendto(reply(q), who)
        threading.Thread(target=run, daemon=True).start(); return s.getsockname()[1]
    def test_bonjour(self):
        enc = lambda name: b"".join(bytes([len(p.encode())]) + p.encode() for p in name) + b"\0"
        rr = lambda owner, kind, body: enc(owner) + struct.pack(">HHIH", kind, 1, 9, len(body)) + body
        cast = ["_googlecast", "_tcp", "local"]; txt = b"\x05id=ab" + bytes([17]) + b"fn=Living Room TV"
        body = rr("1.0.0.127.in-addr.arpa".split("."), 12, enc(["tv", "local"])) + rr(cast, 12, enc(["Chromecast-ab"] + cast)) + rr(["Chromecast-ab"] + cast, 16, txt)
        got = fingerprint.announced("127.0.0.1", .4, self.serve(lambda q: struct.pack(">HHHHHH", 0x5053, 0x8400, 0, 3, 0, 0) + body))
        self.assertEqual(got, {"host": "tv.local", "name": "Living Room TV", "services": "_googlecast._tcp."})
        for junk in (b"", b"\xff" * 40, struct.pack(">HHHHHH", 0, 0, 0, 1, 0, 0) + b"\xc0\x0c"):
            self.assertEqual(fingerprint.announced("127.0.0.1", .2, self.serve(lambda q: junk))["name"], "")
        self.assertIn("Google Cast", CLS.device_type(host("1.1.1.1", **{"services": got["services"]}))[0])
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
        p = compare.with_previous(rec([host("1.1.1.1", "00-00-01-00-00-01"), host("1.1.1.9", "00-00-01-00-00-02"), host("1.1.1.4")]), old)
        self.assertEqual(p["changes"], {"1.1.1.9": "Was at 1.1.1.2", "1.1.1.4": "New"}); self.assertEqual([h["ip"] for h in p["gone"]], ["1.1.1.3"])
    def test_formula_safe(self):
        r = rec([host("1.1.1.1", title="=cmd|' /C calc'!A0", hostname="a\x07b")])
        cell = [c for c in load_workbook(io.BytesIO(export.scan_xlsx(r)))["Devices"][2] if c.value and "cmd" in str(c.value)][0]
        self.assertEqual(cell.data_type, "s"); self.assertIn("'=cmd", export.scan_csv(r).decode("utf-8-sig"))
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
        s._discover = lambda v, second: hang.wait(30) and None
        try: s.thread.start(); s.thread.join(8); self.assertFalse(s.thread.is_alive()); self.assertEqual(s.state, "error"); self.assertIn("kept", s.error)
        finally: scanner.STALL_SECONDS = old; hang.set()

class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp(); Handler.app = cls.app = App(APP, cls.data, "t"); cls.srv = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start(); cls.base = "http://127.0.0.1:%d" % cls.srv.server_port
    def call(self, path, body=None, **head):
        q = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), head if head else {"X-Ping-Sweep": "1"})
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
        self.assertEqual((s["state"], s["found"]), ("done", 1)); time.sleep(.3)
        for f in ("scan.xlsx", "scan.csv"): self.assertEqual(self.call("/api/export/%s/%s" % (sid, f))[0], 200)
        self.assertEqual(self.call("/api/compare/" + sid)[0], 400); self.assertEqual(json.loads(self.call("/api/state")[1])["scans"][0]["id"], sid)
    def test_store(self):
        self.assertEqual(self.call("/api/settings", {"workers": 0})[0], 400); self.assertEqual(self.call("/api/settings", {"ports": "80, x"})[0], 400)
        self.assertEqual(self.call("/api/profile/save", {"key": "../x", "profile": {"name": "a"}})[0], 400)
        self.assertEqual(self.call("/api/profile/save", {"profile": {"name": "Z", "buildings": [{"name": "B", "dhcp": "zzz"}]}})[0], 400)
        k = json.loads(self.call("/api/profile/save", {"profile": {"name": "CON", "buildings": [{"name": "B", "dhcp": "10.1.0.0/24, 10.2.0.5-9"}]}})[1])["key"]
        self.assertEqual(k, "profile-con"); self.assertEqual(self.call("/api/profile/delete", {"key": k})[0], 200)
        self.assertEqual(self.call("/api/corrections", {"items": [{"prefix": "0", "vendor": "x"}]})[0], 400)
if __name__ == "__main__": unittest.main()
