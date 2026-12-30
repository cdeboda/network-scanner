"""Try a release on a copy of the data, then install it. Standard library only; needs git and Python 3.13 or newer.

    python tools/install.py start-check --zip FULL_ZIP --install DIR   start the new version on a copy of the data
    python tools/install.py install     --zip FULL_ZIP --install DIR   the same, then back up the data and install

DIR is the installed "Network Scanner" folder. FULL_ZIP is the release's full zip, made by build.py from this
checkout. It must match the checkout file by file. When the app-only zip is beside it, that one is checked too.

install stops when the app is running, and never closes it. It copies files and never moves or renames folders,
as OneDrive marks its folders read-only. If anything fails, it puts the old version back. It never writes in data,
and in backups it only adds its own file and deletes the oldest of its own, so that 5 stay.
It prints counts, never device names or addresses. Building, tagging and publishing are described in DEVELOPMENT.md.
"""
import argparse
import concurrent.futures
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO), str(REPO / "tools")]
import build
import check_release

TOP = "Network Scanner/"  # the folder inside the full zip
PORTS = range(8737, 8757)  # the ones app/main.py tries
KEEP_BACKUPS = 5
OUR_BACKUP = re.compile(r"Data_before_[\d.]+_(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)\.zip")
WINDOWS = sys.platform == "win32"


class Failed(Exception):
    pass


def need(ok, message):
    if not ok:
        raise Failed(message)


