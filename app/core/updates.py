"""Settings > About: "Check for updates" and "Install update". Both go online only when they are chosen.

The app-only zip of the newest release is downloaded and checked in memory while the app runs. The app then stops its
server, and the same Python swaps the files and starts the new version in the same window. Files are written one by
one and folders are never renamed, as OneDrive marks folders read-only. If anything fails, the old files go back.

When the python folder changes too, it comes from the newest full zip. Windows won't replace a program that runs, so
the old app and Python are copied to a temporary folder, and that copy finishes the update in a window of its own.
data is never touched, and in backups only the oldest of the updater's own backups are deleted.

When the swap is cut off, as by a power loss, UNFINISHED stays behind. The launcher then puts the old files back.
"""
import ctypes
import glob
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile

from . import winhttp
from .backups import UNSAFE
from .vendors import UpdateError

PROJECT = "cdeboda/network-scanner"
NEWEST = "https://api.github.com/repos/%s/releases/latest" % PROJECT
RECENT = "https://api.github.com/repos/%s/releases" % PROJECT
# The links are made here, so an answer from GitHub can't send anyone to another website.
PAGE = "https://github.com/%s/releases/tag/v%s"
DOWNLOAD = "https://github.com/%s/releases/download/v%s/%s"
MAX_ANSWER, MAX_ZIP, MAX_FILES = 5_000_000, 50_000_000, 200_000_000
OURS = ("app", "python")  # an update makes these folders exactly like the release
NEVER = ("data", "backups")
TOP = "Network Scanner/"  # the folder inside the full zip
PORTS = range(8737, 8757)  # the ones main.py tries
START_SECONDS = 90
UNFINISHED = "update-unfinished.txt"  # beside the launcher while files are swapped, with the name of the temporary folder
NOT_UPDATE = "The download is not a Network Scanner update, so it was not installed."
OLD = "network-scanner-old-"  # temporary folders with the version that is being replaced
BACKUP = "_before_update"
KEEP_BACKUPS = 5
OUR_BACKUP = re.compile(r"Network_Scanner_backup_(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)%s(?:_\d+)?\.zip" % BACKUP)


def _parts(version):
    return tuple(int(part) for part in version.split("."))


# --- asking GitHub -------------------------------------------------------------
def _fetch(url, kind, limit, seconds, arrived=None):
    try:
        # GitHub refuses requests without a name. The version in use is not sent.
        return winhttp.fetch(url, {"User-Agent": "Network-Scanner", "Accept": kind}, limit, seconds, arrived)
    except winhttp.NotTrusted:
        raise UpdateError("Windows could not confirm that this is the real GitHub website, so nothing was downloaded. "
                          "Antivirus software or a network filter that checks secure websites can cause this. "
                          "Check the computer's date, or try another network.")
    except urllib.error.HTTPError as error:
        if error.code in (403, 429):
            raise UpdateError("GitHub is not answering this network right now, or a network filter blocks it. Try again in an hour.")
        raise UpdateError("GitHub answered with error %d. Try again later." % error.code)
    except (OSError, http.client.HTTPException) as error:
        raise UpdateError("Could not reach GitHub (%s). Check the internet connection." % getattr(error, "reason", error))


def _version(release):
    return re.fullmatch(r"v(\d{1,5}\.\d{1,5}\.\d{1,5})", release["tag_name"]).group(1)


def _zip_name(version, kind):
    return "Network-Scanner-%s-%s.zip" % (version, kind)


def _asset(release, kind):
    """The SHA-256 and the size of a release's app-only or full zip, or ("", 0) when it has none."""
    name = _zip_name(_version(release), kind)
    asset = next((a for a in release.get("assets") or [] if a.get("name") == name), {})
    found, size = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest") or "")), asset.get("size")
    return found.group(1) if found else "", size if isinstance(size, int) and size > 0 else 0


def _sha(release, kind):
    return _asset(release, kind)[0]


def _ask(url, use):
    """use(GitHub's answer), with one message for an answer that makes no sense."""
    raw = _fetch(url, "application/vnd.github+json", MAX_ANSWER, 20)
    try:
        return use(json.loads(raw))
    except (ValueError, LookupError, TypeError, AttributeError):
        raise UpdateError("GitHub's answer could not be read. Try again later.")


