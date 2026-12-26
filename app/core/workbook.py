"""Read the master IP list from Excel. The file is only ever opened for reading."""
import io
import ipaddress
import os
import re
import zipfile
from datetime import datetime

from .netutil import fmt_mac

FIELDS = {
    "ip": ("ip", "ip address", "ipaddress", "static ip", "ipv4"),
    "mac": ("mac", "mac address", "macaddress"),
    "hostname": ("hostname", "device/hostname", "host name", "device/host name", "device name", "name"),
    "maker": ("manufacturer", "make", "vendor", "brand"),
    "model": ("model", "model number"),
    "type": ("type", "description", "type/description", "device type"),
    "serial": ("sn", "serial", "serial number", "s/n", "serial #"),
    "room": ("room", "location"),
    "note": ("other", "comments", "comment", "notes", "note", "other/comments"),
}
DEVICE_FIELDS = ("mac", "hostname", "maker", "model", "type", "serial")


class WorkbookError(ValueError):
    pass


def _header(row):
    columns = {}
    for index, cell in enumerate(row):
        text = re.sub(r"\s+", " ", str(cell or "")).strip().lower()
        for field, names in FIELDS.items():
            if text in names and field not in columns:
                columns[field] = index
    return columns if "ip" in columns and len(columns) >= 3 else None


def read(source, name, reserved_words=""):
    """source is a path or the bytes of an .xlsx file."""
    from openpyxl import load_workbook
    try:
        if isinstance(source, str):
            with open(source, "rb") as handle:
                data = handle.read(100_000_001)
        else:
            data = source
        if len(data) > 100_000_000:
            raise WorkbookError("That file is too large to be the master list.")
        book = load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    except FileNotFoundError:
        raise WorkbookError("No file was found at that location.")
    except PermissionError:
        raise WorkbookError("Windows would not let the app read that file. Close it in Excel and try again.")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        if isinstance(error, WorkbookError):
            raise
        raise WorkbookError("That file could not be read as an Excel workbook (.xlsx).")
    words = [w.strip().lower() for w in reserved_words.split(",") if w.strip()]
    rows, sheets, skipped = [], [], []
    for sheet in book.worksheets:
        columns, used = None, 0
        for number, cells in enumerate(sheet.iter_rows(values_only=True), 1):
            if columns is None:
                if number > 20:
                    break
                columns = _header(cells)
                continue
            get = lambda field: cells[columns[field]] if field in columns and columns[field] < len(cells) else None
            row = {f: re.sub(r"\s+", " ", str(v)).strip() if (v := get(f)) is not None else "" for f in FIELDS}
            if not any(row.values()):
                continue
            try:
                row["ip"] = str(ipaddress.IPv4Address(row["ip"])) if row["ip"] else ""
            except ValueError:
                skipped.append("%s row %d: \"%s\" is not an IP address" % (sheet.title, number, row["ip"][:40]))
                row["ip"] = ""
            if row["mac"] and not fmt_mac(row["mac"]):
                skipped.append("%s row %d: \"%s\" is not a complete MAC address"
                               % (sheet.title, number, row["mac"][:40]))
            row["macListed"], row["mac"] = row["mac"], fmt_mac(row["mac"])
            if not row["ip"] and not row["mac"]:
                continue
            row["sheet"], row["row"] = sheet.title, number
            note = row["note"].lower()
            if not any(row[f] for f in DEVICE_FIELDS) and not row["macListed"]:
                row["state"] = "open"
            elif any(w in note for w in words):
                row["state"] = "reserved"
            else:
                row["state"] = "device"
            rows.append(row)
            used += 1
        if columns:
            sheets.append({"name": sheet.title, "rows": used})
    if not sheets:
        raise WorkbookError("No sheet in that file has an IP column with MAC, hostname or similar columns beside it.")
    return {"name": name, "loaded": datetime.now().isoformat(timespec="seconds"),
            "rows": rows, "sheets": sheets, "problems": skipped + _duplicates(rows)}


def _duplicates(rows):
    found = []
    for field, label in (("ip", "IP address"), ("mac", "MAC address"), ("serial", "Serial number")):
        seen = {}
        for row in rows:
            if row[field]:
                seen.setdefault(row[field].upper(), []).append(row)
        for value, group in seen.items():
            if len(group) > 1:
                where = ", ".join("%s row %d%s" % (r["sheet"], r["row"], " (%s)" % r["ip"] if r["ip"] and field != "ip" else "")
                                  for r in group)
                found.append("%s %s is listed %d times: %s" % (label, value, len(group), where))
    return found


def file_name(path):
    return os.path.basename(path.replace("\\", "/"))
