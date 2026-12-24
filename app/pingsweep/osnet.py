"""Ping, ARP and network adapter access.

On Windows this calls the built-in IP Helper library directly, which needs no
administrator rights and starts no extra programs. If a call is unavailable it
falls back to the ping and arp commands. Other systems (used for development
only) always use the commands.
"""
import ipaddress
import re
import socket
import struct
import subprocess
import sys

from .netutil import fmt_mac

IS_WINDOWS = sys.platform == "win32"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
_icmp = _sendarp = _adapters = None

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes as wt

    try:
        _ip = ctypes.WinDLL("iphlpapi", use_last_error=True)

        class _Options(ctypes.Structure):
            _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte),
                        ("Flags", ctypes.c_ubyte), ("OptionsSize", ctypes.c_ubyte),
                        ("OptionsData", ctypes.c_void_p)]

        class _Reply(ctypes.Structure):
            _fields_ = [("Address", wt.DWORD), ("Status", wt.DWORD),
                        ("RoundTripTime", wt.DWORD), ("DataSize", wt.WORD),
                        ("Reserved", wt.WORD), ("Data", ctypes.c_void_p),
                        ("Options", _Options)]

        class _AddrString(ctypes.Structure):
            pass

        _AddrString._fields_ = [
            ("Next", ctypes.POINTER(_AddrString)), ("IpAddress", ctypes.c_char * 16),
            ("IpMask", ctypes.c_char * 16), ("Context", wt.DWORD)]

        class _AdapterInfo(ctypes.Structure):
            pass

        _AdapterInfo._fields_ = [
            ("Next", ctypes.POINTER(_AdapterInfo)), ("ComboIndex", wt.DWORD),
            ("AdapterName", ctypes.c_char * 260), ("Description", ctypes.c_char * 132),
            ("AddressLength", wt.UINT), ("Address", ctypes.c_ubyte * 8),
            ("Index", wt.DWORD), ("Type", wt.UINT), ("DhcpEnabled", wt.UINT),
            ("CurrentIpAddress", ctypes.POINTER(_AddrString)),
            ("IpAddressList", _AddrString), ("GatewayList", _AddrString),
            ("DhcpServer", _AddrString), ("HaveWins", wt.BOOL),
            ("PrimaryWins", _AddrString), ("SecondaryWins", _AddrString),
            ("LeaseObtained", ctypes.c_int64), ("LeaseExpires", ctypes.c_int64)]

        _ip.IcmpCreateFile.restype = wt.HANDLE
        _ip.IcmpCloseHandle.argtypes = [wt.HANDLE]
        _ip.IcmpSendEcho.argtypes = [
            wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.WORD, ctypes.c_void_p,
            ctypes.c_void_p, wt.DWORD, wt.DWORD]
        _ip.IcmpSendEcho.restype = wt.DWORD
        _ip.SendARP.argtypes = [wt.DWORD, wt.DWORD, ctypes.c_void_p,
                                ctypes.POINTER(wt.ULONG)]
        _ip.SendARP.restype = wt.DWORD
        _ip.GetIpNetTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.ULONG), wt.BOOL]
        _ip.GetIpNetTable.restype = wt.DWORD
        _ip.GetAdaptersInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.ULONG)]
        _ip.GetAdaptersInfo.restype = wt.DWORD
        _icmp, _sendarp, _adapters = _ip.IcmpSendEcho, _ip.SendARP, _ip.GetAdaptersInfo
    except (OSError, AttributeError):
        pass


