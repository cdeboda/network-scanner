"""IPv4 range parsing and MAC address helpers. No network access here."""
import ipaddress
import re

MAX_ADDRESSES = 65536


class RangeError(ValueError):
    pass


def ip_int(ip):
    return int(ipaddress.IPv4Address(ip))


def int_ip(value):
    return str(ipaddress.IPv4Address(value))


def parse_range(text):
    """Return (first, last) host integers for one range.

    Accepts 192.168.1.0/24, 192.168.1.10-192.168.1.254, 192.168.1.10-254 or 192.168.1.10.
    """
    text = (text or "").strip().replace("\u2013", "-").replace("\u2014", "-")
    text = re.sub(r"\s+", "", text)
    if not text:
        raise RangeError("Enter a network or an address range.")
    try:
        if "/" in text:
            net = ipaddress.IPv4Network(text, strict=False)
            first, last = int(net.network_address), int(net.broadcast_address)
            if net.prefixlen <= 30:
                first, last = first + 1, last - 1
        elif "-" in text:
            left, right = text.split("-", 1)
            first = ip_int(left)
            if re.fullmatch(r"\d{1,3}", right):
                right = left.rsplit(".", 1)[0] + "." + right
            last = ip_int(right)
        else:
            first = last = ip_int(text)
    except ValueError:
        raise RangeError(
            '"%s" is not a valid range. Use a form such as 192.168.1.0/24 or '
            "192.168.1.10-192.168.1.254." % text)
    if last < first:
        raise RangeError('"%s" ends before it starts.' % text)
    return first, last


def parse_ranges(text):
    """Parse a comma, semicolon or line separated list of ranges."""
    parts = [p for p in re.split(r"[,;\n]+", text or "") if p.strip()]
    return [parse_range(p) for p in parts]


def merge(ranges):
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return [tuple(r) for r in merged]


def subtract(ranges, skip):
    """The parts of ranges that are not in skip."""
    left = merge(ranges)
    for low, high in merge(skip):
        kept = []
        for first, last in left:
            if first < low:
                kept.append((first, min(last, low - 1)))
            if last > high:
                kept.append((max(first, high + 1), last))
        left = kept
    return left


def rest_of_block(row):
    """What is left of a location's whole block after its static range, for its DHCP range."""
    try:
        static, block = parse_ranges(row.get("static")), parse_ranges(row.get("block"))
    except RangeError:
        return ""
    # 192.168.1.0/24 is .1 to .254. Its two outer addresses belong to it too, so the rest starts at 192.168.2.0.
    whole = [(a - (a % 256 == 1), b + (b % 256 == 254)) for a, b in static]
    if not any(a <= d and b >= c for a, b in block for c, d in whole):
        return ""  # nothing entered, or the two have nothing to do with each other
    return range_text(subtract(block, whole))


def location_here(locations, nics):
    """The name of the location this computer is at, or ''. nics is osnet.adapters()."""
    def ranges(location, *keys):
        found = []
        for key in keys:
            try:
                found += parse_ranges(location.get(key))
            except RangeError:
                pass
        return found
    own = [ip_int(nic["ip"]) for nic in nics]
    for keys in (("static", "dhcp"), ("block",)):
        for location in locations:
            if any(contains(ranges(location, *keys), ip) for ip in own):
                return location["name"]
    # This computer can have an address that is in no range. A location that starts in its network
    # is still a match, but not when there are several, as on a VPN that covers every building.
    near = [location["name"] for location in locations
            if any(nic["first"] <= first <= nic["last"] for first, _ in ranges(location, "static", "dhcp") for nic in nics)]
    return near[0] if len(near) == 1 else ""


def count(ranges):
    return sum(last - first + 1 for first, last in ranges)


def contains(ranges, value):
    return any(first <= value <= last for first, last in ranges)


def range_text(ranges):
    return ", ".join(
        int_ip(a) if a == b else "%s-%s" % (int_ip(a), int_ip(b)) for a, b in ranges)


def all_private(ranges):
    """True when every range sits inside private or link-local space."""
    blocks = [ipaddress.IPv4Network(n) for n in
              ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
               "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10")]
    return all(any(int(b.network_address) <= a and z <= int(b.broadcast_address)
                   for b in blocks) for a, z in ranges)


def norm_mac(value):
    """Return 12 upper-case hex digits, or '' when value is not a usable MAC."""
    digits = re.sub(r"[\s:.\-]", "", str(value or "")).upper()
    if not re.fullmatch(r"[0-9A-F]{12}", digits):
        return ""
    if digits in ("000000000000", "FFFFFFFFFFFF"):
        return ""
    return digits


def fmt_mac(value):
    digits = norm_mac(value)
    return "-".join(digits[i:i + 2] for i in range(0, 12, 2)) if digits else ""


def is_local_mac(value):
    """Locally administered: randomized, virtual or manually set."""
    digits = norm_mac(value)
    return bool(digits) and bool(int(digits[:2], 16) & 2)