def _is_source(root):
    """A copy made with Git, which "Install update" leaves alone. The About page says how to change that."""
    return os.path.exists(os.path.join(root, ".git"))


def check(root, version):
    """The newest release, whether it is newer than this version, and what changed since. Nothing is downloaded or changed."""
    def describe(releases):
        found = sorted(((_parts(_version(r)), r) for r in releases if not r.get("prerelease")), key=lambda pair: pair[0], reverse=True)
        release, newest = found[0][1], _version(found[0][1])
        newer = [r for parts, r in found if parts > _parts(version)]
        # Only the list of changes. A release can also say something for people who read it on GitHub.
        notes = {_version(r): "\n".join(line for line in str(r.get("body") or "").splitlines() if line.startswith("- ")) for r in newer}
        return {"newest": newest, "newer": bool(newer), "date": str(release.get("published_at") or "")[:10],
                "notes": "\n".join("## %s\n%s" % item for item in notes.items()) if len(notes) > 1 else notes.get(newest, ""),
                "versions": len(notes), "page": PAGE % (PROJECT, newest),
                "gitCopy": _is_source(root), "canInstall": bool(_sha(release, "app-only")) and not _is_source(root)}

    return _ask(RECENT, describe)


def _get_zip(version, kind, sha, size, tell):
    """The files of a release's zip, after checking it. tell(kind, bytes so far, size) is called while it arrives."""
    tell(kind, 0, size)
    raw = _fetch(DOWNLOAD % (PROJECT, version, _zip_name(version, kind)), "application/octet-stream", MAX_ZIP, 60,
                 lambda done: tell(kind, done, size))
    if hashlib.sha256(raw).hexdigest() != sha:
        raise UpdateError("The download is incomplete or was changed on the way, so it was not installed. Try again.")
    files = unpack(raw, TOP if kind == "full" else "")
    if files["app/VERSION.txt"].split()[:1] != [version.encode()]:
        raise UpdateError("The download is not version %s, so it was not installed." % version)
    return files


def download(root, version, wanted, tell=lambda kind, done, size: None):
    """{path: content} of the release that was shown, after checking it. python is in it only when it changed."""
    if _is_source(root):
        raise UpdateError("This copy was made with Git, so it can't update itself. Quit the app, rename the hidden .git folder beside Network Scanner.bat to git-old, and try again.")
    newest, sha, size = _ask(NEWEST, lambda release: (_version(release), *_asset(release, "app-only")))
    if newest != wanted or _parts(newest) <= _parts(version):
        raise UpdateError("The newest release has changed. Choose Check for updates again.")
    if not sha:
        raise UpdateError("This release can't be installed from here. Use the download page.")
    files = _get_zip(newest, "app-only", sha, size, tell)
    if any(n.startswith("python/") for n in files):
        raise UpdateError(NOT_UPDATE)
    mark = files["app/PYTHON.txt"].split()
    if mark != _read(os.path.join(root, "app", "PYTHON.txt")).split():
        # A release without a full zip uses the same Python as the last one that has it.
        full = _ask(RECENT, lambda releases: max(((_parts(_version(r)), _version(r), *_asset(r, "full")) for r in releases
                                                 if _sha(r, "full") and _parts(_version(r)) <= _parts(newest)), default=None))
        parts = _get_zip(full[1], "full", full[2], full[3], tell) if full else {"app/PYTHON.txt": b""}
        if parts["app/PYTHON.txt"].split() != mark or "python/python.exe" not in parts:
            raise UpdateError("Version %s needs a newer Python that is not in the release. Nothing was changed." % newest)
        files.update({n: c for n, c in parts.items() if n.startswith("python/")})
    return files