def _dword(ip):
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def _run(args, timeout):
    try:
        done = subprocess.run(args, capture_output=True, timeout=timeout,
                              creationflags=_NO_WINDOW, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def ping(ip, timeout_ms):
    """Return (answered, ttl, round_trip_ms)."""
    if _icmp:
        handle = _ip.IcmpCreateFile()
        if handle and handle != wt.HANDLE(-1).value:
            try:
                data = b"PingSweep-0123456789abcdefghijkl"
                size = ctypes.sizeof(_Reply) + len(data) + 72
                buf = ctypes.create_string_buffer(size)
                got = _icmp(handle, _dword(ip), data, len(data), None, buf, size, timeout_ms)
                if got:
                    reply = _Reply.from_buffer(buf)
                    # A router can answer "unreachable" on the address's behalf.
                    if reply.Status == 0 and reply.Address == _dword(ip):
                        return True, int(reply.Options.Ttl), int(reply.RoundTripTime)
                return False, None, None
            finally:
                _ip.IcmpCloseHandle(handle)
    if IS_WINDOWS:
        args = ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    else:
        args = ["ping", "-n", "-c", "1", "-W", str(max(1, round(timeout_ms / 1000))), ip]
    code, out = _run(args, timeout_ms / 1000 + 3)
    ttl = re.search(r"ttl[=:]\s*(\d+)", out, re.I)
    if code != 0 or not ttl:
        return False, None, None
    rtt = re.search(r"[=<]\s*([\d.]+)\s*ms", out)
    return True, int(ttl.group(1)), round(float(rtt.group(1))) if rtt else None


_live = _sendarp is not None


def live_arp():
    """True when arp() really asks the network instead of reading a remembered table."""
    return _live


def arp(ip, answered=False):
    """Ask the local network who owns ip. Returns a MAC or ''. Local segment only.

    Windows' remembered table is only trusted for a device that just answered,
    because it can still list one that has since left.
    """
    global _live
    if _live:
        buf = (ctypes.c_ubyte * 8)()
        length = wt.ULONG(8)
        code = _sendarp(_dword(ip), 0, buf, ctypes.byref(length))
        if code == 0 and length.value == 6:
            return fmt_mac(bytes(buf[:6]).hex())
        if code == 50:  # this system has no live lookup
            _live = False
        elif not answered:
            return ""
    return arp_table(ip)


def arp_table(ip):
    if not IS_WINDOWS:
        try:
            with open("/proc/net/arp") as handle:
                for line in handle.readlines()[1:]:
                    parts = line.split()
                    if parts[0] == ip and parts[2] != "0x0":
                        return fmt_mac(parts[3])
        except OSError:
            pass
        return ""
    size = wt.ULONG(0)
    _ip.GetIpNetTable(None, ctypes.byref(size), False)
    buf = ctypes.create_string_buffer(size.value + 4096)
    size = wt.ULONG(len(buf))
    if _ip.GetIpNetTable(buf, ctypes.byref(size), False) != 0:
        return ""
    # A count, then 24-byte rows: interface, MAC length, MAC, address, entry type.
    for row in range(struct.unpack_from("<I", buf)[0]):
        _, length, mac, _, address, kind = struct.unpack_from("<II6sHII", buf, 4 + row * 24)
        if address == _dword(ip) and length == 6 and kind in (3, 4):  # dynamic or static
            return fmt_mac(mac.hex())
    return ""


def adapters():
    """List this computer's IPv4 addresses: ip, network, mac, name."""
    found = []
    if _adapters:
        size = wt.ULONG(0)
        _adapters(None, ctypes.byref(size))
        if size.value:
            buf = ctypes.create_string_buffer(size.value + 4096)
            size = wt.ULONG(len(buf))
            if _adapters(buf, ctypes.byref(size)) == 0:
                node = ctypes.cast(buf, ctypes.POINTER(_AdapterInfo))
                while node:
                    info = node.contents
                    mac = fmt_mac(bytes(info.Address[:6]).hex())
                    name = info.Description.decode("mbcs", "replace")
                    addr = ctypes.pointer(info.IpAddressList)
                    while addr:
                        item = addr.contents
                        _add(found, item.IpAddress.decode("ascii", "ignore"),
                             item.IpMask.decode("ascii", "ignore"), mac, name)
                        addr = item.Next
                    node = info.Next
    elif not IS_WINDOWS:
        _, out = _run(["ip", "-o", "-4", "addr"], 5)
        for name, cidr in re.findall(r"^\d+:\s+(\S+)\s+inet\s+(\S+)", out, re.M):
            try:
                with open("/sys/class/net/%s/address" % name) as handle:
                    mac = fmt_mac(handle.read())
            except OSError:
                mac = ""
            ip, _, prefix = cidr.partition("/")
            _add(found, ip, prefix or "32", mac, name)
    return found


def _add(found, ip, mask, mac, name):
    try:
        iface = ipaddress.IPv4Interface("%s/%s" % (ip, mask))
    except ValueError:
        return
    if ip == "0.0.0.0" or iface.ip.is_loopback or iface.ip.is_link_local:
        return
    found.append({"ip": ip, "network": str(iface.network), "mac": mac, "name": name,
                  "first": int(iface.network.network_address),
                  "last": int(iface.network.broadcast_address)})


def system_name():
    """Such as "Windows 11 (build 26100)". Windows 11 still calls itself 10, so the build number decides."""
    if not hasattr(sys, "getwindowsversion"):
        return sys.platform
    now = sys.getwindowsversion()
    return "Windows %s (build %d)" % (11 if now.major == 10 and now.build >= 22000 else now.major, now.build)
