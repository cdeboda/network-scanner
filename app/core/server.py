"""The local web server behind the app window. It only accepts this computer."""
import json
import os
import re
import socket
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

import openpyxl

from . import compare, export, free, osnet, updates, workbook
from .backups import Backups
from .netutil import MAX_ADDRESSES, RangeError, all_private, contains, count, int_ip, ip_int, location_here, merge, parse_ranges, rest_of_block, subtract
from .devices import Devices
from .rules import Classifier, drop_program_names
from .scanner import Scan
from .store import LOOKS, Store, StoreError, read_json
from .vendors import RANDOM, UpdateError, Vendors

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}

IN_USE = "A file in the data folder is being used by another program, such as OneDrive, so this was not saved. Try again in a moment."
CHECK_LIMIT = 256  # addresses that Check now contacts at a time


class App:
    def __init__(self, app_dir, data_dir, version):
        self.app_dir, self.data_dir, self.version = app_dir, data_dir, version
        self.backups = Backups(os.path.join(os.path.dirname(data_dir), "backups"), data_dir)
        self.closed = ""  # why the app can't be used right now
        self.refreshing = False
        self.started = str(time.time_ns())  # so the page can tell when the app was started again
        self.release = None  # the last answer from GitHub about updates
        self.update = None  # the files of an update to install once the server has stopped
        self.step = {}  # what the installation of an update is doing, for the page
        self.lock, self.free_lock = threading.Lock(), threading.Lock()
        self.quit = threading.Event()
        self.open_data()

    def open_data(self):
        """Read the data folder, at the start and after a backup is restored."""
        data_dir, defaults = self.data_dir, os.path.join(self.app_dir, "defaults")
        self.store = Store(defaults, data_dir)
        self.vendors = Vendors(os.path.join(defaults, "vendors.tsv"), os.path.join(data_dir, "vendors.tsv"))
        self.classifier = Classifier(read_json(os.path.join(defaults, "device_rules.json")))
        self.devices = Devices(os.path.join(data_dir, "devices.json"), self.store.all_scans())
        self.live = None
        self.book, self.book_stamp, self.book_error = None, None, ""
        self.vendor_status = ""
        self.past, self.probed = (None, None), {}  # for Free IPs: what the scans say, and what Check now found since the start

    # --- backups --------------------------------------------------------------
    def restore(self, name):
        def reopen():
            self.open_data()
            self.state()  # what the page needs first
            self.known_devices(self.store.settings()["activeProfile"])

        with self.lock:
            if self.busy() or self.live and not self.live.filed.is_set():
                raise StoreError("Wait until the scan is finished, then restore the backup.")
            store, devices = self.store, self.devices
            self.closed = "A backup is being restored. Try again in a moment."
            try:
                with store.lock, devices.lock:
                    saved = self.backups.restore(name, store, reopen)
            except OSError:  # today's data could not be put back yet, and will be at the next start
                self.closed = "Your data could not be put back yet, because another program is using it. It is safe. " \
                    "Quit Network Scanner, close programs that use its folder, then start it again."
                raise StoreError(self.closed)
            except BaseException:
                self.closed = ""
                raise
            self.closed = ""
        return {"saved": saved}

    # --- updates ---------------------------------------------------------------
    def newest(self, again):
        """What GitHub says about the newest release. The check at the start is made once while the app runs."""
        if again or not self.release:
            self.release = updates.check(os.path.dirname(self.app_dir), self.version)
        return self.release

    def install_update(self, wanted):
        """Download the release that was shown and back up the data. main.py installs it after the server stops."""
        root = os.path.dirname(self.app_dir)
        idle = "Wait until the scan is finished, then install the update."
        if self.busy():
            raise StoreError(idle)

        def tell(kind, done, size):
            self.step = {"step": kind, "done": done, "size": size}

        self.step = {}
        files = updates.download(root, self.version, wanted, tell)  # the app can still be used during this
        with self.lock:
            if self.closed or self.update:
                raise StoreError(self.closed or "The update is already being installed.")
            if self.busy() or self.live and not self.live.filed.is_set():
                raise StoreError(idle)
            self.closed = "An update is being installed. The app starts again in a moment."
            self.step = {"step": "backup"}
            try:
                with self.store.lock, self.devices.lock:  # not while a change is being saved
                    self.backups.make(self.store, updates.BACKUP)
            except BaseException:
                self.closed = ""
                raise
            self.update = files

    # --- identification -------------------------------------------------------
    def identifier(self, profile_key):
        corrections = self.store.corrections()
        rules = self.store.profiles().get(profile_key, {}).get("rules", []) + [dict(r, why="Your global rule") for r in self.store.global_rules()]
        names = self.classifier.shared_names(self.store.settings()["typeNames"])

        def identify(host):
            drop_program_names(host)
            host["vendor"], host["typeOverride"] = self.vendors.lookup(host["mac"], corrections)
            host["type"], host["typeWhy"] = self.classifier.device_type(host, rules, names, profile_key)
            return self.devices.label(host, profile_key)
        return identify

    def record(self, scan_id):
        """A saved scan, relabelled with today's manufacturer list, rules, names and notes."""
        live = self.live
        if live and live.id == scan_id and live.state != "running":
            live.filed.wait(10)  # it is being saved right now
        record = live.record() if live and live.id == scan_id and not live.saved else self.store.scan(scan_id)
        identify = self.identifier(record.get("profileKey", ""))
        likely = self.devices.likely_same(record.get("profileKey", ""))
        record["hosts"] = [identify(dict(h)) for h in record["hosts"]]
        for host in record["hosts"]:
            host["likely"] = likely.get(host["id"])
        return record

    # --- scanning ---------------------------------------------------------------
    def skip_list(self, profile_key):
        """Addresses this profile must never contact. A profile that can't be read stops the scan."""
        profiles = self.store.profiles()
        # A damaged file may be the very profile that is missing here.
        profile = profiles.get(profile_key) or next((p for p in profiles.values() if profile_key and p.get("problem")), {})
        if profile.get("problem"):
            raise StoreError("This profile's file has a problem, so its list of addresses to skip can't be read. "
                             "Fix it under Settings, Profiles first. " + profile["problem"])
        return profile.get("skip", "")

    def check(self, text, skip=""):
        asked = merge(parse_ranges(text))
        if not asked:
            raise RangeError("Enter a network or an address range.")
        ranges = subtract(asked, parse_ranges(skip))
        if not ranges:
            raise RangeError("Every address in this range is on this profile's list of addresses to skip.")
        nics = osnet.adapters()
        direct = [n for n in nics if any(n["first"] <= a and b <= n["last"] for a, b in ranges)]
        whole = all(any(n["first"] <= a and b <= n["last"] for n in nics) for a, b in ranges)
        total = count(ranges)
        return {"total": total, "private": all_private(ranges), "tooMany": total > MAX_ADDRESSES,
                "skipped": count(asked) - total,
                "connected": "yes" if whole else "part" if direct else "no",
                "adapter": direct[0]["name"] if direct else "", "adapterIp": direct[0]["ip"] if direct else "",
                "ranges": [[int_ip(a), int_ip(b)] for a, b in ranges]}

    def start(self, body):
        body["skip"] = self.skip_list(body.get("profileKey", ""))
        info = self.check(body.get("range"), body["skip"])
        if info["tooMany"]:
            raise StoreError("That is %s addresses. Scan no more than %s at a time."
                             % (format(info["total"], ","), format(MAX_ADDRESSES, ",")))
        if (info["total"] > 4096 or not info["private"]) and not body.get("confirmed"):
            return {"confirm": info}
        with self.lock:
            if self.busy():
                raise StoreError("A scan is already running.")
            key = body.get("profileKey", "")
            profile = self.store.profiles().get(key, {})
            body["profile"] = profile.get("name", "")
            scan = Scan(body, self.store.scan_settings(), self.identifier(key))
            scan.meta["profileKey"] = key
            self.live = scan
            scan.thread.start()
            threading.Thread(target=self.finish, args=(scan,), daemon=True).start()
        return {"id": scan.id}

    def busy(self):
        return self.refreshing or bool(self.live and self.live.state == "running")

    def newest_for(self, record):
        """True when no later scan covers the same addresses in the same profile."""
        same = [s for s in self.store.scans() if s["range"] == record["range"] and s["profileKey"] == record.get("profileKey")]
        return bool(same) and same[0]["id"] == record["id"]

    def refresh(self, scan_id, ip):
        """Check one device again and update it in the newest scan it belongs to."""
        with self.lock:
            if self.busy():
                raise StoreError("Wait for the current scan to finish first.")
            record = self.store.scan(scan_id)
            place = next((i for i, h in enumerate(record["hosts"]) if h["ip"] == ip), None)
            if place is None:
                raise StoreError("That device is not in this scan.")
            if not self.newest_for(record):
                raise StoreError("This is an older scan. Open the newest one to check a device again.")
            skip = self.skip_list(record.get("profileKey", ""))
            if contains(parse_ranges(skip), ip_int(ip)):
                raise StoreError("This address is on the profile's list of addresses to skip.")
            self.refreshing = True
        try:
            old = record["hosts"][place]
            scan = Scan({"range": ip, "skip": skip}, self.store.scan_settings(), self.identifier(record.get("profileKey", "")))
            scan.thread.start()
            scan.thread.join()
            if scan.state == "error":
                raise StoreError(scan.error)
            now = datetime.now().isoformat(timespec="seconds")
            host = scan.hosts.get(ip)
            if host:
                host.update(range=old["range"], checked=now)
                record["hosts"][place] = host
                self.devices.add(dict(record, started=now, hosts=[host], state="done", ranges=scan.ranges))
            else:
                old["silent"] = now
            self.store.save_scan(record)
            return {"answered": bool(host)}
        finally:
            self.refreshing = False

    def set_remark(self, scan_id, text):
        with self.lock:
            if self.refreshing:  # it saves the whole scan when it ends, without this note
                raise StoreError("Wait for the device check to finish first.")
            self.store.set_remark(scan_id, text)

    def delete_scan(self, scan_id):
        with self.lock:
            if self.refreshing:  # it saves the scan when it ends, which would bring it back
                raise StoreError("Wait for the device check to finish first.")
            self.store.delete_scan(scan_id)

    def finish(self, scan):
        scan.thread.join()
        try:
            if scan.hosts or scan.state == "done":
                record = scan.record()
                self.store.save_scan(record)
                scan.saved = True
                self.devices.add(record)
        except Exception as error:  # whatever went wrong, the results are still on screen and must say so
            if not isinstance(error, OSError):
                traceback.print_exc(file=sys.stderr)
            scan.notes.append(("This scan is saved, but the list of devices could not be updated: %s" if scan.saved else
                               "This scan could not be saved in the data folder: %s")
                              % ("another program, such as OneDrive, is using a file there" if isinstance(error, PermissionError) else
                                 error if isinstance(error, OSError) else "%s: %s" % (type(error).__name__, error)))
        finally:
            scan.filed.set()

    # --- master list ----------------------------------------------------------------
    def current_book(self):
        settings = self.store.settings()
        path = settings["workbookPath"]
        if path:
            try:
                stamp = (path, os.stat(path).st_mtime_ns, settings["reservedWords"])
                if stamp != self.book_stamp:
                    self.book = workbook.read(path, workbook.file_name(path), settings["reservedWords"])
                    self.book_stamp = stamp
                self.book_error = ""
            except (OSError, workbook.WorkbookError) as error:
                self.book, self.book_stamp = None, None
                self.book_error = str(error) if isinstance(error, workbook.WorkbookError) else \
                    "The file could not be opened at its saved location. Is it still there?"
        return self.book

    def book_info(self):
        book = self.current_book()
        info = {"path": self.store.settings()["workbookPath"], "error": self.book_error, "loaded": bool(book)}
        if book:
            info.update(name=book["name"], when=book["loaded"], sheets=book["sheets"],
                        problems=book["problems"], rows=len(book["rows"]))
        return info

    def set_book(self, data=None, name="", path=None):
        words = self.store.settings()["reservedWords"]
        if path is not None:
            path = path.strip().strip('"')
            if path and not path.lower().endswith((".xlsx", ".xlsm")):
                raise StoreError("Choose an Excel file that ends in .xlsx.")
            book = workbook.read(path, workbook.file_name(path), words) if path else None
        else:
            book, path = workbook.read(data, name, words), ""
        self.store.save_settings({"workbookPath": path})
        self.book, self.book_stamp, self.book_error = book, None, ""
        return self.book_info()

    def comparison(self, scan_id):
        book = self.current_book()
        if not book:
            raise StoreError(self.book_error or "Choose your master list first.")
        record = self.record(scan_id)
        result = compare.with_list(record, book, self.classifier)
        for item in result["items"]:
            if item["host"] and item["status"] in ("new", "open"):
                item["copy"] = export.new_row(item, compare.found_values(item["host"], self.classifier))
            elif not item["host"]:
                item["lastSeen"] = self.devices.last_seen(item["row"]["mac"], item["ip"], record.get("profileKey", ""))
        return result

    def known_devices(self, profile_key):
        identify, likely = self.identifier(profile_key), self.devices.likely_same(profile_key)
        return [dict(identify(d), likely=likely.get(d["id"])) for d in self.devices.known(profile_key)]

    # --- free addresses -----------------------------------------------------------------
    def history(self, profile_key):
        """What the saved scans say about each address, read again only when something was saved."""
        stamp = (profile_key, self.store.scans_stamp(), self.devices.stamp)
        with self.free_lock:
            if self.past[0] != stamp:
                records = (r for r in self.store.all_scans() if (r.get("profileKey") or "") == profile_key)
                self.past = (stamp, free.History(records, self.devices.known(profile_key)))
            return self.past[1]

    def assess(self, text, dhcp, profile_key):
        ranges = parse_ranges(text)
        if not ranges:
            raise RangeError("Enter an address or a range.")
        past = self.history(profile_key)
        items = free.assess(ranges, past, self.probed.get(profile_key, {}), free.list_rows(self.current_book()),
                            parse_ranges(self.skip_list(profile_key)), parse_ranges(dhcp))
        identify = self.identifier(profile_key)
        for item in items:
            if item["host"]:
                item["host"] = identify(dict(item["host"]))
        return ranges, past, items

    def free_addresses(self, text, dhcp, profile_key):
        ranges, past, items = self.assess(text, dhcp, profile_key)
        book = self.current_book()
        return dict(free.summary(items, past, ranges), list=book["name"] if book else "", listError=self.book_error)

    def look_up(self, text, dhcp, profile_key):
        """How each typed address stands. Contacts nothing."""
        total = count(merge(parse_ranges(text)))
        if total > CHECK_LIMIT:
            return {"total": total, "limit": CHECK_LIMIT, "items": [], "labels": free.STATUS}
        return {"total": total, "limit": CHECK_LIMIT, "items": self.assess(text, dhcp, profile_key)[2], "labels": free.STATUS}

    def check_now(self, body):
        """Contact the typed addresses and remember who answered. Saved scans are not changed."""
        text, key = str(body.get("range") or ""), str(body.get("profileKey") or "")
        dhcp, static = str(body.get("dhcp") or ""), str(body.get("static") or "")
        with self.lock:
            if self.busy():
                raise StoreError("Wait for the current scan to finish first.")
            skip = self.skip_list(key)
            info = self.check(text, skip)
            asked = info["total"] + info["skipped"]  # counted as typed, like the page does
            if asked > CHECK_LIMIT:
                raise StoreError("That is %s addresses. Check no more than %d at a time, or run a scan." % (format(asked, ","), CHECK_LIMIT))
            if not info["private"]:
                raise StoreError("Some of these are public internet addresses. Only addresses on a private network can be checked here.")
            self.refreshing = True
        try:
            scan = Scan({"range": text, "skip": skip, "static": static, "dhcp": dhcp}, self.store.scan_settings(), self.identifier(key))
            scan.thread.start()
            scan.thread.join()
            if scan.state != "done":
                raise StoreError(scan.error or "The check did not finish.")
            record = dict(scan.record(), profileKey=key)
            if record["hosts"]:
                self.devices.add(record)
            asked, hosts = [int_ip(v) for a, b in scan.ranges for v in range(a, b + 1)], {h["ip"]: h for h in record["hosts"]}
            self.probed.setdefault(key, {}).update((ip, (record["started"], hosts.get(ip))) for ip in asked)
        finally:
            self.refreshing = False
        return dict(self.look_up(text, dhcp, key), checked=asked, when=record["started"])

    def preview_vendors(self):
        def progress(text):
            self.vendor_status = text
        try:
            named = {d["mac"]: e for e in self.store.profiles() for d in self.devices.known(e) if d["mac"]}
            return self.vendors.preview(sorted(named), self.store.corrections(), progress)
        finally:
            self.vendor_status = ""

    def state(self):
        live = self.live
        return {**self.here(), "version": self.version, "settings": self.store.settings(), "scanDefaults": self.store.scan_defaults(), "profiles": self.store.profiles(),
                "corrections": self.store.corrections(), "globalRules": self.store.global_rules(), "builtInRules": self.classifier.listing(), "vendors": self.vendors.info(),
                "workbook": self.book_info(), "scans": self.store.scans(),
                "live": live.id if live and live.state == "running" else "", "dataFolder": self.data_dir,
                "damaged": self.store.damaged + ["device names and notes"] * self.devices.damaged}

    def here(self):
        """This computer's networks, and the location each profile has for them."""
        nics = osnet.adapters()
        return {"adapters": nics, "here": {key: location_here(p["buildings"], nics) for key, p in self.store.profiles().items()}}

    def about(self):
        """The parts of Settings > About that the page does not already have."""
        docs = {}
        for name, path in (("readme", "../README.md"), ("changelog", "../CHANGELOG.md"), ("built", "VERSION.txt")):
            try:
                with open(os.path.join(self.app_dir, *path.split("/")), encoding="utf-8") as handle:
                    docs[name] = handle.read()
            except OSError:
                docs[name] = ""
        docs["built"] = "".join(docs["built"].splitlines()[1:2]).strip()  # after the version
        return dict(docs, python="%d.%d.%d" % sys.version_info[:3], system=osnet.system_name(),
                    openpyxl=openpyxl.__version__, app=self.app_dir, canOpen=hasattr(os, "startfile"))

    def open_data_folder(self):
        """Show the data folder in File Explorer."""
        try:
            os.startfile(self.data_dir)
        except (AttributeError, OSError) as error:
            raise StoreError("The folder could not be opened: %s" % (getattr(error, "strerror", None) or "this works only on Windows"))


