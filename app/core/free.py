"""Which addresses look free, from the saved scans and the master list. No network access here."""
from .netutil import MAX_ADDRESSES, RangeError, contains, count, int_ip, ip_int, merge, subtract

# How one address stands. The first six are the groups on the Free IPs page.
STATUS = {
    "free": "Likely free",
    "before": "Used before",
    "unlisted": "In use, not in your list",
    "listed": "In your list, never seen",
    "reserved": "Reserved in your list",
    "unscanned": "Not scanned",
    "taken": "In your list",
    "skip": "On your skip list",
    "dhcp": "In the DHCP range",
    "edge": "Ends in .0 or .255",
}
GROUPS = ("free", "before", "unlisted", "listed", "reserved", "unscanned")
RANK = {"open": 0, "reserved": 1, "device": 2}


class History:
    """What the saved scans of one profile say about each address."""

    def __init__(self, records, known):
        self.scans, self.answers, self.silent, self.at = [], {}, {}, {}
        for record in records:
            # Which addresses a stopped scan reached is not saved, so only its answers count.
            if record["state"] == "done":
                self.scans.append((record["started"], merge(tuple(r) for r in record.get("ranges") or ())))
            for host in record["hosts"]:
                self._answer(host["ip"], max(record["started"], host.get("checked") or ""), host)
                if host.get("silent"):
                    self.silent[host["ip"]] = max(host["silent"], self.silent.get(host["ip"], ""))
        self.scans.sort(key=lambda s: s[0])
        for device in known:  # they are remembered after their scan is deleted
            if device["mac"]:
                self.at[device["mac"]] = device["ips"]
            for ip in device["ips"]:
                self._answer(ip, device["lastSeen"], dict(device, ip=ip))

    def _answer(self, ip, when, host):
        if when >= self.answers.get(ip, ("",))[0]:
            self.answers[ip] = (when, host)

    def coverage(self, first, last):
        """For each address from first to last: how many finished scans covered it, and when the last one was."""
        size = last - first + 1
        steps, latest = [0] * (size + 1), [""] * size
        for when, ranges in self.scans:
            for low, high in ranges:
                a, b = max(low, first) - first, min(high, last) - first + 1
                if a < b:
                    steps[a] += 1
                    steps[b] -= 1
                    latest[a:b] = [when] * (b - a)
        total, counts = 0, []
        for step in steps[:size]:
            total += step
            counts.append(total)
        return counts, latest


def list_rows(book):
    """The row that matters most for each address in the master list."""
    rows = {}
    for row in book["rows"] if book else ():
        if row["ip"] and (row["ip"] not in rows or RANK[row["state"]] > RANK[rows[row["ip"]]["state"]]):
            rows[row["ip"]] = row
    return rows


def assess(ranges, history, probed, rows, skip=(), dhcp=()):
    """One dict per address. probed is {ip: (when, host or None)} for the addresses tested with Check now."""
    ranges, skip, dhcp = merge(ranges), merge(skip), merge(dhcp)
    if count(ranges) > MAX_ADDRESSES:
        raise RangeError("That is more than %s addresses. Use a smaller range." % format(MAX_ADDRESSES, ","))
    found = []
    for first, last in ranges:
        counts, latest = history.coverage(first, last)
        for value, scans, covered in zip(range(first, last + 1), counts, latest):
            ip = int_ip(value)
            row = rows.get(ip)
            answered, host = history.answers.get(ip, ("", None))
            tested, reply = probed.get(ip, ("", None))
            if reply and tested >= answered:
                answered, host = tested, reply
            covered = max(covered, tested, history.silent.get(ip, ""))
            item = {"ip": ip, "scans": scans, "answered": answered, "checked": max(covered, answered), "host": host, "row": row}
            live = bool(answered) and answered >= covered  # the last thing known about it is an answer
            if contains(skip, value):
                status = "skip"
            elif contains(dhcp, value):
                status = "dhcp"
            elif row and row["state"] == "reserved":
                status = "reserved"
            elif row and row["state"] == "device":
                status = "taken" if answered else "listed"
            elif live:
                status = "unlisted"
            elif answered:
                status = "before"
            elif value % 256 in (0, 255):
                status = "edge"
            else:
                status = "free" if covered else "unscanned"
            if status == "before" and host["mac"] and ip not in history.at.get(host["mac"], [ip]):
                item["now"] = history.at[host["mac"]][0]  # the device moved
            found.append(dict(item, status=status, live=live))
    return found


def runs(items):
    """Neighboring addresses as ranges. A room or note in the list keeps an address apart from the others."""
    found = []
    for item in items:
        row, value = item["row"] or {}, ip_int(item["ip"])
        hint = ", ".join(filter(None, (row.get("room") and "Room " + row["room"], row.get("note"))))
        last = found[-1] if found else None
        if last and last["end"] == value - 1 and last["hint"] == hint:
            last.update(end=value, last=item["ip"], count=last["count"] + 1,
                        least=min(last["least"], item["scans"]), most=max(last["most"], item["scans"]))
        else:
            found.append({"first": item["ip"], "last": item["ip"], "end": value, "count": 1, "hint": hint,
                          "least": item["scans"], "most": item["scans"]})
    return found


def summary(items, history, ranges):
    """The Free IPs page: a count for every status, ranges of free addresses, and the other groups one by one."""
    used = [when for when, covered in history.scans if count(covered) != count(subtract(covered, ranges))]
    groups = {k: [i for i in items if i["status"] == k] for k in GROUPS}
    return {"counts": {k: sum(i["status"] == k for i in items) for k in STATUS}, "labels": STATUS, "total": len(items),
            "scans": len(used), "last": used[-1] if used else "",
            "groups": {k: runs(v) if k in ("free", "unscanned") else v for k, v in groups.items()}}
