"""Everything kept in the data folder: settings, profiles, corrections, scans."""
import filecmp
import io
import json
import os
import re
import shutil
import threading
import time
import zipfile

from .netutil import RangeError, norm_mac, parse_ranges
from .rules import check_rule

LABELS = {"workers": "Addresses checked at once", "pingTimeout": "Ping wait", "pingAttempts": "Ping attempts",
          "tcpTimeout": "Port wait", "fallbackTimeout": "Quick port wait", "webTimeout": "Web page wait"}
NUMBERS = {"workers": (1, 256), "pingTimeout": (100, 10000), "pingAttempts": (1, 5),
           "tcpTimeout": (100, 10000), "fallbackTimeout": (50, 5000), "webTimeout": (500, 20000)}
# Settings > Appearance. The first of each is used for a value the app doesn't know.
LOOKS = {"theme": ("system", "light", "dark"), "themeColor": ("default", "blue", "green", "purple", "rose", "slate"),
         "textSize": ("default", "small", "large", "xlarge")}
OLD_COLORS = {"orange": "rose", "gray": "slate"}  # saved before 1.22.1, also in older backups
CHOICES = dict(LOOKS, gettingStarted=("auto", "show", "hide"))
# Choices that fill in the numbers above and the extra check of silent addresses. "normal" is whatever defaults/settings.json says.
SPEEDS = {
    "gentle": {"workers": 16, "pingTimeout": 1200, "pingAttempts": 2, "tcpTimeout": 1000, "fallbackTimeout": 500, "webTimeout": 4000, "extraCheck": False},
    "thorough": {"workers": 64, "pingTimeout": 1500, "pingAttempts": 3, "tcpTimeout": 1500, "fallbackTimeout": 700, "webTimeout": 5000, "extraCheck": True},
}


class StoreError(ValueError):
    pass


def read_json(path, fallback=None):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError) as error:
        raise StoreError("Could not read %s: %s" % (os.path.basename(path), error))


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", errors="replace") as handle:  # half an emoji must not stop the saving
        json.dump(value, handle, indent=2, ensure_ascii=False)
    for wait in (0.1, 0.3, 0.6, 1, 1.5, 2, 0):  # OneDrive or a virus scanner can hold a file for a moment
        try:
            return os.replace(temp, path)
        except PermissionError:
            if not wait:
                os.remove(temp)
                raise
            time.sleep(wait)


