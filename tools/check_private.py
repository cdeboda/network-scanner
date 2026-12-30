"""Look for details of your own network in what is about to be published. Prints counts and places, never the details.

    python -I tools/check_private.py --data DATA_FOLDER [--excel LIST.xlsx] [--allowed FILE] [ZIP ...]

It collects MAC addresses, IP addresses, serial numbers, hostnames, notes and names of devices, locations and profiles from the data folder and
the Excel list, and the user and computer name from Windows. Then it looks for them in:
  - every file in Git here, and the ones that are changed but not committed
  - the commits that are not on origin/main yet: their messages, authors and added lines
  - the zips, except Python and openpyxl, which are not ours

The data is only read, and nothing is saved. Words in tests/private_words.txt (one regular expression a line, not in
Git) must not be found either. FILE has names that are fine, one a line, for a device that is called something common.
Keep that file outside this folder. The exit code is 1 when something was found.
"""
import argparse
import getpass
import json
import re
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "app" / "lib"))
MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}([-:. ]?))(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
CISCO_MAC = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}(?![0-9A-Fa-f])")
MAC_END = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f]{2}([-:]?)[0-9A-Fa-f]{2}\1[0-9A-Fa-f]{2}(?![0-9A-Za-z])")
IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
NAME_KEYS = {"hostname", "announced", "myName", "name", "note", "serial", "remark"}
SERIAL = re.compile(r"(?i)^(sn|s/n|serial.*)$")
NOT_OURS = ("app/lib/", "python/", "app/defaults/vendors.tsv")
SHORTEST = 4  # shorter names, such as TV, are in every text
COMMON = {"home", "house", "general", "office", "main", "work", "school", "campus", "test", "network", "building", "default"}  # say nothing about anyone


def plain(mac):
    return re.sub(r"[^0-9A-F]", "", mac.upper())


class Details:
    def __init__(self):
        self.macs, self.ips, self.names = set(), set(), set()

    def text(self, value):
        self.macs.update(plain(m.group()) for pattern in (MAC, CISCO_MAC) for m in pattern.finditer(value))
        self.ips.update(IP.findall(value))

    def name(self, value):
        value = " ".join(str(value).split())
        for one in {value, value.split(".")[0]}:
            if len(one) >= SHORTEST and not one.isdigit() and not IP.fullmatch(one):
                self.names.add(one.lower())

    def serial(self, value):
        """A serial number can be only digits. Short ones are in every text."""
        value = str(value).strip()
        if value.isdigit() and len(value) >= 7:
            self.names.add(value)
        self.name(value)

    def json(self, value, key="", device=False):
        """Every address anywhere, and the names of devices. Names of rules say nothing about a network."""
        if isinstance(value, dict):
            if "buildings" in value:  # a profile, with its locations
                for one in [value, *(value["buildings"] or [])]:
                    self.name(one.get("name") or "")
            device = device or "mac" in value or "seen" in value
            for k, v in value.items():
                self.text(k)
                self.json(v, k, device)
        elif isinstance(value, list):
            for v in value:
                self.json(v, key, device)
        elif isinstance(value, str) and value:
            if key != "firmware":  # a version such as 1.2.3.4 looks like an address
                self.text(value)
            if key == "serial":
                self.serial(value)
            if key in NAME_KEYS and device or key in ("remark", "building", "profile"):
                self.name(value)

    def excel(self, path):
        from openpyxl import load_workbook
        for sheet in load_workbook(path, read_only=True, data_only=True):
            serials = set()
            for row in sheet.iter_rows(values_only=True):
                for i, cell in enumerate(row):
                    if cell is None:
                        continue
                    if SERIAL.match(str(cell).strip()):
                        serials.add(i)
                    elif i in serials:
                        self.serial(cell)
                    self.text(str(cell))


def git(*arguments):
    return subprocess.run(["git", "-C", str(REPO), *arguments], capture_output=True, check=True).stdout.decode("utf-8", "replace")