def unpack(raw, top):
    """The files in the zip, all inside the folder top. data and backups can't be in it."""
    bad = UpdateError(NOT_UPDATE)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = {e.filename[len(top):]: e for e in archive.infolist() if not e.is_dir() and e.filename.startswith(top)}
            if len({n.lower() for n in entries}) != sum(not e.is_dir() for e in archive.infolist()) \
                    or sum(e.file_size for e in entries.values()) > MAX_FILES:
                raise bad
            for name in entries:
                parts = name.split("/")
                first = parts[0].lower()
                if any(UNSAFE.search(p) for p in parts) or first in NEVER or first[0] == "." \
                        or first in OURS and (parts[0] != first or len(parts) < 2):
                    raise bad
            if not {"app/main.py", "app/VERSION.txt", "app/PYTHON.txt"} <= set(entries):
                raise bad
            return {n: archive.read(e) for n, e in entries.items()}
    except UpdateError:
        raise
    except Exception:  # damaged in any of many ways
        raise bad


# --- swapping the files, after the server has stopped ------------------------------
class _Bar:
    """A line of text in the black window, with a bar under it that moves with every call. Showing it never stops an update."""
    WIDTH = 40

    def __init__(self, text, total):
        self.total, self.done, self.shown = max(total, 1), 0, -1
        try:
            self.live = sys.stdout.isatty()  # in a file every step of the bar would be a line
        except (AttributeError, ValueError):
            self.live = False
        self._print(text + "\n")

    def __call__(self):
        self.done = min(self.done + 1, self.total)
        percent = self.done * 100 // self.total
        if self.live and percent != self.shown:
            self.shown = percent
            self._print("\r  [%s] %3d%%" % (("#" * (percent * self.WIDTH // 100)).ljust(self.WIDTH, "."), percent) + "\n" * (percent == 100))

    @staticmethod
    def _print(text):
        try:
            print(text, end="", flush=True)
        except (OSError, ValueError, AttributeError):
            pass


def _no_bar():
    pass


def _patiently(work, path):
    """Do work(path). A read-only file is made writable, and one held by a virus scanner or OneDrive gets a moment."""
    for wait in (0.1, 0.3, 0.6, 1, 2, 0):
        try:
            return work(path)
        except FileNotFoundError:
            raise
        except PermissionError:
            if not wait:
                raise
            if os.path.isfile(path):
                try:
                    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                except OSError:
                    pass
            time.sleep(wait)


def _read(path):
    with open(path, "rb") as handle:
        return handle.read()


def _path(root, name):
    return os.path.join(root, *name.split("/"))


def _replaced(root, files):
    """The files here that an update replaces: whole folders of ours, and single files anywhere else."""
    names = {n for n in files if n.split("/")[0] not in OURS and os.path.isfile(_path(root, n))}
    for ours in {n.split("/")[0] for n in files} & set(OURS):
        for folder, folders, found in os.walk(os.path.join(root, ours)):
            folders[:] = [f for f in folders if f != "__pycache__"]
            names.update(os.path.relpath(os.path.join(folder, n), root).replace(os.sep, "/") for n in found)
    return names


def _installed(root, files, one=_no_bar):
    """{path: content} of _replaced(). one() is called after each file."""
    found = {}
    for name in _replaced(root, files):
        found[name] = _patiently(_read, _path(root, name))
        one()
    return found


def _write(files, root, one=_no_bar):
    for name, content in files.items():
        path = os.path.join(root, *name.split("/"))

        def save(target):
            with open(target, "wb") as handle:
                handle.write(content)

        os.makedirs(os.path.dirname(path), exist_ok=True)
        _patiently(save, path)
        one()


def _put(files, root, remove=(), text=""):
    """Write the files, and make the folders of ours that they are in exactly like them. The text is shown with a bar."""
    one = _Bar(text, len(_replaced(root, files)) + 2 * len(files)) if text else _no_bar  # read, write and compare
    now = _installed(root, files, one)
    changed = {n: c for n, c in files.items() if now.get(n) != c}
    for _ in range(len(files) - len(changed)):
        one()
    _write(changed, root, one)
    for name in (now.keys() - files.keys()) | {n for n in remove if os.path.isfile(_path(root, n))}:
        _patiently(os.remove, _path(root, name))
    if _installed(root, files, one) != files:
        raise OSError("the files in the folder don't match the update")


def _hello(port):
    """What the app on this port says about itself, or {}. Windows takes seconds to refuse a closed port, so ask that first."""
    with socket.socket() as probe:
        probe.settimeout(0.2)
        if probe.connect_ex(("127.0.0.1", port)):
            return {}
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:%d/api/hello" % port, timeout=1) as reply:
            answer = json.load(reply)
        return answer if answer.get("app") == "network-scanner" else {}
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return {}


def _python(root):
    """The Python in this folder. Outside Windows there is none, and the one in use does."""
    path = os.path.join(root, "python", "python.exe")
    return path if os.name == "nt" and os.path.exists(path) else sys.executable


def _command(root, *arguments):
    return [_python(root), "-I", "-B", "-X", "utf8", os.path.join(root, "app", "main.py"), *arguments]


def _start(root, port):
    """Start the app that is in the folder now, in this window. Its process, and the port it answers on or None."""
    process = subprocess.Popen(_command(root, "--no-browser", "--port=%d" % port), cwd=root)
    data, end = os.path.normcase(os.path.join(root, "data")), time.time() + START_SECONDS
    others = time.time() + 5  # the app gets the same port unless another program took it, and closed ports answer slowly
    while time.time() < end and process.poll() is None:
        for candidate in [port] + [p for p in PORTS if p != port and time.time() > others]:
            if os.path.normcase(_hello(candidate).get("folder", "")) == data:
                return process, candidate
        time.sleep(0.3)
    if process.poll() is None:  # only the one started here
        process.kill()
        process.wait()
    return process, None


def _tidy(folder):
    """Keep only the newest of the backups made before an update. Every other backup stays."""
    try:
        ours = sorted((n for n in os.listdir(folder) if OUR_BACKUP.fullmatch(n)), key=lambda n: OUR_BACKUP.fullmatch(n)[1], reverse=True)
        for name in ours[KEEP_BACKUPS:]:
            os.remove(os.path.join(folder, name))
    except OSError:
        pass


def _temp():
    """Where the launcher looks too."""
    folder = os.environ.get("TEMP", "")
    return folder if os.name == "nt" and os.path.isdir(folder) else tempfile.gettempdir()


def clean():
    """Delete temporary folders of finished updates, and very old ones. One whose Python still runs stays."""
    for folder in glob.glob(os.path.join(glob.escape(_temp()), OLD + "*")):
        try:
            finished = os.path.exists(os.path.join(folder, "done")) or time.time() - os.path.getmtime(folder) > 14 * 86400
        except OSError:
            continue
        if not finished:
            continue
        try:
            os.remove(os.path.join(folder, "old", "python", "python.exe"))  # refused while it runs
        except FileNotFoundError:
            pass
        except OSError:
            continue
        for part in (os.path.join(folder, "new"), os.path.join(folder, "old")):
            shutil.rmtree(part, ignore_errors=True)
            if os.path.exists(part):
                break  # "done" stays, so the next start tries again
        else:
            shutil.rmtree(folder, ignore_errors=True)


def install(root, files, port, show):
    """Install the update and start the new version. The app's server must have stopped.

    Returns when the app that was started stops, or when another window has taken over.
    """
    signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl+C can't stop this halfway. The app started below still gets it
    print("\nInstalling version %s. Keep this window open." % _named(files), flush=True)
    work = None
    try:
        python = any(n.startswith("python/") for n in files)
        one = _Bar("Step 1 of 3: saving a copy of the version you have", 2 * len(_replaced(root, files)) + python * len(files))
        old = _installed(root, files, one)
        work = tempfile.mkdtemp(prefix=OLD, dir=_temp())
        _write(old, os.path.join(work, "old"), one)  # on disk too, in case this is interrupted
        if python:
            _hand_over(root, files, work, port, show, one)
            print("This version has a newer Python. Another window finishes the update, and this one closes.", flush=True)
            return 0
    except Exception as error:
        return _go_back(root, files, None, work, port, show, error)
    return _swap(root, files, old, work, port, show)


def _named(files):
    return files["app/VERSION.txt"].split()[0].decode()


def _hand_over(root, files, work, port, show, one):
    """Start the copy of the old version in the work folder. It waits until this Python has stopped, then runs finish()."""
    _write(files, os.path.join(work, "new"), one)
    _write({"plan.json": json.dumps({"root": root, "port": port, "show": show}).encode()}, work)
    process = subprocess.Popen(_command(os.path.join(work, "old"), "--finish-update"), cwd=work,
                               creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    end = time.time() + 30
    while not os.path.exists(os.path.join(work, "ready")):
        if process.poll() is not None or time.time() > end:
            if process.poll() is None:
                process.kill()
                process.wait()
            raise OSError("the window that finishes the update did not open")
        time.sleep(0.1)


def finish(copy):
    """Finish an update of the python folder. Runs from the copy of the old version, in a window of its own."""
    signal.signal(signal.SIGINT, lambda *_: None)
    work = os.path.dirname(copy)
    plan = json.loads(_read(os.path.join(work, "plan.json")))
    root, port, show = plan["root"], plan["port"], plan["show"]
    files, old = _tree(os.path.join(work, "new")), _tree(copy)
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW("Network Scanner")
    print("Installing version %s with a newer Python. Keep this window open." % _named(files), flush=True)
    _write({"ready": b""}, work)
    try:
        _wait_until_free(os.path.join(root, "python", "python.exe"))
    except OSError:
        code = _go_back(root, files, None, work, port, show, OSError("the old Python is still in use"))
    else:
        code = _swap(root, files, old, work, port, show)
    if code:
        try:
            input("\nPress Enter to close this window.")
        except EOFError:
            pass
    return code


def _tree(folder):
    return {os.path.relpath(os.path.join(place, n), folder).replace(os.sep, "/"): _read(os.path.join(place, n))
            for place, _, names in os.walk(folder) for n in names}


def _wait_until_free(path):
    """Windows refuses to open a program for writing while it runs."""
    end = time.time() + 60
    while os.path.exists(path):
        try:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            with open(path, "r+b"):
                return
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.2)


_held = []  # the open file that says this update is running


def _swap(root, files, old, work, port, show):
    """Put the files in place and start the new version. If either fails, the old version goes back."""
    try:
        # Windows can't delete a file that is open, so the launcher sees that an update is running.
        _held.append(open(os.path.join(work, "busy"), "wb"))
        _write({UNFINISHED: os.path.basename(work).encode()}, root)
        _put(files, root, text="Step 2 of 3: copying the new files")
        _Bar._print("Step 3 of 3: starting the new version\n")
        process, found = _start(root, port)
        if found is None and process.returncode != 0:  # 0: it started, and was closed right away
            raise OSError("the new version did not start")
    except Exception as error:
        return _go_back(root, files, old, work, port, show, error)
    _tidy(os.path.join(root, "backups"))
    return _stay(root, process, found, work, port, show)


def _go_back(root, files, old, work, port, show, error):
    """Put the old files back, if any were replaced, and start the old version."""
    print("\nVersion %s could not be installed: %s." % (_named(files), error), flush=True)
    if old is not None:
        try:
            _put(old, root, files.keys() - old.keys(), "Putting the old files back")
        except Exception as problem:
            print("The old version could not be put back either: %s.\nIts files are in %s\nYour data was not changed. "
                  "Start Network Scanner again to try once more."
                  % (problem, os.path.join(work, "old")), flush=True)
            return 1
    print("The version you had is still installed. Starting it again.", flush=True)
    process, found = _start(root, port)
    return _stay(root, process, found, work, port, show)


def _stay(root, process, found, work, port, show):
    """Clean up, and keep this window until the app that runs in it stops."""
    if _held:
        try:
            _patiently(os.remove, os.path.join(root, UNFINISHED))
        except OSError:
            pass  # the launcher then puts the old version back at the next start
        _held.pop().close()
    if work and os.path.exists(os.path.join(work, "plan.json")):
        _write({"done": b""}, work)  # this Python may run from there, so a later start deletes it
    elif work:
        shutil.rmtree(work, ignore_errors=True)
    if found and found != port and show:  # the open page only knows the old address
        webbrowser.open("http://127.0.0.1:%d/" % found)
    return process.wait()
