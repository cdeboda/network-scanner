"""Every device ever seen: when it last answered, and the user's own name and notes.

A device is known by its MAC address, so a name follows it when its IP changes.
Without a MAC (a scan of another network) it is known by IP within one profile.
"""
import os
import re
import threading

from .netutil import norm_mac
from .rules import FIELDS
from .store import StoreError, read_json, write_json

KEEP = tuple(f for f in FIELDS if f != "vendor") + ("ports", "pjlink", "web", "range", "asked")


def device_id(mac, ip, profile):
    digits = norm_mac(mac)
    return "mac:" + digits if digits else "ip:%s:%s" % (profile, ip)


class Devices:
    def __init__(self, path, old_scans):
        """old_scans yields saved scans, oldest first. Used once, to fill a new file."""
        self.path, self.lock, self.stamp = path, threading.RLock(), 0
        try:
            self.table = read_json(path)
            if self.table is not None and not all(isinstance(d, dict) for d in self.table.values()):
                raise StoreError("unreadable")
        except (StoreError, AttributeError):
            os.replace(path, path + ".damaged")  # keep it for the user, and start again
            self.table = None
        if self.table is None:
            self.table = {}
            for record in old_scans:
                self._add(record)
            self._save()

    def _save(self):
        self.stamp += 1
        write_json(self.path, self.table)

    def _add(self, record):
        profile, when = record.get("profileKey", ""), record["started"]
        groups = {}
        for host in record["hosts"]:
            groups.setdefault(device_id(host["mac"], host["ip"], profile), []).append(host)
        for key, hosts in groups.items():
            entry = self.table.setdefault(key, {"name": "", "note": "", "seen": {}})
            seen = entry["seen"].setdefault(profile, {"first": when, "last": ""})
            seen["first"] = min(seen["first"], when)
            for host in hosts:
                moment = max(when, host.get("checked") or "")
                if moment >= seen["last"]:
                    seen["last"] = moment
                    entry["mac"] = host["mac"]
                    entry["info"] = {k: host[k] for k in KEEP if host.get(k)}
            if seen["last"] == max([when] + [h.get("checked") or "" for h in hosts]):
                seen["ips"] = [h["ip"] for h in hosts]

    def add(self, record):
        with self.lock:
            self._add(record)
            self._save()

    def label(self, host, profile):
        """Add the user's name, notes and dates to a host from a scan."""
        host["id"] = device_id(host["mac"], host["ip"], profile)
        with self.lock:
            entry = self.table.get(host["id"], {})
            seen = entry.get("seen", {}).get(profile, {})
            host.update(myName=entry.get("name", ""), note=entry.get("note", ""),
                        firstSeen=seen.get("first", ""), lastSeen=seen.get("last", ""))
        return host

    def last_seen(self, mac, ip, profile):
        """When a listed device last answered in this profile, or ''."""
        with self.lock:
            if norm_mac(mac):
                entry = self.table.get(device_id(mac, ip, profile), {})
                return entry.get("seen", {}).get(profile, {}).get("last", "")
            return max((e["seen"][profile]["last"] for e in self.table.values()
                        if ip in e["seen"].get(profile, {}).get("ips", ())), default="")

    def edit(self, key, name, note):
        if not re.fullmatch(r"mac:[0-9A-F]{12}|ip:[\w\-. ]{0,80}:[\d.]{7,15}", key or ""):
            raise StoreError("That device could not be found.")
        with self.lock:
            entry = self.table.setdefault(key, {"name": "", "note": "", "seen": {}})
            entry["name"] = " ".join(str(name or "").split())[:100]
            entry["note"] = str(note or "").strip()[:2000]
            self._save()

    def forget(self, key):
        with self.lock:
            if self.table.pop(key, None) is not None:
                self._save()

    def known(self, profile):
        """Every device seen in a profile, shaped like a host."""
        with self.lock:
            found = []
            for key, entry in self.table.items():
                seen = entry["seen"].get(profile)
                if seen:
                    found.append(dict(entry.get("info", {}), id=key, mac=entry.get("mac", ""), ips=seen["ips"],
                                      ip=seen["ips"][0], myName=entry["name"], note=entry["note"],
                                      firstSeen=seen["first"], lastSeen=seen["last"]))
            return found