def set_aside(path, kind):
    """Rename a damaged file, so the app can start without it and the user still has it. True when it did.

    kind is what the file must hold. A file that only can't be opened right now is not damaged, and raises OSError.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            content = json.load(handle)
        inside = content if isinstance(content, list) else ()
        if isinstance(content, kind) and all(isinstance(item, dict) for item in inside):
            return False
    except FileNotFoundError:
        return False
    except ValueError:
        pass
    os.replace(path, path + ".damaged")
    return True


class Store:
    def __init__(self, defaults, data):
        self.defaults, self.data = defaults, data
        self.lock = threading.RLock()
        self.profiles_dir = os.path.join(data, "profiles")
        self.scans_dir = os.path.join(data, "scans")
        os.makedirs(self.scans_dir, exist_ok=True)
        os.makedirs(self.profiles_dir, exist_ok=True)
        if not any(name.endswith(".json") for name in os.listdir(self.profiles_dir)):
            for name in os.listdir(os.path.join(defaults, "profiles")):
                shutil.copyfile(os.path.join(defaults, "profiles", name), os.path.join(self.profiles_dir, name))
        self.damaged = [text for name, kind, text in (("settings.json", dict, "settings"), ("vendor_corrections.json", list, "manufacturer corrections"),
                                                      ("global_rules.json", list, "global rules")) if set_aside(os.path.join(data, name), kind)]
        for name in ("settings.json", "vendor_corrections.json"):
            if not os.path.exists(os.path.join(data, name)):
                shutil.copyfile(os.path.join(defaults, name), os.path.join(data, name))
        self._sort_scans("")  # scans from before 1.7.0, or put back from an older backup

    # --- settings ------------------------------------------------------------
    def settings(self):
        merged = read_json(os.path.join(self.defaults, "settings.json"))
        merged.update(read_json(os.path.join(self.data, "settings.json"), {}))
        color = merged.get("themeColor")
        if isinstance(color, str): merged["themeColor"] = OLD_COLORS.get(color, color)
        return merged

    def scan_defaults(self):
        """The original scan settings, and the numbers behind each speed choice."""
        original = read_json(os.path.join(self.defaults, "settings.json"))
        numbers = {key: original[key] for key in (*NUMBERS, "extraCheck")}
        return {"original": dict(numbers, ports=original["ports"], askDevices=original["askDevices"]),
                "speeds": dict(SPEEDS, normal=numbers)}

    def scan_settings(self):
        settings = self.settings()
        settings["portList"] = self.parse_ports(settings["ports"])
        return settings

    @staticmethod
    def parse_ports(text):
        ports = []
        for part in re.split(r"[,\s]+", str(text).strip()):
            if not part:
                continue
            if not part.isdigit() or not 1 <= int(part) <= 65535:
                raise StoreError('"%s" is not a port number.' % part)
            if int(part) not in ports:
                ports.append(int(part))
        if len(ports) > 100:
            raise StoreError("Enter no more than 100 ports.")
        return ports

    def save_settings(self, changes):
        with self.lock:
            settings = self.settings()
            for key, value in changes.items():
                if key not in settings:
                    continue
                if key in NUMBERS:
                    low, high = NUMBERS[key]
                    try:
                        value = int(value)
                    except (TypeError, ValueError):
                        raise StoreError("Enter whole numbers in the scan settings.")
                    if not low <= value <= high:
                        raise StoreError("%s must be between %d and %d." % (LABELS[key], low, high))
                elif key in ("askDevices", "extraCheck", "hideRandom", "compactDevices", "checkUpdates"):
                    value = bool(value)
                elif key == "ports":
                    value = ", ".join(str(p) for p in self.parse_ports(value))
                elif key == "activeProfile" and value not in self.profiles():
                    raise StoreError("That profile no longer exists.")
                elif key in CHOICES and value not in CHOICES[key]:
                    raise StoreError("Choose one of the listed settings.")
                elif key == "typeNames":
                    value = {str(k)[:80]: " ".join(str(v).split())[:100] for k, v in list(value.items())[:500]
                             if str(v).strip()} if isinstance(value, dict) else {}
                elif key == "columnWidths":
                    value = self.clean_widths(value)
                elif key == "columnOrder":
                    value = {str(table)[:20]: [str(k)[:20] for k in dict.fromkeys(map(str, columns[:40]))]
                             for table, columns in list(value.items())[:10] if isinstance(columns, list)} \
                        if isinstance(value, dict) else {}
                elif key == "settingsHeight":  # 0 is the normal height
                    value = max(480, min(4000, int(value))) if isinstance(value, (int, float)) and value > 0 else 0
                settings[key] = value
            write_json(os.path.join(self.data, "settings.json"), settings)
            return settings

    @staticmethod
    def clean_widths(value):
        """{table: {column: pixels}}, keeping only sensible numbers."""
        return {str(table)[:20]: {str(k)[:20]: max(40, min(1500, int(w))) for k, w in list(columns.items())[:40]
                                  if isinstance(w, (int, float))}
                for table, columns in list(value.items())[:10] if isinstance(columns, dict)} \
            if isinstance(value, dict) else {}

    def backup(self):
        """Everything in the data folder as a zip that extracts over the app's own folder."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
            for folder, _, names in os.walk(self.data):
                for name in sorted(names):
                    path = os.path.join(folder, name)
                    if name.endswith(".tmp"):
                        continue
                    try:
                        with open(path, "rb") as handle:
                            body = handle.read()
                    except FileNotFoundError:
                        continue  # deleted while the backup was being made
                    target.writestr("data/" + os.path.relpath(path, self.data).replace(os.sep, "/"), body)
        return out.getvalue()

    # --- profiles --------------------------------------------------------------
    # A profile's file is named after the profile. Its key never changes, because scans, devices and
    # built-in rules refer to it, so the key is kept inside the file. A file without one uses its file name.
    def _profile_files(self):
        """{key: file name without .json}"""
        stems, keys = sorted(n[:-5] for n in os.listdir(self.profiles_dir) if n.endswith(".json")), {}
        for stem in stems:
            try:
                with open(self._file(stem), encoding="utf-8-sig", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                text = ""
            try:
                content = json.loads(text)
                key, name = content.get("key"), str(content.get("name") or "")
            except (ValueError, AttributeError):  # damaged, but the key can often still be read
                match = re.search(r'"key"\s*:\s*"([^"]*)"', text)
                key, name = match and match.group(1), ""
            keys[stem] = (key if self._usable(key) else "", self._slug(name) == stem.lower())
        found = {}
        # In a copy made by hand the key is there twice. The file that is named after its profile keeps it.
        for stem in sorted(stems, key=lambda s: not keys[s][1]):
            if keys[stem][0]:
                found.setdefault(keys[stem][0], stem)
        for stem in stems:
            if stem not in found.values():
                key, number = stem, 2
                while key in found:
                    key, number = "%s-%d" % (stem, number), number + 1
                found[key] = stem
        return found

    def profiles(self):
        with self.lock:
            found = {}
            for key, stem in sorted(self._profile_files().items(), key=lambda item: item[1]):
                try:
                    found[key] = self.clean_profile(read_json(self._file(stem)))
                except (StoreError, AttributeError, TypeError) as error:
                    found[key] = {"name": stem, "buildings": [], "rules": [], "problem": str(error)}
            return found

    @staticmethod
    def clean_profile(profile):
        name = str(profile.get("name") or "").strip()[:80]
        if not name:
            raise StoreError("Give the profile a name.")
        buildings = []
        for item in profile.get("buildings") or []:
            clean = {k: str(item.get(k) or "").strip()[:500] for k in ("name", "static", "dhcp", "block", "note")}
            if not any(clean.values()):
                continue
            if not clean["name"]:
                raise StoreError("Give every location a name.")
            for key, label in (("static", "static range"), ("dhcp", "DHCP range"), ("block", "whole block")):
                try:
                    parse_ranges(clean[key])
                except RangeError as error:
                    raise StoreError("%s, %s: %s" % (clean["name"], label, error))
            buildings.append(clean)
        skip = str(profile.get("skip") or "").strip()[:2000]
        try:
            parse_ranges(skip)
        except RangeError as error:
            raise StoreError("Addresses to skip: %s" % error)
        names = [b["name"].lower() for b in buildings]
        if len(set(names)) < len(names):
            raise StoreError("Two locations have the same name.")
        try:
            rules = [check_rule(r) for r in profile.get("rules") or []]
        except ValueError as error:
            raise StoreError(str(error))
        return {"name": name, "buildings": buildings, "rules": rules, "skip": skip}

    @staticmethod
    def _usable(key):
        return isinstance(key, str) and re.fullmatch(r"[\w\-. ]{1,80}", key) and not key.startswith(".")

    @staticmethod
    def _slug(name):
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "profile"
        # Avoid names Windows reserves, such as con or nul.
        return "profile-" + base if re.fullmatch(r"con|prn|aux|nul|(com|lpt)\d", base) else base

    def _file(self, stem):
        return os.path.join(self.profiles_dir, stem + ".json")

    def save_profile(self, key, profile):
        with self.lock:
            clean, files = self.clean_profile(profile), self._profile_files()
            if key and not self._usable(key):
                raise StoreError("That profile name cannot be used.")
            base = self._slug(clean["name"])
            tries = [base] + ["%s-%d" % (base, n) for n in range(2, len(files) + 3)]
            key = key or next(k for k in tries if k not in files)
            old, taken = files.get(key), {s.lower() for k, s in files.items() if k != key}
            stem = next(s for s in tries if s not in taken)
            # Saved under the old file name first, so nothing is lost if the renaming is interrupted.
            write_json(self._file(old or stem), {"key": key, **clean})
            if old and old.lower() != stem:
                try:
                    os.replace(self._file(old), self._file(stem))
                    self._sort_scans(self._folder_name(old))
                except OSError:
                    pass  # open in another program: it is saved, and the next save tries again
            return key

    def delete_profile(self, key):
        with self.lock:
            files = self._profile_files()
            if key not in files:
                raise StoreError("That profile no longer exists.")
            if len(files) == 1:
                raise StoreError("Keep at least one profile.")
            os.remove(self._file(files[key]))
            if self.settings()["activeProfile"] == key:
                self.save_settings({"activeProfile": next(k for k in files if k != key)})

    # --- manufacturer corrections -------------------------------------------------
    def corrections(self):
        return read_json(os.path.join(self.data, "vendor_corrections.json"), [])

    def save_corrections(self, items):
        clean = {}
        for item in items:
            prefix = re.sub(r"[\s:.\-]", "", str(item.get("prefix") or "")).upper()
            vendor = str(item.get("vendor") or "").strip()[:100]
            if not prefix and not vendor:
                continue
            if not re.fullmatch(r"[0-9A-F]{6,12}", prefix):
                raise StoreError('"%s" is not a MAC prefix. Enter 6 to 12 hex digits, such as 00-12-5F.'
                                 % item.get("prefix"))
            if not vendor:
                raise StoreError("Enter a manufacturer for %s." % item.get("prefix"))
            clean[prefix] = {"prefix": prefix, "vendor": vendor, "type": str(item.get("type") or "").strip()[:100]}
        result = [clean[k] for k in sorted(clean)]
        write_json(os.path.join(self.data, "vendor_corrections.json"), result)
        return result

    # --- the user's rules for every profile -------------------------------------------
    def global_rules(self):
        return read_json(os.path.join(self.data, "global_rules.json"), [])

    def save_global_rules(self, items):
        try:
            rules = [check_rule(r) for r in items]
        except ValueError as error:
            raise StoreError(str(error))
        write_json(os.path.join(self.data, "global_rules.json"), rules)
        return rules

    # --- scans -----------------------------------------------------------------------
    # Each profile's scans are in a folder named after its file. The profile a scan belongs to is
    # still read from the scan itself, so a scan is found and shown properly in any folder.
    @staticmethod
    def _folder_name(stem):
        return stem.rstrip(". ") or "other"  # Windows drops these endings from a folder's name

    def _scan_files(self):
        """[(scan id, path)] in all folders, oldest first. Each scan is listed once."""
        found = {}
        for folder in ("", *sorted(e.name for e in os.scandir(self.scans_dir) if e.is_dir())):
            for name in os.listdir(os.path.join(self.scans_dir, folder)):
                if name.endswith(".json"):
                    found.setdefault(name[:-5], os.path.join(self.scans_dir, folder, name))
        return sorted(found.items())

    def _scan_path(self, scan_id):
        """Where a scan is, or None."""
        if not re.fullmatch(r"[\w\-]{1,60}", scan_id or ""):
            raise StoreError("That scan does not exist.")
        return dict(self._scan_files()).get(scan_id)

    def _scan_home(self, record, files):
        """The path a scan belongs at. files is from _profile_files."""
        stem = files.get(record.get("profileKey")) or self._slug(str(record.get("profile") or "other"))
        return os.path.join(self.scans_dir, self._folder_name(stem), record["id"] + ".json")

    def _sort_scans(self, folder):
        """Move the scans in one folder to the folders of their profiles. One that can't be moved stays usable."""
        with self.lock:
            source, files = os.path.join(self.scans_dir, folder), self._profile_files()
            for name in sorted(os.listdir(source)) if os.path.isdir(source) else ():
                path = os.path.join(source, name)
                try:
                    if not name.endswith(".json") or not os.path.isfile(path):
                        continue
                    home = self._scan_home(dict(read_json(path), id=name[:-5]), files)
                    if os.path.normcase(home) == os.path.normcase(path):
                        continue
                    os.makedirs(os.path.dirname(home), exist_ok=True)
                    if not os.path.exists(home):
                        os.replace(path, home)
                    elif filecmp.cmp(path, home, shallow=False):
                        os.remove(path)
                except (OSError, StoreError, TypeError, ValueError):
                    continue
            if folder:
                self._drop_if_empty(source)

    def _drop_if_empty(self, folder):
        try:
            if os.path.normcase(folder) != os.path.normcase(self.scans_dir):
                os.rmdir(folder)
        except OSError:
            pass  # not empty

    def save_scan(self, record):
        with self.lock:
            write_json(self._scan_path(record["id"]) or self._scan_home(record, self._profile_files()), record)

    def scan(self, scan_id):
        with self.lock:
            path = self._scan_path(scan_id)
            record = read_json(path) if path else None
        if not record:
            raise StoreError("That scan does not exist.")
        return record

    def set_remark(self, scan_id, text):
        """The person's own note on a saved scan. Empty text clears it."""
        text = " ".join(str(text or "").split())
        if len(text) > 200:
            raise StoreError("Keep the note under 200 characters.")
        with self.lock:
            record = self.scan(scan_id)
            record.pop("remark", None)
            self.save_scan(dict(record, remark=text) if text else record)

    def scans(self):
        found = []
        with self.lock:
            for _, path in reversed(self._scan_files()):
                try:
                    r = read_json(path)
                    found.append({k: r.get(k) for k in ("id", "profile", "profileKey", "building", "kind", "range",
                                                        "state", "started", "finished", "thorough", "remark")}
                                 | {"found": len(r["hosts"])})
                except (StoreError, AttributeError, KeyError, TypeError):
                    continue
        return found

    def all_scans(self):
        """Every readable saved scan, oldest first."""
        for _, path in self._scan_files():
            try:
                record = read_json(path)
                if record["hosts"] is not None and record["started"]:
                    yield record
            except (StoreError, KeyError, TypeError):
                continue

    def scans_stamp(self):
        """Changes whenever a scan is saved, changed or deleted."""
        found = []
        with self.lock:
            for _, path in self._scan_files():
                try:
                    info = os.stat(path)
                    found.append((path, info.st_mtime_ns, info.st_size))
                except OSError:
                    continue
        return tuple(found)

    def delete_scan(self, scan_id):
        with self.lock:
            while path := self._scan_path(scan_id):  # a copy may be in another folder too
                os.remove(path)
                self._drop_if_empty(os.path.dirname(path))

    def previous(self, record):
        """The newest earlier finished scan that covered the same addresses."""
        for item in self.scans():
            if item["id"] < record["id"] and item["state"] == "done" and item["range"] == record["range"] \
                    and item["profileKey"] == record.get("profileKey"):
                return self.scan(item["id"])
        return None
