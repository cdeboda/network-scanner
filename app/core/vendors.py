"""MAC address prefix to manufacturer lookup.

Order of trust: the user's own corrections, then the longest matching IEEE
prefix. The IEEE list used is whichever is newer: the copy downloaded into the
data folder or the one that ships with the app.
"""
import csv
import io
import os
import re
import secrets
import ssl
import threading
import urllib.error
import urllib.request
from datetime import datetime

from . import winhttp
from .netutil import is_local_mac, norm_mac

SOURCES = (
    ("MA-L", "https://standards-oui.ieee.org/oui/oui.csv", 6, 30000),
    ("MA-M", "https://standards-oui.ieee.org/oui28/mam.csv", 7, 3000),
    ("MA-S", "https://standards-oui.ieee.org/oui36/oui36.csv", 9, 3000),
)
PRIVATE = "Private registration"
RANDOM = "Private or randomized MAC"
MAX_BYTES = 40_000_000


def _plain(name):
    """A name without case, spaces or punctuation, so trivial edits do not count as changes."""
    return re.sub(r"\W", "", name).casefold()


class UpdateError(Exception):
    pass


def read_list(path):
    """Return (date, {prefix: name}) from a vendor list file."""
    date, table = "", {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.rstrip("\n")
                if line.startswith("#"):
                    if line.startswith("# date:"):
                        date = line.split(":", 1)[1].strip()
                    continue
                prefix, _, name = line.partition("\t")
                if name:
                    table[prefix] = name
    except (OSError, UnicodeDecodeError):
        return "", {}
    return date, table


def write_list(path, table, date):
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("# IEEE MAC prefix list (MA-L, MA-M, MA-S)\n# date: %s\n" % date)
        for prefix in sorted(table):
            handle.write("%s\t%s\n" % (prefix, table[prefix]))
    os.replace(temp, path)


class Vendors:
    def __init__(self, builtin_path, data_path):
        self.builtin_path, self.data_path = builtin_path, data_path
        self.previous_path = os.path.join(os.path.dirname(data_path), "vendors.previous.tsv")
        self.lock = threading.Lock()
        self.pending = None
        self.load()

    def load(self):
        built = read_list(self.builtin_path)
        saved = read_list(self.data_path)
        self.source = "downloaded" if saved[1] and saved[0] >= built[0] else "included with the app"
        self.date, self.table = saved if self.source == "downloaded" else built

    def info(self):
        return {"date": self.date, "count": len(self.table), "source": self.source,
                "canUndo": os.path.exists(self.previous_path)}

    def lookup(self, mac, corrections=(), table=None):
        """Return (vendor, device type from a correction or '')."""
        digits = norm_mac(mac)
        if not digits:
            return "", ""
        best = None
        for item in corrections:
            prefix = item.get("prefix", "")
            if prefix and digits.startswith(prefix) and (best is None or len(prefix) > len(best["prefix"])):
                best = item
        if best:
            return best.get("vendor", ""), best.get("type", "")
        for size in (9, 7, 6):
            name = (self.table if table is None else table).get(digits[:size])
            # IEEE lists itself as the owner of blocks it splits into smaller ones.
            if name and not name.upper().startswith("IEEE REGISTRATION AUTHORITY"):
                return (PRIVATE if name.strip().lower() == "private" else name), ""
        return (RANDOM if is_local_mac(digits) else "Unknown"), ""

    def preview(self, macs=(), corrections=(), progress=lambda text: None):
        """Download the newest lists and describe what applying them would change.

        Nothing is saved until apply() is called with the returned token.
        """
        if not self.lock.acquire(blocking=False):
            raise UpdateError("An update is already running.")
        try:
            table = {}
            for index, (name, url, size, minimum) in enumerate(SOURCES, 1):
                progress("Downloading list %d of 3" % index)
                table.update(self._fetch(name, url, size, minimum))
            progress("Comparing")
            old = self.table
            result = {
                "token": secrets.token_hex(8), "count": len(table), "oldDate": self.date,
                "added": [[p, "", table[p]] for p in sorted(table) if p not in old],
                "removed": [[p, old[p], ""] for p in sorted(old) if p not in table],
                "renamed": [[p, old[p], table[p]] for p in sorted(table)
                            if p in old and _plain(old[p]) != _plain(table[p])],
                "devices": [], "overridden": []}
            for mac in macs:
                before, after = self.lookup(mac)[0], self.lookup(mac, (), table)[0]
                if _plain(before) != _plain(after):
                    own = self.lookup(mac, corrections)[0] if any(
                        norm_mac(mac).startswith(c["prefix"]) for c in corrections) else ""
                    result["overridden" if own else "devices"].append([mac, before, after, own])
            self.pending = (result, table)
            return result
        finally:
            self.lock.release()

    def _take(self, token):
        if not self.pending or self.pending[0]["token"] != token:
            raise UpdateError("That update is no longer waiting. Check for updates again.")
        return self.pending

    def changes_csv(self, token):
        """The full list of changes, for reading in Excel."""
        result, _ = self._take(token)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Change", "MAC prefix", "Current name", "New name"])
        for label, key in (("Added", "added"), ("Renamed", "renamed"), ("Removed", "removed")):
            for prefix, old, new in result[key]:
                spaced = "-".join(prefix[i:i + 2] for i in range(0, len(prefix), 2))
                writer.writerow([label, spaced] + ["'" + n if n[:1] in tuple("=+-@") else n for n in (old, new)])
        return ("\ufeff" + out.getvalue()).encode("utf-8")

    def apply(self, token):
        _, table = self._take(token)
        with self.lock:
            write_list(self.previous_path, self.table, self.date)
            write_list(self.data_path, table, datetime.now().strftime("%Y-%m-%d"))
            self.pending = None
            self.load()
        return self.info()

    def cancel(self):
        self.pending = None

    def undo(self):
        """Go back to the list that was in use before the last update."""
        with self.lock:
            if not read_list(self.previous_path)[1]:
                raise UpdateError("There is no earlier list to go back to.")
            os.replace(self.previous_path, self.data_path)
            self.load()
        return self.info()

    @staticmethod
    def _fetch(name, url, size, minimum):
        # IEEE refuses requests that do not look like a browser.
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/csv,*/*"}
        try:
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as reply:
                    raw = reply.read(MAX_BYTES)
            except urllib.error.URLError as error:
                if not (isinstance(error.reason, ssl.SSLCertVerificationError) and os.name == "nt"):
                    raise
                # Python only knows the certificates already on this computer. Windows also gets missing ones
                # from Microsoft, as it does for a browser, and still refuses a website it can't trust.
                raw = winhttp.get(url, headers, MAX_BYTES)
        except winhttp.NotTrusted:
            raise UpdateError("Windows could not confirm that this is the real IEEE website, so nothing was downloaded. "
                              "Your current list was kept. Antivirus software or a network filter that checks secure "
                              "websites can cause this. Check the computer's date, or try another network.")
        except urllib.error.HTTPError as error:
            raise UpdateError("The IEEE website answered with error %d for the %s list. "
                              "Your current list was kept. Try again later." % (error.code, name))
        except (OSError, ValueError) as error:
            reason = getattr(error, "reason", error)
            raise UpdateError("Could not reach the IEEE website (%s). Your current list was kept." % reason)
        table = {}
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
            prefix = (row.get("Assignment") or "").strip().upper()
            owner = " ".join((row.get("Organization Name") or "").split())
            if len(prefix) == size and owner:
                table[prefix] = owner
        if len(table) < minimum:
            raise UpdateError("The %s list from IEEE looked incomplete. Your current list was kept." % name)
        return table
