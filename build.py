"""Build both release zips.  python3 build.py <python.nupkg> <output folder>

python.nupkg is the official Windows Python package from
https://www.nuget.org/packages/python (published by the Python Software Foundation).
"""
import os, sys, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_LIB = ("Lib/test/", "Lib/idlelib/", "Lib/ensurepip/", "Lib/tkinter/", "Lib/turtledemo/", "Lib/lib2to3/",
            "Lib/site-packages/", "Lib/venv/", "include/", "libs/")
def app_files():
    for folder, dirs, names in os.walk(os.path.join(HERE, "app")):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            path = os.path.join(folder, name)
            yield path, os.path.relpath(path, HERE).replace(os.sep, "/")
def read(path):
    data = open(path, "rb").read()
    if path.endswith((".bat", ".txt")):  # Notepad and cmd expect Windows line endings
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data
def main(nupkg, out):
    version = open(os.path.join(HERE, "app", "VERSION")).read().strip()
    os.makedirs(out, exist_ok=True)
    full, small = (os.path.join(out, n % version) for n in ("Ping-Sweep-%s-full.zip", "Ping-Sweep-%s-app-only.zip"))
    with zipfile.ZipFile(full, "w", zipfile.ZIP_DEFLATED) as f, zipfile.ZipFile(small, "w", zipfile.ZIP_DEFLATED) as s:
        for path, name in app_files():
            s.writestr(name, read(path)); f.writestr("Ping Sweep/" + name, read(path))
        f.writestr("Ping Sweep/Ping Sweep.bat", read(os.path.join(HERE, "Ping Sweep.bat")))
        for name in ("README.txt", "CHANGELOG.txt"):
            f.writestr("Ping Sweep/" + name, read(os.path.join(HERE, "app", "docs", name)))
        f.writestr(zipfile.ZipInfo("Ping Sweep/data/"), b"")
        with zipfile.ZipFile(nupkg) as package:
            for info in package.infolist():
                if info.filename.startswith("tools/") and not info.is_dir():
                    name = info.filename[6:]
                    if not name.startswith(SKIP_LIB) and "__pycache__" not in name:
                        f.writestr("Ping Sweep/python/" + name, package.read(info))
    for path in (full, small):
        print(path, "%.1f MB" % (os.path.getsize(path) / 1e6))
main(*sys.argv[1:3])
