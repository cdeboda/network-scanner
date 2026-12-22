"""Run a scan in background threads and hand out live results."""
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime

from . import fingerprint as fp
from . import osnet
from .netutil import contains, count, fmt_mac, int_ip, ip_int, merge, parse_ranges, range_text
from .rules import model_from

FALLBACK_PORTS = (80, 443, 445, 22, 9100)
WIDE_PORTS = (80, 443, 22, 23, 53, 81, 88, 135, 139, 445, 515, 554, 631, 1900, 2869, 3389,
              4352, 5000, 5001, 5357, 8000, 8008, 8080, 8443, 8888, 9100, 41795)
PORT_NAMES = {22: "SSH", 23: "Telnet", 80: "HTTP", 443: "HTTPS", 445: "SMB", 515: "Printer",
              554: "Video stream", 3389: "Remote Desktop", 4352: "PJLink", 5000: "Web/other",
              5001: "Web/other", 8080: "HTTP alt", 8443: "HTTPS alt", 9100: "Printer",
              41794: "Crestron", 41795: "Crestron console"}
WEB_PORTS = ((443, True), (80, False), (8443, True), (8080, False))
PROXY_LIMIT = 4
STALL_SECONDS = 45


def label_for(value, static, dhcp):
    if contains(static, value):
        return "Static"
    if contains(dhcp, value):
        return "DHCP"
    return ""