class Handler(BaseHTTPRequestHandler):
    app = None
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass

    # --- plumbing ---------------------------------------------------------------------
    def _allowed(self):
        """Refuse other websites, including ones that point their name at 127.0.0.1."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _send(self, body, kind="application/json", status=200, name=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
        self.end_headers()
        self.wfile.write(body)

    def _guard(self, work):
        try:
            if not self._allowed():
                self.close_connection = True
                return self._send({"error": "Not allowed."}, status=403)
            work()
        except (StoreError, RangeError, UpdateError, workbook.WorkbookError) as error:
            self._send({"error": str(error)}, status=400)
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except PermissionError:
            self._send({"error": IN_USE}, status=400)
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            self._send({"error": "Something went wrong: %s: %s" % (type(error).__name__, error)}, status=500)

    def do_GET(self):
        self._guard(self._get)

    def do_POST(self):
        self._guard(self._post)

    # --- routes --------------------------------------------------------------------------
    def _get(self):
        url = urlsplit(self.path)
        path, query = unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()}
        app = self.app
        if path == "/api/hello":
            return self._send({"app": "network-scanner", "folder": app.data_dir, "version": app.version, "started": app.started})
        if path == "/api/update":
            return self._send(app.step)  # also while the app is closed for the backup
        if app.closed and path.startswith("/api/"):
            raise StoreError(app.closed)
        if path == "/api/state":
            return self._send(app.state())
        if path == "/api/here":
            return self._send(app.here())
        if path == "/api/about":
            return self._send(app.about())
        if path == "/api/live":
            if not app.live:
                raise StoreError("No scan is running.")
            since = query.get("since", "0")
            return self._send(app.live.snapshot(int(since) if since.isdigit() else 0))
        if path == "/api/backups":
            return self._send(app.backups.list())
        if path == "/api/backups/file":
            return self._send(app.backups.read(query.get("name")), "application/zip", name=query["name"])
        if path == "/api/devices":
            return self._send(app.known_devices(query.get("profile", "")))
        if path in ("/api/export/devices.xlsx", "/api/export/devices.csv"):
            return self._export_devices(query.get("profile", ""), path.endswith(".csv"))
        if path == "/api/vendors/changes.csv":
            return self._send(app.vendors.changes_csv(query.get("token")), "text/csv; charset=utf-8",
                              name="Vendor_list_changes.csv")
        if path in ("/api/free", "/api/free/look"):
            work = app.free_addresses if path == "/api/free" else app.look_up
            return self._send(work(query.get("range"), query.get("dhcp"), query.get("profile", "")))
        if path in ("/api/export/free.xlsx", "/api/export/free.csv"):
            return self._export_free(query, path.endswith(".csv"))
        if path == "/api/check":
            return self._send(app.check(query.get("range"), app.skip_list(query.get("profile", ""))))
        if path == "/api/vendor-status":
            return self._send({"status": app.vendor_status})
        found = re.fullmatch(r"/api/scan/([\w\-]+)", path)
        if found:
            record = app.record(found.group(1))
            record["newest"] = record["state"] != "running" and app.newest_for(record)
            record["previous"] = compare.with_previous(record, app.store.previous(record))
            if record["previous"]:
                record["previous"]["gone"] = [app.devices.label(dict(h), record.get("profileKey", "")) for h in record["previous"]["gone"]]
            return self._send(record)
        found = re.fullmatch(r"/api/compare/([\w\-]+)", path)
        if found:
            return self._send(app.comparison(found.group(1)))
        found = re.fullmatch(r"/api/export/([\w\-]+)/(scan\.xlsx|scan\.csv|compare\.xlsx)", path)
        if found:
            return self._export(*found.groups())
        if path.startswith("/api/"):
            return self._send({"error": "Not found."}, status=404)
        name = "index.html" if path == "/" else path.lstrip("/")
        kind = TYPES.get(os.path.splitext(name)[1])
        file = os.path.join(app.app_dir, "web", name)
        if not kind or not re.fullmatch(r"[\w\-]+\.\w+", name) or not os.path.isfile(file):
            return self._send({"error": "Not found."}, status=404)
        with open(file, "rb") as handle:
            body = handle.read()
        if name == "index.html":  # the page needs its look before it draws anything
            saved = app.store.settings()
            look = tuple(saved.get(k) if saved.get(k) in allowed else allowed[0] for k, allowed in LOOKS.items())
            body = body.replace(b'<html lang="en"', ('<html lang="en" data-choice="%s" data-color="%s" data-size="%s"' % look).encode(), 1)
        self._send(body, kind)

    def _export_devices(self, profile_key, as_csv):
        app, every = self.app, self.app.known_devices(profile_key)
        shown = [d for d in every if d["myName"] or d["note"] or d["vendor"] != RANDOM] if app.store.settings()["hideRandom"] else every
        name = app.store.profiles().get(profile_key, {}).get("name", "")
        place = re.sub(r"[^\w\- ]+", "", name).strip().replace(" ", "_")
        stem = "%sDevices_%s" % (place + "_" if place else "", datetime.now().strftime("%Y-%m-%d"))
        if as_csv:
            return self._send(export.devices_csv(shown), "text/csv; charset=utf-8", name=stem + ".csv")
        self._send(export.devices_xlsx(shown, name, len(every) - len(shown)), XLSX, name=stem + ".xlsx")

    def _export_free(self, query, as_csv):
        ranges, past, items = self.app.assess(query.get("range"), query.get("dhcp"), query.get("profile", ""))
        facts, book = free.summary(items, past, ranges), self.app.current_book()
        place = re.sub(r"[^\w\- ]+", "", query.get("place", "")).strip().replace(" ", "_")
        stem = "%sFree_IPs_%s" % (place + "_" if place else "", datetime.now().strftime("%Y-%m-%d"))
        if as_csv:
            return self._send(export.free_csv(items), "text/csv; charset=utf-8", name=stem + ".csv")
        about = [("Location", query.get("place", "")), ("Addresses", query.get("range")), ("Exported", datetime.now().strftime("%Y-%m-%d %H:%M")),
                 ("Finished scans used", facts["scans"]), ("Last scan", facts["last"].replace("T", " ")), ("Your list", book["name"] if book else "Not used"),
                 ("Likely free", "Nothing has answered there, and your list has no device there. A device that is turned off looks the same, so check before you assign one.")]
        self._send(export.free_xlsx(items, about), XLSX, name=stem + ".xlsx")

    def _export(self, scan_id, what):
        record = self.app.record(scan_id)
        place = re.sub(r"[^\w\- ]+", "", record.get("building") or "").strip().replace(" ", "_")
        stem = "%sNetwork_Scan_%s" % (place + "_" if place else "", record["started"][:16].replace("T", "_").replace(":", "-"))
        if what == "scan.csv":
            return self._send(export.scan_csv(record), "text/csv; charset=utf-8", name=stem + ".csv")
        if what == "scan.xlsx":
            return self._send(export.scan_xlsx(record), XLSX, name=stem + ".xlsx")
        result = self.app.comparison(scan_id)
        body = export.compare_xlsx(result, lambda h: compare.found_values(h, self.app.classifier))
        self._send(body, XLSX, name=stem.replace("Network_Scan", "List_Comparison") + ".xlsx")

    def _post(self):
        size = int(self.headers.get("Content-Length") or 0)
        # Browsers do not let another website add this header, so it proves the page is ours.
        if self.headers.get("X-Network-Scanner") != "1" or size > 100_000_000:
            self.close_connection = True
            return self._send({"error": "Not allowed."}, status=403)
        raw = self.rfile.read(size)
        app, path = self.app, self.path
        if app.closed and path != "/api/quit":
            raise StoreError(app.closed)
        if path == "/api/backups/add":
            with app.lock:
                return self._send({"name": app.backups.add(raw, unquote(self.headers.get("X-File-Name") or ""))})
        if path == "/api/workbook/upload":
            name = unquote(self.headers.get("X-File-Name") or "Master list")[:200]
            return self._send(app.set_book(data=raw, name=name))
        try:
            body = json.loads(raw or b"{}")
            assert isinstance(body, dict)
            # A browser can cut an emoji in half, and that half can't be written to a file.
            body = json.loads(json.dumps(body, ensure_ascii=False).encode("utf-8", "replace"))
        except (ValueError, AssertionError):
            raise StoreError("The app received a request it could not read.")
        if path == "/api/open-data":
            app.open_data_folder()
            return self._send({"ok": True})
        if path == "/api/newest":
            return self._send(app.newest(bool(body.get("again"))))
        if path == "/api/update":
            app.install_update(str(body.get("version") or ""))
            self.close_connection = True
            self._send({"started": app.started})
            return app.quit.set()
        if path == "/api/backups/make":
            return self._send({"name": app.backups.make(app.store)})
        if path == "/api/backups/restore":
            return self._send(app.restore(str(body.get("name") or "")))
        if path == "/api/backups/delete":
            app.backups.delete(str(body.get("name") or ""))
            return self._send(app.backups.list())
        if path == "/api/scan/start":
            return self._send(app.start(body))
        if path == "/api/scan/stop":
            if app.live:
                app.live.stop.set()
            return self._send({"ok": True})
        if path == "/api/scan/delete":
            app.delete_scan(body.get("id"))
            return self._send({"scans": app.store.scans()})
        if path == "/api/free/check":
            return self._send(app.check_now(body))
        if path == "/api/scan/remark":
            app.set_remark(body.get("id"), body.get("text"))
            return self._send({"scans": app.store.scans()})
        if path == "/api/workbook/path":
            return self._send(app.set_book(path=str(body.get("path") or "")))
        if path == "/api/settings":
            return self._send(app.store.save_settings(body))
        if path == "/api/profile/rest":
            return self._send([rest_of_block(r) for r in body.get("rows") or [] if isinstance(r, dict)])
        if path == "/api/profile/save":
            key = app.store.save_profile(body.get("key"), body.get("profile") or {})
            return self._send({"key": key, "profiles": app.store.profiles()})
        if path == "/api/profile/delete":
            app.store.delete_profile(body.get("key"))
            return self._send({"profiles": app.store.profiles(), "settings": app.store.settings()})
        if path == "/api/global-rules":
            return self._send(app.store.save_global_rules(body.get("items") or []))
        if path == "/api/corrections":
            return self._send(app.store.save_corrections(body.get("items") or []))
        if path == "/api/vendors/preview":
            return self._send(app.preview_vendors())
        if path == "/api/vendors/apply":
            return self._send(app.vendors.apply(body.get("token")))
        if path == "/api/vendors/cancel":
            app.vendors.cancel()
            return self._send({"ok": True})
        if path == "/api/vendors/undo":
            return self._send(app.vendors.undo())
        if path == "/api/device":
            app.devices.edit(body.get("id"), body.get("name"), body.get("note"))
            return self._send({"ok": True})
        if path == "/api/device/forget":
            app.devices.forget(body.get("id"))
            return self._send({"ok": True})
        if path == "/api/scan/refresh":
            return self._send(app.refresh(body.get("id"), body.get("ip")))
        if path == "/api/quit":
            self.close_connection = True
            self._send({"ok": True})
            return app.quit.set()
        self._send({"error": "Not found."}, status=404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two copies share one port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, *arguments):
        self.connections, self.stopping = set(), False
        super().__init__(*arguments)

    def process_request(self, request, client_address):
        self.connections.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.connections.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request, client_address):
        """A connection that stop() ends is no error to show. While the app runs, every error is still shown."""
        if not (self.stopping and isinstance(sys.exception(), OSError)):
            super().handle_error(request, client_address)

    def stop(self):
        """Give up the address, and end the connections a browser keeps open. Otherwise it keeps asking this version."""
        self.stopping = True
        self.shutdown()
        self.server_close()
        for request in list(self.connections):
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already closed
