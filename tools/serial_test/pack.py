"""Make the zip of the serial number test: python pack.py <full zip of a release> <zip to make>

It takes Python and the Excel library from the full zip and the questions from app/core here.
"""
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = "Serial number test/"
full, out = sys.argv[1:]
with zipfile.ZipFile(full) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
    for name in source.namelist():
        for start, place in (("Network Scanner/python/", "python/"), ("Network Scanner/app/lib/", "test/lib/")):
            if name.startswith(start) and not name.endswith("/"):
                made.writestr(TOP + place + name[len(start):], source.read(name))
    for name in ("Serial number test.bat", "Read me.txt"):
        made.write(os.path.join(HERE, name), TOP + name)
    made.write(os.path.join(HERE, "serial_test.py"), TOP + "test/serial_test.py")
    for name in ("__init__.py", "fingerprint.py", "netutil.py", "workbook.py"):
        made.write(os.path.join(HERE, "..", "..", "app", "core", name), TOP + "test/core/" + name)