class Scan:
    def __init__(self, request, settings, identify):
        """identify(host) fills in vendor, device type and model."""
        self.ranges = merge(parse_ranges(request["range"]))
        self.total = count(self.ranges)
        self.static = parse_ranges(request.get("static"))
        self.dhcp = parse_ranges(request.get("dhcp"))
        self.settings, self.identify = settings, identify
        self.thorough = bool(request.get("thorough"))
        self.started = datetime.now()
        self.id = self.started.strftime("%Y%m%d-%H%M%S-") + "%03d" % (self.started.microsecond // 1000)
        self.meta = {"profile": request.get("profile", ""), "building": request.get("building", ""),
                     "kind": request.get("kind", "custom"), "range": range_text(self.ranges),
                     "ranges": self.ranges, "thorough": self.thorough}
        self.state, self.phase, self.error = "running", "Looking for devices", ""
        self.checked, self.described = 0, 0
        self.hosts, self.versions, self.version = {}, {}, 0
        self.removed, self.notes = {}, []
        self.finished = None
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.nics = osnet.adapters()
        # Names can hang for a long time on Windows, so they get their own threads.
        self.names = ThreadPoolExecutor(16, "names")
        self.thread = threading.Thread(target=self._run, daemon=True)

    # --- results -----------------------------------------------------------
    def snapshot(self, since=0):
        with self.lock:
            return {"id": self.id, "state": self.state, "phase": self.phase, "error": self.error,
                    "checked": self.checked, "total": self.total, "found": len(self.hosts),
                    "described": self.described, "version": self.version, "notes": list(self.notes),
                    "meta": self.meta, "started": self.started.isoformat(timespec="seconds"),
                    "hosts": [h for ip, h in self.hosts.items() if self.versions[ip] > since],
                    "removed": [ip for ip, v in self.removed.items() if v > since]}

    def record(self):
        with self.lock:
            hosts = sorted(self.hosts.values(), key=lambda h: ip_int(h["ip"]))
            return dict(self.meta, id=self.id, state=self.state, notes=list(self.notes),
                        checked=self.checked, total=self.total,
                        started=self.started.isoformat(timespec="seconds"),
                        finished=(self.finished or datetime.now()).isoformat(timespec="seconds"),
                        hosts=hosts)

    def _put(self, host):
        with self.lock:
            self.version += 1
            self.hosts[host["ip"]] = host
            self.versions[host["ip"]] = self.version

    # --- work --------------------------------------------------------------
    def _nic_for(self, value):
        for nic in self.nics:
            if nic["first"] <= value <= nic["last"]:
                return nic
        return None

    def _addresses(self):
        for first, last in self.ranges:
            yield from range(first, last + 1)

    def _run(self):
        try:
            self._sweep()
            self.state = "cancelled" if self.stop.is_set() else "done"
        except Exception as error:  # keep whatever was found
            self.error = str(error) if type(error) is RuntimeError else "%s: %s" % (type(error).__name__, error)
            self.state = "error"
        finally:
            self.finished = datetime.now()
            self.names.shutdown(wait=False, cancel_futures=True)

    def _sweep(self):
        local = [a for a in self.ranges if self._nic_for(a[0]) and self._nic_for(a[1])]
        if not self.nics:
            self.notes.append("This computer has no active network connection.")
        elif len(local) < len(self.ranges):
            self.notes.append("This computer is not connected directly to all of this range, so MAC "
                              "addresses and manufacturers will be missing for devices outside its own network.")
        workers = max(1, min(256, int(self.settings["workers"])))
        details = ThreadPoolExecutor(max(4, workers // 2), "details")
        pending = []
        try:
            missed = self._pass(self._addresses(), False, workers, details, pending)
            if self.thorough and missed and not self.stop.is_set():
                self.phase, self.checked = "Rechecking addresses that did not answer", self.total - len(missed)
                self._pass(missed, True, workers, details, pending)
            self.phase = "Collecting device details"
            for job in pending:
                job.result()
        finally:
            details.shutdown(wait=True, cancel_futures=True)
        self._drop_proxy_answers()

    def _pass(self, addresses, second, workers, details, pending):
        missed, source, gate = [], iter(addresses), threading.Lock()

        def work():
            while not self.stop.is_set():
                with gate:
                    value = next(source, None)
                if value is None:
                    return
                host = None
                try:
                    host = self._discover(value, second)
                finally:
                    with self.lock:
                        self.checked += 1
                if host:
                    self.identify(host)
                    self._put(host)
                    with gate:
                        pending.append(details.submit(self._describe, host))
                else:
                    with gate:
                        missed.append(value)

        failures = []

        def guarded():
            try:
                work()
            except Exception as error:
                failures.append(error)
                self.stop.set()

        threads = [threading.Thread(target=guarded, daemon=True) for _ in range(min(workers, self.total))]
        for thread in threads:
            thread.start()
        self._wait(threads)
        if failures:
            raise failures[0]
        return sorted(missed)

    def _wait(self, threads):
        """Wait for the workers, but not forever if the system never answers one."""
        limit = STALL_SECONDS + int(self.settings["pingTimeout"]) * int(self.settings["pingAttempts"]) / 1000
        before, since = -1, time.monotonic()
        while any(thread.is_alive() for thread in threads):
            time.sleep(0.05)
            if self.checked != before:
                before, since = self.checked, time.monotonic()
            elif time.monotonic() - since > (10 if self.stop.is_set() else limit):
                self.stop.set()
                raise RuntimeError("This computer stopped answering network checks. The devices found so "
                                   "far were kept. Restart Network Scanner and scan again.")

    def _discover(self, value, second):
        ip, conf = int_ip(value), self.settings
        nic = self._nic_for(value)
        ttl = rtt = None
        mac, how = "", ""
        for attempt in range(1 if second else max(1, int(conf["pingAttempts"]))):
            if attempt:
                time.sleep(0.075)
            answered, ttl, rtt = osnet.ping(ip, 1200 if second else int(conf["pingTimeout"]))
            if answered:
                how = "Ping"
                break
            if self.stop.is_set():
                return None
        if nic:
            # Any device on this network segment must answer ARP, even when it ignores ping.
            mac = nic["mac"] if ip == nic["ip"] else osnet.arp(ip, bool(how))
            if mac and not how:
                how = "ARP"
        elif not how:
            ports = WIDE_PORTS if second else FALLBACK_PORTS
            wait = 650 if second else int(conf["fallbackTimeout"])
            if fp.any_port(ip, ports, wait / 1000):
                how = "Open port"
        if not how:
            return None
        return {"ip": ip, "mac": mac, "ttl": ttl, "rtt": rtt, "foundBy": how,
                "range": label_for(value, self.static, self.dhcp), "ports": [], "portNames": "",
                "web": "", "hostname": "", "nameSource": "", "netbios": "", "title": "", "server": "",
                "realm": "", "cert": "", "banner": "", "pjlink": "", "maker": "", "pjModel": "",
                "upnpModel": "", "announced": "", "services": "",
                "model": "", "self": bool(nic and ip == nic["ip"]), "complete": False}

    def _describe(self, first):
        """Collect the slower details for one device."""
        host, ip, conf = dict(first), first["ip"], self.settings
        try:
            if self.stop.is_set():
                return
            name = self.names.submit(fp.dns_name, ip)
            ports = fp.open_ports(ip, conf["portList"], int(conf["tcpTimeout"]) / 1000)
            host["ports"] = ports
            host["portNames"] = ", ".join(
                "%d %s" % (p, PORT_NAMES[p]) if p in PORT_NAMES else str(p) for p in ports)
            wait, pj_name, bonjour = int(conf["webTimeout"]) / 1000, "", ""
            for port, secure in WEB_PORTS:
                if port in ports and not self.stop.is_set():
                    host["web"] = host["web"] or "%s://%s%s/" % (
                        "https" if secure else "http", ip, "" if port in (80, 443) else ":%d" % port)
                    if host["title"] and (host["cert"] or not secure):
                        continue
                    for key, text in fp.web(ip, port, secure, wait).items():
                        host[key] = host[key] or text
            netbios, other_mac = fp.netbios(ip, 0.8)
            host["netbios"] = netbios
            if not host["mac"] and fmt_mac(other_mac):
                host["mac"] = fmt_mac(other_mac)
            if conf["askDevices"] and not self.stop.is_set():
                texts = [fp.greeting(ip, port, 1.2) for port in (23, 22) if port in ports]
                host["banner"] = " | ".join(t for t in texts if t)
                if 4352 in ports:
                    info = fp.pjlink(ip, 2)
                    host["pjlink"], host["maker"] = info.get("pjlink", ""), info.get("maker", "")
                    host["pjModel"], pj_name = info.get("model", ""), info.get("name", "")
                heard, described = fp.announced(ip, 1.2), fp.upnp(ip, 1.5)
                host["services"] = heard["services"]
                host["announced"] = heard["name"] or described["name"]
                host["maker"] = host["maker"] or described["maker"]
                host["upnpModel"], bonjour = described["model"], heard["host"]
            try:
                dns = name.result(timeout=6)
            except FutureTimeout:
                dns = ""
            for text, source in ((dns, "DNS"), (netbios, "Windows name"), (pj_name, "PJLink"),
                                 (bonjour, "Announced")):
                if text:
                    host["hostname"], host["nameSource"] = text, source
                    break
            host["model"] = model_from(host)
        except Exception as error:  # one odd device must not end the scan
            host["problem"] = "%s: %s" % (type(error).__name__, error)
        finally:
            host["complete"] = not self.stop.is_set()
            self.identify(host)
            self._put(host)
            with self.lock:
                self.described += 1

    def _drop_proxy_answers(self):
        """Some routers answer ARP for every address. Remove those false devices."""
        silent = [h for h in self.hosts.values() if h["foundBy"] == "ARP" and not h["ports"]
                  and not h["hostname"]]
        shared = {mac for mac, n in Counter(h["mac"] for h in silent).items() if n >= PROXY_LIMIT}
        fakes = [h["ip"] for h in silent if h["mac"] in shared]
        if fakes:
            with self.lock:
                self.version += 1
                for ip in fakes:
                    del self.hosts[ip]
                    self.removed[ip] = self.version
                self.notes.append(
                    "%d addresses were left out because one device (%s) answered for all of them. "
                    "That is usually a router, not real devices." % (len(fakes), ", ".join(sorted(shared))))
