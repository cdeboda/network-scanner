"""MAC address prefix to manufacturer lookup.

Order of trust: the user's own corrections, then the longest matching IEEE
prefix. The IEEE list used is whichever is newer: the copy downloaded into the
data folder or the one that ships with the app.
"""
import csv
import io
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime

from .netutil import is_local_mac, norm_mac

SOURCES = (
    ("MA-L", "https://standards-oui.ieee.org/oui/oui.csv", 6, 30000),
    ("MA-M", "https://standards-oui.ieee.org/oui28/mam.csv", 7, 3000),
    ("MA-S", "https://standards-oui.ieee.org/oui36/oui36.csv", 9, 3000),
)
PRIVATE = "Private registration"
RANDOM = "Private or randomized MAC"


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
        self.lock = threading.Lock()
        self.load()

    def load(self):
        built = read_list(self.builtin_path)
        saved = read_list(self.data_path)
        self.source = "downloaded" if saved[1] and saved[0] >= built[0] else "included with the app"
        self.date, self.table = saved if self.source == "downloaded" else built

    def info(self):
        return {"date": self.date, "count": len(self.table), "source": self.source}

    def lookup(self, mac, corrections=()):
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
            name = self.table.get(digits[:size])
            # IEEE lists itself as the owner of blocks it splits into smaller ones.
            if name and not name.upper().startswith("IEEE REGISTRATION AUTHORITY"):
                return (PRIVATE if name.strip().lower() == "private" else name), ""
        return (RANDOM if is_local_mac(digits) else "Unknown"), ""

    def update(self, progress=lambda text: None):
        """Download all three IEEE lists. The current list stays unless all succeed."""
        if not self.lock.acquire(blocking=False):
            raise UpdateError("An update is already running.")
        try:
            table = {}
            for index, (name, url, size, minimum) in enumerate(SOURCES, 1):
                progress("Downloading list %d of 3" % index)
                table.update(self._fetch(name, url, size, minimum))
            before = self.table
            write_list(self.data_path, table, datetime.now().strftime("%Y-%m-%d"))
            self.load()
            added = sum(1 for prefix in table if prefix not in before)
            return dict(self.info(), added=added)
        finally:
            self.lock.release()

    @staticmethod
    def _fetch(name, url, size, minimum):
        # IEEE refuses requests that do not look like a browser.
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/csv,*/*"})
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                raw = reply.read(40_000_000)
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