def texts(zips):
    """(place, text) of everything that is or becomes public."""
    for name in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and not name.startswith(NOT_OURS) and (REPO / name).is_file():
            yield name, (REPO / name).read_text("utf-8", "replace")
    for commit in git("rev-list", "origin/main..HEAD").split():
        yield "commit %s, message" % commit[:7], git("show", "-s", "--format=%an %ae %cn %ce%n%B", commit)
        added = [line[1:] for line in git("show", "--format=", "--unified=0", commit, "--", ".", ":!app/lib", ":!app/defaults/vendors.tsv").splitlines()
                 if line.startswith("+") and not line.startswith("+++")]
        yield "commit %s, added lines" % commit[:7], "\n".join(added)
    for path in zips:
        with zipfile.ZipFile(path) as archive:
            yield path.name + ", names of files", "\n".join(archive.namelist())
            for name in archive.namelist():
                inside = name.removeprefix("Network Scanner/")
                if not name.endswith("/") and not inside.startswith(NOT_OURS):
                    yield "%s, %s" % (path.name, inside), archive.read(name).decode("utf-8", "replace")


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("zips", nargs="*", type=Path)
    options.add_argument("--data", type=Path, help="the data folder of the installed app")
    options.add_argument("--excel", type=Path, help="your Excel list")
    options.add_argument("--allowed", type=Path, help="names that are fine, one a line")
    chosen = options.parse_args()
    if not chosen.data and not chosen.excel:
        options.error("give --data, --excel or both, or there is nothing to look for")
    details = Details()
    if chosen.data:
        files = sorted(chosen.data.rglob("*.json"))
        if not files:
            options.error("there are no data files in the --data folder")
        for path in files:
            details.json(json.loads(path.read_text("utf-8-sig")))
    if chosen.excel:
        details.excel(chosen.excel)
    allowed = {line.strip().lower() for line in chosen.allowed.read_text("utf-8-sig").splitlines()} if chosen.allowed else set()
    # Loopback and masks are nobody's address.
    details.ips = {ip for ip in details.ips if not ip.startswith(("127.", "255.", "0."))} - allowed
    ends = {mac[6:] for mac in details.macs}
    names = sorted(details.names - allowed - COMMON, key=len, reverse=True)
    names = re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(map(re.escape, names)), re.I) if names else None
    me = {n.lower() for n in (getpass.getuser(), socket.gethostname().split(".")[0]) if len(n) >= SHORTEST} - allowed - {"root", "user"}
    me = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(map(re.escape, sorted(me))), re.I) if me else None
    words = REPO / "tests" / "private_words.txt"
    words = [re.compile(line.strip(), re.I) for line in words.read_text("utf-8").splitlines() if line.strip() and line[0] != "#"] if words.exists() else []
    print("Looking for %d MAC addresses, %d IP addresses and %d names. Allowed names: %d. Private words: %s" %
          (len(details.macs), len(details.ips), len(details.names), len(allowed), len(words) or "no list here"))

    kinds = {"MAC address": lambda t: [m.start() for p in (MAC, CISCO_MAC) for m in p.finditer(t) if plain(m.group()) in details.macs],
             "end of a MAC address": lambda t: [m.start() for m in MAC_END.finditer(t) if plain(m.group()) in ends],
             "IP address": lambda t: [m.start() for m in IP.finditer(t) if m.group() in details.ips],
             "name, note or serial number": lambda t: [m.start() for m in names.finditer(t)] if names else [],
             "Windows user or computer name": lambda t: [m.start() for m in me.finditer(t)] if me else [],
             "private word": lambda t: [m.start() for w in words for m in w.finditer(t)]}
    found, places = dict.fromkeys(kinds, 0), 0
    for place, text in texts(chosen.zips):
        places += 1
        for kind, look in kinds.items():
            for at in look(text):
                found[kind] += 1
                if found[kind] <= 20:
                    print("  %s: %s, line %d" % (kind, place, text.count("\n", 0, at) + 1))
    print("Looked at %d texts. Found: %s" % (places, ", ".join("%s %d" % (kind, n) for kind, n in found.items())))
    return 1 if any(found.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
