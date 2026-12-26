"""Build both release zips.  python3 build.py [output folder] [--last FULL_ZIP] [--python NUPKG]

output folder    where the zips go (default: out)
--last FULL_ZIP  the last release's full zip. The app-only zip then gets README.md
                 and the launcher only when they changed. Without it, it always gets both.
--python NUPKG   a copy of the Python package you downloaded yourself. It is checked the same way.

The python folder comes from the official Windows package that the Python Software Foundation
publishes on nuget.org. To move to another Python version, change tools/python-package.json.
"""
import argparse, hashlib, json, os, re, sys, urllib.request, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = json.load(open(os.path.join(HERE, "tools", "python-package.json"), encoding="utf-8"))  # Setup.bat uses it too
PYTHON_VERSION, PYTHON_SHA256 = PACKAGE["version"], PACKAGE["sha256"]
PYTHON_URL = PACKAGE["url"].format(PYTHON_VERSION)
SKIP_LIB = tuple(PACKAGE["leaveOut"])
TOP_FILES = ("Network Scanner.bat", "README.md", "CHANGELOG.md")
def app_files():
    for folder, dirs, names in os.walk(os.path.join(HERE, "app")):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            path = os.path.join(folder, name)
            yield path, os.path.relpath(path, HERE).replace(os.sep, "/")
def read(path):
    data = open(path, "rb").read()
    if path.endswith((".bat", ".txt", ".md")):  # Notepad and cmd expect Windows line endings
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data
def python_package(path):
    """The checked Python package: the given file, or one downloaded once and kept beside this script."""
    given, path = path, path or os.path.join(HERE, "python-%s.nupkg" % PYTHON_VERSION)
    if given or os.path.exists(path):
        data = open(path, "rb").read()
    else:
        print("Downloading", PYTHON_URL)
        with urllib.request.urlopen(PYTHON_URL, timeout=60) as answer:
            data = answer.read()
    found = hashlib.sha256(data).hexdigest()
    if found != PYTHON_SHA256:
        sys.exit("The Python package is not the expected %s file, so nothing was built.\n  expected %s\n  found    %s\n  from     %s"
                 % (PYTHON_VERSION, PYTHON_SHA256, found, path if given or os.path.exists(path) else PYTHON_URL))
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return path
def python_files(package):
    """(name, contents) for each file of the python folder. tools/setup-windows.ps1 picks the same ones."""
    for info in package.infolist():
        if info.filename.startswith("tools/") and not info.is_dir():
            name = info.filename[6:]
            if not name.startswith(SKIP_LIB) and "__pycache__" not in name:
                yield name, package.read(info)
def version_and_date():
    return open(os.path.join(HERE, "app", "VERSION.txt")).read().split()
def last_docs(last):
    if not last:
        return {}
    with zipfile.ZipFile(last) as before:
        return {name[len("Network Scanner/"):]: before.read(name) for name in before.namelist() if name.count("/") == 1}
def main(out, last=None, nupkg=None):
    nupkg, before = python_package(nupkg), last_docs(last)
    version, date = version_and_date()
    newest = re.search(r"(?m)^## (.+)$", open(os.path.join(HERE, "CHANGELOG.md"), encoding="utf-8").read()).group(1)
    if newest != "%s - %s" % (version, date):
        sys.exit("The newest entry in CHANGELOG.md is \"%s\", but app/VERSION.txt says %s, %s." % (newest, version, date))
    os.makedirs(out, exist_ok=True)
    full, small = (os.path.join(out, n % version) for n in ("Network-Scanner-%s-full.zip", "Network-Scanner-%s-app-only.zip"))
    with zipfile.ZipFile(full, "w", zipfile.ZIP_DEFLATED) as f, zipfile.ZipFile(small, "w", zipfile.ZIP_DEFLATED) as s:
        for path, name in app_files():
            s.writestr(name, read(path)); f.writestr("Network Scanner/" + name, read(path))
        for name in TOP_FILES:
            text = read(os.path.join(HERE, name))
            f.writestr("Network Scanner/" + name, text)
            if name == "CHANGELOG.md" or text != before.get(name):
                s.writestr(name, text)
        f.writestr(zipfile.ZipInfo("Network Scanner/data/"), b"")
        with zipfile.ZipFile(nupkg) as package:
            for name, data in python_files(package):
                f.writestr("Network Scanner/python/" + name, data)
    for path in (full, small):
        print(path, "%.1f MB" % (os.path.getsize(path) / 1e6))
if __name__ == "__main__":
    options = argparse.ArgumentParser(description="Build both release zips.")
    options.add_argument("out", nargs="?", default=os.path.join(HERE, "out"), help="output folder (default: out)")
    options.add_argument("--last", help="the last release's full zip")
    options.add_argument("--python", help="a Python package you downloaded yourself")
    chosen = options.parse_args()
    main(chosen.out, chosen.last, chosen.python)
