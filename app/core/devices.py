"""Every device ever seen: when it last answered, and the user's own name and notes.

A device is known by its MAC address, so a name follows it when its IP changes.
Without a MAC (a scan of another network) it is known by IP within one profile.
"""
import os
import re
import threading

from .netutil import contains, ip_int, is_local_mac, norm_mac
from .rules import FIELDS
from .store import StoreError, read_json, set_aside, write_json

KEEP = tuple(f for f in FIELDS if f != "vendor") + ("ports", "pjlink", "web", "range", "asked", "firmware", "serial")

# Names that a router makes up from the address, or that many devices share.
NO_NAME = re.compile(r"\d{1,3}[-_.]\d{1,3}[-_.]\d{1,3}|^(dhcp|host|client|ip|device|unknown|localhost|android|iphone|ipad|"
                     r"macbook|macbook[-_ ]?(air|pro)|imac|watch|galaxy|pixel)?[-_ ]?\d*$")


def device_id(mac, ip, profile):
    digits = norm_mac(mac)
    return "mac:" + digits if digits else "ip:%s:%s" % (profile, ip)


class Devices:
    def __init__(self, path, old_scans):
        """old_scans yields saved scans, oldest first. Used once, to fill a new file."""
        self.path, self.lock, self.stamp = path, threading.RLock(), 0
        self.damaged = set_aside(path, dict)
        self.table = read_json(path)
        if self.table is not None and not all(isinstance(d, dict) for d in self.table.values()):
            os.replace(path, path + ".damaged")
            self.table, self.damaged = None, True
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
                    # A device that misses the question for its model or serial number still has them. Without a MAC address it may be another device.
                    before = entry.get("info", {}) if key.startswith("mac:") else {}
                    entry["info"] = {k: host[k] for k in KEEP if host.get(k)}
                    for k in ("model", "serial"):
                        if before.get(k):
                            entry["info"].setdefault(k, before[k])
            if seen["last"] == max([when] + [h.get("checked") or "" for h in hosts]):
                answered = {h["ip"] for h in hosts}
                # A device can have several addresses. Those that were not contacted this time still count.
                contacted = record.get("ranges") or () if record.get("state") == "done" else ()
                others = {ip for ip in seen.get("ips", ()) if not contains(contacted, ip_int(ip))} if answered & set(seen.get("ips", ())) else set()
                seen["ips"] = sorted(answered | others, key=ip_int)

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

    def likely_same(self, profile):
        """{device id: the device it probably was before, or is now}, for phones that change a made-up MAC address.

        Only a guess: both MACs are made up, both have the same name, and one was last seen before the other first was.
        A name that two devices had at the same time says nothing, so it is not used.
        """
        named = {}
        for device in self.known(profile):
            for name in {(device.get("hostname") or "").split(".")[0].strip().lower(), (device.get("announced") or "").strip().lower()}:
                if name and not NO_NAME.search(name):
                    named.setdefault(name, []).append(device)
        found = {}
        for group in named.values():
            group.sort(key=lambda d: (d["firstSeen"], d["lastSeen"]))
            pairs = list(zip(group, group[1:]))
            if any(new["firstSeen"] <= old["lastSeen"] for old, new in pairs):
                continue
            for old, new in pairs:
                if is_local_mac(old["mac"]) and is_local_mac(new["mac"]) and \
                        not any(old.get(k) and new.get(k) and old[k] != new[k] for k in ("model", "maker")):
                    for one, other, newer in ((new, old, False), (old, new, True)):
                        # A device in the middle was one thing before and is another now. What it was matters more.
                        if not newer or one["id"] not in found:
                            found[one["id"]] = {"name": other["myName"] or other.get("announced") or other.get("hostname"), "ip": other["ip"],
                                                "mac": other["mac"], "newer": newer, "when": other["firstSeen"] if newer else other["lastSeen"]}
        return found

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
