"""Compare a scan with the master list, and with an earlier scan."""
from .netutil import contains, ip_int
from .vendors import PRIVATE, RANDOM

STATUS = {
    "new": "Not in your list",
    "open": "In use, but blank in your list",
    "different": "Different device than listed",
    "moved": "Different IP than listed",
    "online": "Reserved, but now online",
    "fill": "Matches, details missing",
    "ok": "Matches",
    "notseen": "Listed, not seen",
    "unconfirmed": "Unconfirmed",
    "reserved": "Reserved / not deployed",
}


def short_name(name):
    """Hostname without its domain. IP-like names are left alone."""
    first = name.split(".")[0]
    return name if first.isdigit() else first


def _known_vendor(host):
    vendor = host.get("vendor") or ""
    return "" if vendor in ("", "Unknown", RANDOM, PRIVATE) else vendor


def found_values(host, classifier):
    vendor = _known_vendor(host)
    return {"mac": host["mac"], "hostname": short_name(host["hostname"]),
            "maker": classifier.brand(host.get("maker"), vendor, host.get("banner")) or host.get("maker") or vendor,
            "model": host.get("model", "")}


def _fills(row, values):
    labels = {"mac": "MAC address", "hostname": "Hostname", "maker": "Manufacturer", "model": "Model"}
    return [{"field": labels[k], "found": values[k]} for k in labels
            if values[k] and not (row["macListed"] if k == "mac" else row[k])]


def with_list(record, book, classifier):
    by_ip, by_mac = {}, {}
    for row in book["rows"]:
        if row["ip"]:
            by_ip.setdefault(row["ip"], []).append(row)
        if row["mac"]:
            by_mac.setdefault(row["mac"], []).append(row)
    items, used = [], set()

    def add(status, ip, host=None, row=None, detail="", fills=()):
        items.append({"status": status, "ip": ip, "host": host, "row": row, "detail": detail,
                      "fills": list(fills)})

    for host in record["hosts"]:
        ip, mac = host["ip"], host["mac"]
        values = found_values(host, classifier)
        at_ip = by_ip.get(ip, [])
        same_mac = by_mac.get(mac, []) if mac else []
        exact = next((r for r in same_mac if r["ip"] == ip), None)
        for row in at_ip:
            used.add(id(row))
        if exact:
            fills = _fills(exact, values)
            add("fill" if fills else "ok", ip, host, exact, fills=fills)
            continue
        if same_mac:
            row = same_mac[0]
            detail = "Listed at %s." % (row["ip"] or "no IP address")
            other = next((r for r in at_ip if r["state"] != "open"), None)
            if other:
                name = other["hostname"] or " ".join(filter(None, (other["maker"], other["model"]))) or "another device"
                detail += " Your list has %s at this address." % name
            for r in same_mac:
                used.add(id(r))
            add("moved", ip, host, row, detail)
            continue
        if not at_ip:
            add("new", ip, host)
            continue
        row = next((r for r in at_ip if r["state"] != "open"), at_ip[0])
        if row["state"] == "open":
            add("open", ip, host, row, "Room %s." % row["room"] if row["room"] else "")
            continue
        if mac and row["mac"]:
            add("different", ip, host, row, "Your list has MAC %s here." % row["mac"])
            continue
        listed, seen = classifier.brand(row["maker"]), classifier.brand(host.get("maker"), _known_vendor(host))
        if listed and seen and listed != seen:
            add("different", ip, host, row, "Your list says %s, but this looks like %s." % (row["maker"], seen))
            continue
        fills = _fills(row, values)
        if row["state"] == "reserved":
            add("online", ip, host, row, "Your note: %s." % row["note"].rstrip("."), fills)
        else:
            add("fill" if fills else "ok", ip, host, row,
                "" if mac and row["macListed"] else "Matched by IP address only.", fills)

    partial = record["state"] != "done"
    if not partial:
        ranges = [tuple(r) for r in record["ranges"]]
        seen_macs = {h["mac"] for h in record["hosts"] if h["mac"]}
        for row in book["rows"]:
            if not row["ip"] or id(row) in used or row["state"] == "open" or row["mac"] in seen_macs:
                continue
            if not contains(ranges, ip_int(row["ip"])):
                continue
            if row["state"] == "reserved":
                add("reserved", row["ip"], None, row, "Your note: %s." % row["note"].rstrip("."))
            elif row["macListed"]:
                add("notseen", row["ip"], None, row, "It may be powered off or disconnected.")
            else:
                add("unconfirmed", row["ip"], None, row, "Nothing answered, and your list has no MAC address to check.")
    order = list(STATUS)
    items.sort(key=lambda i: (order.index(i["status"]), ip_int(i["ip"])))
    counts = {k: sum(1 for i in items if i["status"] == k) for k in STATUS}
    return {"items": items, "counts": counts, "labels": STATUS, "partial": partial,
            "listed": sum(1 for r in book["rows"] if r["ip"] and contains(
                [tuple(x) for x in record["ranges"]], ip_int(r["ip"])))}


def with_previous(record, before):
    """What changed since an earlier scan of the same addresses."""
    if not before:
        return None
    old_mac = {h["mac"]: h for h in before["hosts"] if h["mac"]}
    old_ip = {h["ip"]: h for h in before["hosts"]}
    new_macs = {h["mac"] for h in record["hosts"] if h["mac"]}
    new_ips = {h["ip"] for h in record["hosts"]}
    changes, same = {}, {}
    # The device list says when each device was first seen in this profile. A device checked again has its own time.
    first = lambda h: bool(h.get("firstSeen")) and h["firstSeen"] in (record["started"], h.get("checked"))
    for host in record["hosts"]:
        past = old_ip.get(host["ip"])
        if host["mac"] and past and past["mac"] == host["mac"]:
            same[host["ip"]] = "No change"
        elif host["mac"] and host["mac"] in old_mac:
            changes[host["ip"]] = "Previously at %s" % old_mac[host["mac"]]["ip"]
        elif not past:
            changes[host["ip"]] = "New device" if first(host) else "Returned" if (host.get("firstSeen") or "~") < record["started"] else "Not in last scan"
        elif host["mac"] and past["mac"]:
            changes[host["ip"]] = ("New" if first(host) else "Different") + " device at this IP"
        else:  # a MAC is missing from one of the scans, so this may not be the same device
            same[host["ip"]] = "Same IP"
    gone = [h for h in before["hosts"]
            if (h["mac"] not in new_macs if h["mac"] and new_macs else h["ip"] not in new_ips)]
    # An address left out of this scan, such as one now on the skip list, says nothing about its device.
    gone = [h for h in gone if contains(record["ranges"], ip_int(h["ip"]))]
    if record["state"] != "done":
        gone = []
    return {"id": before["id"], "started": before["started"], "changes": changes, "same": same, "gone": gone}