# ---- files ----
def read_folder(folder):
    """{path inside folder: content} for every file in it."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def hashes(folder):
    return {name: hashlib.sha256(content).hexdigest() for name, content in read_folder(folder).items()}


def patiently(work, path):
    """Do work(path). A read-only file is made writable, and one held by a virus scanner or OneDrive gets a moment."""
    for wait in (0.1, 0.3, 0.6, 1, 2, 0):
        try:
            return work(path)
        except PermissionError:
            if not wait:
                raise
            if path.is_file():
                os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            time.sleep(wait)


def write_files(files, folder):
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        patiently(lambda p: p.write_bytes(content), path)


def remove(folder):
    """Delete a temporary folder made here."""
    for path in [folder, *folder.rglob("*")]:  # OneDrive marks folders read-only, a copy keeps that, and Windows then won't delete them
        with contextlib.suppress(OSError):
            os.chmod(path, 0o700)
    for _ in range(20):  # Windows can hold files for a moment after a program stops
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.5)
    raise Failed("Couldn't delete the temporary folder %s: delete it by hand" % folder)


@contextlib.contextmanager
def temporary():
    folder = Path(tempfile.mkdtemp(prefix="network-scanner-"))
    try:
        yield folder
    finally:
        remove(folder)


# ---- the release ----
def read_release(path):
    """The files of the full zip, after checking them against this checkout and the official Python package."""
    status = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, check=True).stdout
    need(not status.strip(), "There are changes in this checkout that are not committed")
    allowed = check_release.tracked()
    with zipfile.ZipFile(build.python_package(None)) as package:
        python = dict(build.python_files(package))
    small = path.with_name(path.name.replace("-full.zip", "-app-only.zip"))
    zips = [(path, TOP)] + ([(small, "")] if small != path and small.exists() else [])
    wrong = ["%s: %s" % (p.name, text) for p, top in zips for text in check_release.problems(str(p), top, allowed, python)]
    need(not wrong, "\n  ".join(["The zips don't match this checkout:"] + wrong[:20]))
    with zipfile.ZipFile(path) as archive:
        files = {n[len(TOP):]: archive.read(n) for n in archive.namelist() if not n.endswith("/")}
    expected = {n for n in allowed if n.startswith("app/")} | set(build.TOP_FILES) | {"python/" + n for n in python}
    need(set(files) == expected, "%s doesn't have every file" % path.name)
    if len(zips) == 2:
        with zipfile.ZipFile(small) as archive:
            return files, {n: archive.read(n) for n in archive.namelist()}
    print("There is no app-only zip beside the full zip, so it wasn't checked")
    return files, None


def version_of(files):
    return files["app/VERSION.txt"].decode().split()[0]


def number(version):
    return tuple(int(part) for part in version.split("."))


def check_update_zip(old, new, small):
    """The app-only zip over the installed version must give the full zip. Files the new version dropped may stay."""
    if small is not None and part(old, "python/") == part(new, "python/"):
        after = {**old, **small}
        need({n: after.get(n) for n in new} == new, "The installed version plus the app-only zip isn't the full zip")
        print("The app-only zip over %s gives the same files as the full zip" % version_of(old))


def part(files, *starts):
    return {n: content for n, content in files.items() if n.startswith(starts)}


# ---- starting a copy ----
def hello(port, timeout=1):
    """What the app on this port says about itself, or {}."""
    with socket.socket() as s:
        s.settimeout(timeout)
        if s.connect_ex(("127.0.0.1", port)):
            return {}
    try:
        answer = json.loads(ask("http://127.0.0.1:%d/" % port, "api/hello"))
        return answer if answer.get("app") == "network-scanner" else {}
    except (OSError, ValueError, AttributeError):
        return {}


def ask(address, path, body=None):
    request = urllib.request.Request(address + path, data=body, headers={"X-Network-Scanner": "1"} if body else {})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=20) as reply:
        return reply.read()


def same_folder(one, other):
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


@contextlib.contextmanager
def running_copy(folder, python=None):
    """Start the app in folder, which must be a temporary copy, and give its address. Only this copy is stopped.

    On Windows it starts with the launcher, unless python is given. The port comes from the app's own message,
    as the usual one can belong to the real app.
    """
    log = folder / "check.log"
    command = [str(folder / "Network Scanner.bat")] if WINDOWS and not python else \
        [str(python or sys.executable), "-I", "-B", "-X", "utf8", str(folder / "app" / "main.py")]
    with open(log, "wb") as out:
        process = subprocess.Popen(command + ["--no-browser"], cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
    address = None
    try:
        end = time.time() + 45
        while not address:
            found = re.search(r"http://127\.0\.0\.1:\d+/", log.read_text("utf-8", "replace"))
            if found:
                answer = json.loads(ask(found[0], "api/hello"))
                need(same_folder(answer["folder"], folder / "data"), "The app that answered isn't the copy")
                address = found[0]
            else:
                need(process.poll() is None and time.time() < end, "The app didn't start:\n" + log.read_text("utf-8", "replace"))
                time.sleep(0.2)
        yield address
        ask(address, "api/quit", b"{}")
        need(process.wait(20) == 0, "The app didn't quit normally")
        text = log.read_text("utf-8", "replace")
        need("Traceback" not in text, "Errors in the app's window:\n" + text)
    finally:
        if process.poll() is None:  # only the one started here
            if WINDOWS:  # the launcher's Python too
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            else:
                process.kill()
            process.wait(20)


def start_check(files, data):
    """Start the new version with a copy of the data and compare what it shows with what is in the folder."""
    version = version_of(files)
    with temporary() as folder:
        write_files(files, folder)
        shutil.copytree(data, folder / "data")
        profiles = len(list((data / "profiles").glob("*.json")))
        scans = len(list((data / "scans").rglob("*.json")))
        with running_copy(folder) as address:
            state = json.loads(ask(address, "api/state"))
            need(state["version"] == version, "The app says it is version %s" % state["version"])
            need(len(state["profiles"]) == profiles, "The app shows %d of %d profiles" % (len(state["profiles"]), profiles))
            need(len(state["scans"]) == scans, "The app shows %d of %d saved scans" % (len(state["scans"]), scans))
            need(not any(p.get("problem") for p in state["profiles"].values()), "The app can't read a profile")
            before = json.loads((data / "settings.json").read_text("utf-8-sig"))
            need(all(state["settings"].get(k) == v for k, v in before.items() if k in state["settings"]), "The app changed the settings")
            need("## " + version in json.loads(ask(address, "api/about"))["changelog"], "The changelog doesn't list %s" % version)
            for name in ("", "app.js", "style.css", "theme.js"):
                need(ask(address, name), "The page's %s is empty" % (name or "HTML"))
    print("Start check: %s started, %d profiles, %d saved scans, settings the same, quit normally" % (version, profiles, scans))


# ---- the installed folder ----
def installed(install):
    """The installed app, Python and top-level files, without data and backups."""
    files = {folder + "/" + n: content for folder in ("app", "python") for n, content in read_folder(install / folder).items()}
    return {**files, **{n: (install / n).read_bytes() for n in build.TOP_FILES if (install / n).exists()}}


def is_running(install):
    """Whether the app in this folder is open: it answers on one of its ports, or a program from the folder runs."""
    with concurrent.futures.ThreadPoolExecutor(len(PORTS)) as pool:
        if any(same_folder(answer.get("folder", ""), install / "data") for answer in pool.map(hello, PORTS)):
            return True
    if not WINDOWS:
        return False
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; (Get-CimInstance Win32_Process).ExecutablePath"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, check=True).stdout
    start = os.path.normcase(str(install)) + "\\"
    return any(os.path.normcase(line.strip()).startswith(start) for line in out.decode("utf-8", "replace").splitlines())


def put(files, install):
    """Make the installed files exactly these. Only files that differ are written, and python is left alone if it is the same."""
    now = installed(install)
    for name in now.keys() - files.keys():
        patiently(lambda p: p.unlink(), install / name)
    write_files({n: content for n, content in files.items() if now.get(n) != content}, install)
    for folder in sorted((p for p in (install / "app").rglob("*") if p.is_dir()), reverse=True):
        with contextlib.suppress(OSError):  # not empty, or OneDrive keeps it: an empty folder does no harm
            folder.rmdir()
    need(installed(install) == files, "The installed files don't match")


def back_up(install, version):
    """Save the data as a zip that Settings > Backup can restore, and compare it with the data."""
    data = read_folder(install / "data")
    folder = install / "backups"
    folder.mkdir(exist_ok=True)
    path = folder / ("Data_before_%s_%s.zip" % (version, datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")))
    archive = zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED)  # fails rather than replace a file
    try:
        with archive:
            for name, content in data.items():
                archive.writestr("data/" + name, content)
        with zipfile.ZipFile(path) as archive:
            need({n[5:]: archive.read(n) for n in archive.namelist()} == data, "The backup doesn't match the data")
    except BaseException:
        path.unlink()  # don't leave half a backup in the list
        raise
    print("Backup: %s, %d files, the same as the data" % (path.name, len(data)))
    return path


def install_release(files, small, install):
    version, old = version_of(files), installed(install)
    before = version_of(old)
    need(number(before) < number(version), "%s is installed, so %s isn't an update. Nothing was changed" % (before, version))
    changes_python = part(old, "python/") != part(files, "python/")
    need(not changes_python or install not in Path(sys.executable).resolve().parents,
         "This release changes python, so run this with another Python. Nothing was changed")
    need(not is_running(install), "Network Scanner is running. Ask for it to be closed. Nothing was changed")
    check_update_zip(old, files, small)
    data, backups = hashes(install / "data"), hashes(install / "backups")
    start_check(files, install / "data")

    need(not is_running(install), "Network Scanner was opened. Nothing was changed")
    need(hashes(install / "data") == data, "The data changed during the check. Nothing was installed")
    backup = back_up(install, version)
    safe = Path(tempfile.mkdtemp(prefix="network-scanner-old-"))  # on disk too, in case this is interrupted
    try:
        write_files(old, safe)
        put(files, install)
        need(hashes(install / "data") == data, "The data changed during the install")
        need({n: h for n, h in hashes(install / "backups").items() if n != backup.name} == backups, "An earlier backup changed")
    except BaseException:
        print("Failed: putting %s back" % before, file=sys.stderr)
        try:
            put(old, install)
        except BaseException:
            print("COULDN'T PUT IT BACK. The old files are in %s" % safe, file=sys.stderr)
            raise
        remove(safe)
        print("%s is back" % before, file=sys.stderr)
        if hashes(install / "data") == data:  # so failed tries don't push older backups out of the 5
            patiently(lambda p: p.unlink(), backup)
            print("The data is unchanged, so its new backup was deleted again", file=sys.stderr)
        raise
    with contextlib.suppress(FileNotFoundError):  # an update that was cut off is over now
        patiently(lambda p: p.unlink(), install / "update-unfinished.txt")
    remove(safe)
    print("Installed %d files, all the same as in the zip. python %s" % (len(files), "was replaced" if changes_python else "didn't change"))
    print("Data (%d files) and %d earlier backups are unchanged" % (len(data), len(backups)))

    ours = sorted((p for p in (install / "backups").iterdir() if OUR_BACKUP.fullmatch(p.name)),
                  key=lambda p: OUR_BACKUP.fullmatch(p.name)[1], reverse=True)
    for path in ours[KEEP_BACKUPS:]:
        patiently(lambda p: p.unlink(), path)
        print("Deleted the oldest backup, %s" % path.name)
    print("%s is installed. It was %s" % (version, before))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("command", choices=("start-check", "install"))
    options.add_argument("--zip", type=Path, required=True, help="the release's full zip")
    options.add_argument("--install", type=lambda text: Path(text).resolve(), required=True, help="the installed Network Scanner folder")
    chosen = options.parse_args()
    install = chosen.install
    try:
        need(all((install / name).exists() for name in ("app/VERSION.txt", "python/python.exe", "data/settings.json")),
             "%s isn't an installed Network Scanner with data" % install)
        files, small = read_release(chosen.zip)
        print("%s: matches this checkout" % chosen.zip.name)
        if chosen.command == "install":
            install_release(files, small, install)
        else:
            check_update_zip(installed(install), files, small)
            start_check(files, install / "data")
    except (Failed, OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print("FAILED: %s" % error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
