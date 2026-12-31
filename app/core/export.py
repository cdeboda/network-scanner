"""Excel and CSV exports."""
import csv
import io
from datetime import datetime

from .netutil import ip_int

COLUMNS = (("ip", "IP"), ("myName", "Custom Name"), ("mac", "MAC Address"), ("vendor", "MAC Manufacturer"), ("model", "Model"), ("serial", "Serial Number"), ("firmware", "Firmware Version"), ("hostname", "Hostname"),
           ("announced", "Announced Name"),
           ("type", "Device Type"), ("range", "Static or DHCP"), ("web", "Web Page"),
           ("portNames", "Open Ports"), ("title", "Web Page Title"), ("server", "Web Server"),
           ("cert", "HTTPS Certificate"), ("banner", "Service Greeting"), ("netbios", "Windows Name"),
           ("note", "My Notes"), ("firstSeen", "First Seen"), ("lastSeen", "Last Seen"), ("foundBy", "Found By"), ("ttl", "TTL"), ("rtt", "Response (ms)"))


def _cell_text(value):
    text = "" if value is None else str(value)
    return "".join(c for c in text if c >= " " or c in "\t\n")


def _csv(columns, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([label for _, label in columns])
    for values in rows:
        row = [_cell_text(values.get(key)) for key, _ in columns]
        # Keep a spreadsheet from running device-supplied text as a formula.
        writer.writerow(["'" + c if c[:1] in "=+-@\t" and c else c for c in row])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def scan_csv(record):
    return _csv(COLUMNS, record["hosts"])


def _sheet(book, title, headers, rows, first):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    sheet = book.active if first else book.create_sheet()
    sheet.title = title
    sheet.append(headers)
    for number, row in enumerate(rows, 2):
        for column, value in enumerate(row, 1):
            cell = sheet.cell(number, column)
            if isinstance(value, (int, float)):
                cell.value = value
            elif value not in (None, ""):
                cell.value = _cell_text(value)
                cell.data_type = "s"  # never a formula
        if any("\n" in str(value) for value in row):  # typed line breaks only show in a cell that wraps
            for cell in sheet[number]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79")
    for column in range(1, len(headers) + 1):
        width = max([len(str(headers[column - 1]))] + [len(line) for r in rows for line in str(r[column - 1] or "").split("\n")])
        sheet.column_dimensions[get_column_letter(column)].width = min(60, width + 3)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def _save(book):
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def scan_xlsx(record):
    from openpyxl import Workbook
    book = Workbook()
    _sheet(book, "Devices", [label for _, label in COLUMNS],
           [[h.get(key) for key, _ in COLUMNS] for h in record["hosts"]], True)
    about = [("Location", record.get("building")), ("Profile", record.get("profile")),
             ("Addresses scanned", record["range"]), ("Started", record["started"].replace("T", " ")),
             ("Finished", record["finished"].replace("T", " ")), ("Devices found", len(record["hosts"])),
             ("Result", {"done": "Complete", "cancelled": "Stopped early"}.get(record["state"], "Ended with an error"))]
    if record.get("remark"):
        about.append(("Your note", record["remark"]))
    _sheet(book, "About this scan", ["Item", "Value"], about + [("Note", n) for n in record["notes"]], False)
    return _save(book)


KNOWN_COLUMNS = (("ip", "IP"), ("myName", "Custom Name"), ("mac", "MAC Address"), ("vendor", "MAC Manufacturer"), ("model", "Model"), ("serial", "Serial Number"), ("firmware", "Firmware Version"),
                 ("hostname", "Hostname"), ("announced", "Announced Name"), ("type", "Device Type"), ("range", "Static or DHCP"),
                 ("web", "Web Page"), ("note", "My Notes"), ("firstSeen", "First Seen"), ("lastSeen", "Last Seen"))


def _known_rows(devices):
    return [dict(d, ip=", ".join(d["ips"]), firstSeen=d["firstSeen"].replace("T", " "), lastSeen=d["lastSeen"].replace("T", " "))
            for d in sorted(devices, key=lambda d: ip_int(d["ip"]))]


def devices_csv(devices):
    """The same devices and columns as the Excel file."""
    return _csv(KNOWN_COLUMNS, _known_rows(devices))


def devices_xlsx(devices, profile, left_out):
    """Every known device of a profile, by address. left_out is how many hidden ones are missing."""
    from openpyxl import Workbook
    book = Workbook()
    rows = _known_rows(devices)
    _sheet(book, "Devices", [label for _, label in KNOWN_COLUMNS], [[r.get(key) for key, _ in KNOWN_COLUMNS] for r in rows], True)
    about = [("Profile", profile), ("Exported", datetime.now().strftime("%Y-%m-%d %H:%M")), ("Devices", len(rows))]
    if left_out:
        about.append(("Left out", "%d with a randomized MAC address, because these are hidden on the Devices page" % left_out))
    _sheet(book, "About this list", ["Item", "Value"], about, False)
    return _save(book)


FREE_COLUMNS = (("ip", "IP"), ("status", "Status"), ("scans", "Scans Covering It"), ("checked", "Last Checked"), ("answered", "Last Answered"),
                ("device", "Device"), ("mac", "MAC Address"), ("type", "Device Type"), ("where", "In Your List"), ("room", "Room"), ("note", "Your Note"))


def _free_rows(items):
    from .free import GROUPS, STATUS
    rows = []
    for item in sorted((i for i in items if i["status"] in GROUPS), key=lambda i: GROUPS.index(i["status"])):
        host, row = item["host"] or {}, item["row"] or {}
        listed = row.get("hostname") or " ".join(filter(None, (row.get("maker"), row.get("model"))))
        rows.append({"ip": item["ip"], "status": STATUS[item["status"]], "scans": item["scans"], "checked": item["checked"].replace("T", " "),
                     "answered": item["answered"].replace("T", " "), "mac": host.get("mac") or row.get("mac"), "type": host.get("type") or row.get("type"),
                     "device": host.get("myName") or host.get("announced") or host.get("hostname") or listed or host.get("model") or host.get("vendor"),
                     "where": "%s, row %d" % (row["sheet"], row["row"]) if row else "", "room": row.get("room"), "note": row.get("note")})
    return rows


def free_csv(items):
    return _csv(FREE_COLUMNS, _free_rows(items))


def free_xlsx(items, about):
    from openpyxl import Workbook
    book, rows = Workbook(), _free_rows(items)
    for title, first in (("Likely free", True), ("Other addresses", False)):
        _sheet(book, title, [label for _, label in FREE_COLUMNS],
               [[r.get(k) for k, _ in FREE_COLUMNS] for r in rows if (r["status"] == "Likely free") == first], first)
    _sheet(book, "About this list", ["Item", "Value"], about, False)
    return _save(book)


def new_row(item, values):
    """One undocumented device, in the master list's column order."""
    room = item["row"]["room"] if item["row"] else ""
    return [item["ip"], values["mac"], values["hostname"], values["maker"], values["model"],
            item["host"]["type"] if item["host"]["type"] != "Unknown" else "", item["host"].get("serial", ""), room, ""]


MASTER_HEADERS = ["IP", "MAC Address", "Hostname", "Manufacturer", "Model", "Type", "SN", "Room", "Other"]


def compare_xlsx(result, values_for):
    from openpyxl import Workbook
    book, labels = Workbook(), result["labels"]
    items = result["items"]
    _sheet(book, "Missing details", ["Sheet", "Row", "IP", "Room", "Field", "Value to add"],
           [[i["row"]["sheet"], i["row"]["row"], i["ip"], i["row"]["room"], f["field"], f["found"]]
            for i in items for f in i["fills"]], True)
    _sheet(book, "Not documented", MASTER_HEADERS,
           [new_row(i, values_for(i["host"])) for i in items if i["status"] in ("new", "open")], False)
    rows = []
    for i in items:
        host, row = i["host"] or {}, i["row"] or {}
        rows.append([labels[i["status"]], i["ip"], host.get("mac"), row.get("macListed"), host.get("hostname"),
                     row.get("hostname"), host.get("vendor"), row.get("maker"), row.get("model"), row.get("type"),
                     row.get("room"), row.get("sheet"), row.get("row"), i["detail"], (i.get("lastSeen") or "").replace("T", " "), row.get("note")])
    _sheet(book, "Full comparison", ["Result", "IP", "MAC found", "MAC listed", "Hostname found", "Hostname listed",
                                     "Manufacturer found", "Manufacturer listed", "Model listed", "Type listed",
                                     "Room", "Sheet", "Row", "Detail", "Last seen", "Your note"], rows, False)
    return _save(book)
