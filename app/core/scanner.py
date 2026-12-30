"""Run a scan in background threads and hand out live results."""
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime

from . import fingerprint as fp
from . import osnet
from .netutil import contains, count, fmt_mac, int_ip, ip_int, merge, norm_mac, parse_ranges, range_text, subtract
from .rules import model_from, nest_serial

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


def range_list(ranges):
    return [value for first, last in ranges for value in range(first, last + 1)]


def label_for(value, static, dhcp):
    if contains(static, value):
        return "Static"
    if contains(dhcp, value):
        return "DHCP"
    return ""


class Scan:
    def __init__(self, request, settings, identify):
        """identify(host) fills in vendor, device type and model."""
        asked, self.skip = merge(parse_ranges(request["range"])), parse_ranges(request.get("skip"))
        self.ranges = subtract(asked, self.skip)  # skipped addresses are never contacted
        self.total = count(self.ranges)
        skipped = count(asked) - self.total
        self.static = parse_ranges(request.get("static"))
        self.dhcp = parse_ranges(request.get("dhcp"))
        self.settings, self.identify = settings, identify
        self.thorough = bool(settings.get("extraCheck"))
        self.started = datetime.now()
        self.id = self.started.strftime("%Y%m%d-%H%M%S-") + "%03d" % (self.started.microsecond // 1000)
        self.meta = {"profile": request.get("profile", ""), "building": request.get("building", ""),
                     "kind": request.get("kind", "custom"), "range": range_text(asked),
                     "ranges": self.ranges, "skipped": skipped, "thorough": self.thorough}
        self.state, self.phase, self.error = "running", "Looking for devices", ""
        self.checked, self.described = 0, 0
        self.hosts, self.versions, self.version = {}, {}, 0
        self.removed, self.notes = {}, []
        if skipped:
            self.notes.append("%s on this profile's skip list %s not contacted." % (
                "1 address" if skipped == 1 else format(skipped, ",") + " addresses", "was" if skipped == 1 else "were"))
        self.finished, self.saved, self.filed = None, False, threading.Event()
        self.step, self.bar = [0, 0], (0, 0.6)
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.nics = osnet.adapters()
        # Names can hang for a long time on Windows, so they get their own threads.
        self.names = ThreadPoolExecutor(16, "names")
        self.shouts, self.shouting = {}, threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True)

    # --- results -----------------------------------------------------------
    def snapshot(self, since=0):
        with self.lock:
            return {"id": self.id, "state": self.state, "phase": self.phase, "error": self.error,
                    "checked": self.checked, "total": self.total, "found": len(self.hosts),
                    "described": self.described, "progress": round(self.progress(), 3), "version": self.version, "notes": list(self.notes),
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

    def _shout(self, kind, ip):
        """What a device said to a question for its whole network. Each network is asked once a scan."""
        value = ip_int(ip)
        nic = self._nic_for(value)
        # A network-wide question also reaches the addresses to skip, so with any of those it is not asked.
        if not nic or self.stop.is_set() or any(a <= nic["last"] and b >= nic["first"] for a, b in self.skip):
            return {}
        with self.shouting:
            key = (kind, nic["ip"])
            if key not in self.shouts:
                self.shouts[key] = box = {"done": threading.Event(), "heard": {}}

                def ask():
                    try:
                        box["heard"] = fp.shout(nic, kind, 2.5)
                    finally:
                        box["done"].set()
                threading.Thread(target=ask, daemon=True).start()
            box = self.shouts[key]
        box["done"].wait(4)
        return box["heard"].get(ip, {})

    # --- work --------------------------------------------------------------
    def _nic_for(self, value):
        for nic in self.nics:
            if nic["first"] <= value <= nic["last"]:
                return nic
        return None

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
        if local and len(local) == len(self.ranges):
            workers = min(256, workers * 2)  # waiting for a MAC lookup costs almost nothing
        details = ThreadPoolExecutor(max(4, min(64, workers // 2)), "details")
        self.pings = ThreadPoolExecutor(workers, "pings")
        pending = []

        def look(addresses, stage, phase, base, span):
            self.phase, self.bar = phase, (base, span)
            return self._pass(addresses, stage, workers, details, pending)

        try:
            share = 0.45 if self.thorough else 0.6
            missed = look(range_list(self.ranges), "first", "Looking for devices", 0, share)
            near = [v for v in missed if self._nic_for(v)]
            if near and not self.stop.is_set():
                # A sleeping phone or a weak Wi-Fi link can miss one question. Always ask again.
                still = look(near, "recheck", "Asking silent addresses again", share, 0.25)
                missed = sorted(set(missed) - set(near) | set(still))
            if self.thorough and missed and not self.stop.wait(3):
                look(missed, "thorough", "Trying harder on silent addresses", share + 0.25, 0.85 - share - 0.25)
            self.phase, self.bar = "Collecting device details", None
            for job in pending:
                job.result()
        finally:
            details.shutdown(wait=True, cancel_futures=True)
            self.pings.shutdown(wait=False, cancel_futures=True)
        self._drop_proxy_answers()

    def progress(self):
        """How far along the scan is, from 0 to 1. Finding devices is the first 85%."""
        if self.bar:
            base, span = self.bar
            return base + span * (self.step[0] / self.step[1] if self.step[1] else 1)
        return 0.85 + 0.15 * (self.described / len(self.hosts) if self.hosts else 1)

    def _pass(self, addresses, stage, workers, details, pending):
        missed, source, gate = [], iter(addresses), threading.Lock()
        self.step = [0, len(addresses)]

        def work():
            while not self.stop.is_set():
                with gate:
                    value = next(source, None)
                if value is None:
                    return
                host = None
                try:
                    host = self._discover(value, stage)
                finally:
                    with self.lock:
                        self.step[0] += 1
                        self.checked += stage == "first"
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

        threads = [threading.Thread(target=guarded, daemon=True) for _ in range(min(workers, len(addresses)))]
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
            if self.step[0] != before:
                before, since = self.step[0], time.monotonic()
            elif time.monotonic() - since > (10 if self.stop.is_set() else limit):
                self.stop.set()
                raise RuntimeError("This computer stopped answering network checks. The devices found so "
                                   "far were kept. Restart Network Scanner and scan again.")

    def _ping(self, ip, attempts, timeout):
        """Return (ttl, round trip) or None."""
        for attempt in range(attempts):
            if attempt:
                time.sleep(0.075)
            answered, ttl, rtt = osnet.ping(ip, timeout)
            if answered:
                return ttl, rtt
            if self.stop.is_set():
                break
        return None

    def _discover(self, value, stage):
        ip, conf = int_ip(value), self.settings
        nic, first = self._nic_for(value), stage == "first"
        wait = int(conf["pingTimeout"]) if first else max(1200, int(conf["pingTimeout"]))
        attempts = max(1, int(conf["pingAttempts"])) if first else 1
        mac, pong, opened = "", None, False
        if nic and ip == nic["ip"]:
            mac, pong = nic["mac"], self._ping(ip, 1, wait)
        elif nic and osnet.live_arp():
            # Every device on this network segment must answer a MAC lookup, even one that ignores
            # ping, so a silent address needs no ping. Later rounds ask both ways at once.
            asked = None if first else self.pings.submit(self._ping, ip, attempts, wait)
            mac = osnet.arp(ip)
            if asked:
                pong = asked.result(timeout=30)
                mac = mac or (osnet.arp(ip, True) if pong else "")
            elif mac or not osnet.live_arp():
                pong = self._ping(ip, 1 if mac else attempts, wait)
                mac = mac or osnet.arp(ip, bool(pong))
        else:
            pong = self._ping(ip, attempts, wait)
            if nic:
                mac = osnet.arp(ip, bool(pong))
            elif not pong:
                opened = fp.any_port(ip, FALLBACK_PORTS if first else WIDE_PORTS,
                                     (int(conf["fallbackTimeout"]) if first else 650) / 1000)
        how = "Ping" if pong else "ARP" if mac else "Open port" if opened else ""
        if not how:
            return None
        ttl, rtt = pong or (None, None)
        return {"ip": ip, "mac": mac, "ttl": ttl, "rtt": rtt, "foundBy": how,
                "range": label_for(value, self.static, self.dhcp), "ports": [], "portNames": "",
                "web": "", "hostname": "", "nameSource": "", "netbios": "", "title": "", "server": "",
                "realm": "", "cert": "", "banner": "", "pjlink": "", "maker": "", "pjModel": "",
                "upnpModel": "", "smartHome": False, "rokuTv": False, "asked": "", "announced": "", "services": "",
                "model": "", "firmware": "", "serial": "", "self": bool(nic and ip == nic["ip"]), "complete": False}

    def _describe(self, first):
        """Collect the slower details for one device, a few questions at a time."""
        host, ip, conf = dict(first), first["ip"], self.settings
        # Three at once is quick without overwhelming a small processor in an AV device.
        asks = ThreadPoolExecutor(3, "asks")
        try:
            if self.stop.is_set():
                return
            name = self.names.submit(fp.dns_name, ip)
            polite = conf["askDevices"]
            netbios = asks.submit(fp.netbios, ip, 0.8)
            heard = asks.submit(fp.announced, ip, 1.2) if polite else None
            ports = fp.open_ports(ip, conf["portList"], int(conf["tcpTimeout"]) / 1000)
            host["ports"] = ports
            host["portNames"] = ", ".join(
                "%d %s" % (p, PORT_NAMES[p]) if p in PORT_NAMES else str(p) for p in ports)
            page = asks.submit(self._pages, ip, ports)
            described = asks.submit(fp.upnp, ip, 1.5) if polite else None
            vendor = first.get("vendor") or ""
            smart = asks.submit(fp.tplink, ip, 1.8) if polite and re.search(r"\bTP-?Link\b", vendor, re.I) else None
            unifi = asks.submit(self._shout, "ubiquiti", ip) if polite and re.search(r"\bUbiquiti\b", vendor, re.I) else None
            google = asks.submit(fp.google_device, ip, 2) if polite and re.search(r"\b(Google|Nest Labs|NVIDIA)\b", vendor, re.I) else None
            greetings = [(p, asks.submit(fp.greeting, ip, p, 1.2)) for p in (23, 22) if polite and p in ports]
            projector = asks.submit(fp.pjlink, ip, 2) if polite and 4352 in ports else None

            host["netbios"], other_mac = netbios.result()
            if not host["mac"] and fmt_mac(other_mac):
                host["mac"] = fmt_mac(other_mac)
            host.update(page.result())
            texts = {p: job.result() for p, job in greetings}
            info = projector.result() if projector else {}
            heard = heard.result() if heard else dict(fp.SILENT)
            described = described.result() if described else {"name": "", "maker": "", "model": ""}
            if polite and not heard["name"]:
                loud = self._shout("names", ip)
                heard = {k: heard[k] or loud.get(k, "") for k in heard}
            how = []
            if smart:
                smart = smart.result()
                if not smart["model"]:
                    loud = self._shout("tplink", ip)
                    smart = dict(smart, **loud, how="the network-wide question") if loud else smart
                how.append("TP-Link: " + ("answered " + smart["how"] if smart["model"] else
                                               "no answer" + (", port 9999 is closed" if smart["how"] else "")))
            smart = smart or {"name": "", "model": ""}
            if unifi:
                unifi = unifi.result()
                host["firmware"], unifi = unifi.get("firmware", ""), unifi.get("model", "")
                how.append("Ubiquiti: " + ("answered the network-wide question" if unifi else "no answer"))
            if google:
                google = google.result()
                how.append("Google: " + (", ".join(t for t, yes in (("announces itself", heard["services"]),
                                                                  ("gives its details", google["name"] or google["model"])) if yes) or "no answer"))
            google = google or {"name": "", "model": ""}
            if re.search(r"\bNVIDIA\b", vendor, re.I):
                google.pop("firmware", None)  # a Shield answers with the version of its Google Cast program, not its own
            # Many Rokus have another company's network chip, so their own words count too.
            screen, brand = {"name": "", "model": ""}, re.search(
                r"\b(Roku|Samsung|Vizio)\b", " ".join((vendor, heard["name"], described["name"], described["maker"])), re.I)
            if polite and brand and not self.stop.is_set():
                brand = brand.group(1).title()
                screen = {"Roku": fp.roku, "Samsung": fp.samsung, "Vizio": fp.vizio}[brand](ip, 2)
                how.append(brand + ": " + ("gives its details" if screen["model"] else "no answer"))
            paper = {}
            if polite and ("_ipp._tcp" in heard["services"] or {515, 9100} & set(ports)) and not self.stop.is_set():
                paper = fp.printer(ip, 2)
                said = " ".join((vendor, heard["name"], heard["model"], host["title"]))
                if not paper["serial"] and {80, 443} & set(ports) and re.search(r"\bBrother\b", said, re.I):
                    page = fp.brother(ip, 2)
                    paper = {k: paper[k] or page[k] for k in paper}
            virtual = {}
            if polite and 443 in ports and re.search(r"\bVMware ESX|\bESXi\b", " ".join((host["cert"], host["title"])), re.I) and not self.stop.is_set():
                virtual = fp.vmware(ip, 2)
                how.append("VMware: " + ("gives its details" if virtual["model"] else "no answer"))
            host["firmware"] = host["firmware"] or smart.get("firmware") or screen.get("firmware") or paper.get("firmware") or google.get("firmware") or virtual.get("firmware") or heard["firmware"]
            serial = screen.get("serial") or paper.get("serial") or heard["serial"]
            if brand == "Samsung" and screen["model"] and not serial and not self.stop.is_set():
                serial = fp.samsung_serial(ip, 2)
            host["serial"] = "" if norm_mac(serial) and norm_mac(serial) == norm_mac(host["mac"]) else serial
            host["asked"] = ". ".join(how)
            if not self.stop.is_set():
                # Something was listening but said nothing: ask once more, on its own.
                if host["web"] and not any(host[k] for k in ("title", "server", "realm", "cert")):
                    host.update(self._pages(ip, ports))
                if projector and not info:
                    info = fp.pjlink(ip, 2)
                if texts.get(23) == "":
                    texts[23] = fp.greeting(ip, 23, 1.2)
            host["banner"] = " | ".join(t for t in texts.values() if t)
            host["pjlink"], host["pjModel"] = info.get("pjlink", ""), info.get("model", "")
            host["services"] = heard["services"]
            host["announced"] = heard["name"] or google["name"] or smart["name"] or screen["name"] or described["name"]
            host["maker"] = info.get("maker", "") or described["maker"] or (brand if screen["model"] else "")
            host["upnpModel"] = smart["model"] or screen["model"] or unifi or virtual.get("model") or heard["model"] or google["model"] or described["model"]
            host["smartHome"] = bool(smart["model"])
            host["rokuTv"] = bool(screen.get("tv"))
            try:
                dns = name.result(timeout=6)
            except FutureTimeout:
                dns = ""
            for text, source in ((dns, "DNS"), (host["netbios"], "Windows name"),
                                 (info.get("name", ""), "PJLink"), (heard["host"], "Announced")):
                if text:
                    host["hostname"], host["nameSource"] = text, source
                    break
            host["model"] = model_from(host)
            host["serial"] = host["serial"] or nest_serial(host)
        except Exception as error:  # one odd device must not end the scan
            host["problem"] = "%s: %s" % (type(error).__name__, error)
        finally:
            asks.shutdown(wait=False, cancel_futures=True)
            host["complete"] = not self.stop.is_set()
            self.identify(host)
            self._put(host)
            with self.lock:
                self.described += 1

    def _pages(self, ip, ports):
        """Read a device's web pages, one port after another."""
        found, wait = {"web": "", "title": "", "server": "", "realm": "", "cert": ""}, int(self.settings["webTimeout"]) / 1000
        for port, secure in WEB_PORTS:
            if port in ports and not self.stop.is_set():
                found["web"] = found["web"] or "%s://%s%s/" % (
                    "https" if secure else "http", ip, "" if port in (80, 443) else ":%d" % port)
                if found["title"] and (found["cert"] or not secure):
                    continue
                for key, text in fp.web(ip, port, secure, wait).items():
                    found[key] = found[key] or text
        return found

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
