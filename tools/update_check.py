"""Try "Install update" on a pretend install, on Windows. Standard library only. Nothing goes online.

    python tools/update_check.py --zip FULL_ZIP [--jobs 6]

FULL_ZIP is the full zip made by build.py. It is extracted to a temporary folder with an empty data folder, and
started with the launcher. In that copy only, the function that asks GitHub reads made-up releases from a folder
instead. Every case starts from a fresh copy, and checks which version runs and every file afterwards.
Several run side by side. --jobs 1 runs them one by one, which helps to find out why one fails.
"""
import argparse
import concurrent.futures
import hashlib
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install import PORTS, TOP, Failed, ask, hello, need, patiently, read_folder, same_folder, temporary, version_of, write_files

NEXT = "99.0.0"
UNFINISHED = "update-unfinished.txt"
PRETEND = '''

def _fetch(url, kind, limit, seconds, arrived=None):  # added by tools/update_check.py, in this copy only
    with open(os.path.join(%r, url.split("/")[-1]), "rb") as handle:
        return winhttp._body(handle.read, limit, arrived)


class _Copied:  # what the black window shows as error text also goes to a file
    def __init__(self, shown):
        self.shown = shown

    def write(self, text):
        with open(%r, "a", encoding="utf-8") as copy:
            copy.write(text)
        return self.shown.write(text)

    def __getattr__(self, name):
        return getattr(self.shown, name)


sys.stderr = _Copied(sys.stderr)
'''


CUT = '''

_whole = _put


def _put(files, root, remove=(), text=""):  # added by tools/update_check.py: stops halfway, like a power loss
    if files["app/VERSION.txt"].startswith(b"99."):
        _write(dict(list(files.items())[::2]), root)
        os._exit(9)
    _whole(files, root, remove, text)
'''


def zipped(files, top=""):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(top + name, content)
    return out.getvalue()


def publish(folder, files, damaged=False):
    """The made-up releases. The full zip is in the list of releases, as the app looks for it there."""
    small = zipped({n: c for n, c in files.items() if not n.startswith("python/")})
    zips = {"Network-Scanner-%s-app-only.zip" % NEXT: small, "Network-Scanner-%s-full.zip" % NEXT: zipped(files, TOP)}
    release = {"tag_name": "v" + NEXT, "body": "- **New:** Made up.",
               "assets": [{"name": n, "digest": "sha256:" + hashlib.sha256(z).hexdigest(), "size": len(z)} for n, z in zips.items()]}
    if damaged:
        zips = {n: z[:-100] for n, z in zips.items()}
    write_files({"latest": json.dumps(release).encode(), "releases": json.dumps([release]).encode(), **zips}, folder)


def address_of(install):
    with concurrent.futures.ThreadPoolExecutor(len(PORTS)) as pool:  # Windows is slow to say that a port is closed
        answers = list(pool.map(lambda port: hello(port, 0.2), PORTS))
    return next(("http://127.0.0.1:%d/" % port for port, answer in zip(PORTS, answers)
                 if same_folder(answer.get("folder", ""), install / "data")), None)


def launch(install):
    return subprocess.Popen([str(install / "Network Scanner.bat"), "--no-browser"], cwd=install, creationflags=subprocess.CREATE_NEW_CONSOLE)


class Browser:
    """Connections like those of an open page: one that waits, and one that keeps asking how far the update is."""
    def __init__(self, port):
        self.closed, self.asked = threading.Event(), 0
        self.waiting = self.connect(port)
        self.ask(self.waiting, "hello")
        self.thread = threading.Thread(target=self.poll, args=(port,), daemon=True)
        self.thread.start()

    @staticmethod
    def connect(port):
        return socket.create_connection(("127.0.0.1", port), 10)

    @staticmethod
    def ask(connection, name):
        connection.sendall(("GET /api/%s HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n" % name).encode())
        return connection.recv(65536)

    def poll(self, port):
        try:
            with self.connect(port) as connection:
                while not self.closed.wait(0.02) and self.ask(connection, "update"):
                    self.asked += 1
        except OSError:
            pass  # the app ended the connection, as it should

    def close(self):
        self.closed.set()
        self.thread.join(15)
        self.waiting.close()


def cut_off(install):
    """Whether the updater stopped halfway: its mark is there, and it no longer holds its file open."""
    mark = install / UNFINISHED
    if not mark.exists():
        return False
    try:
        (Path(tempfile.gettempdir()) / mark.read_text() / "busy").unlink(missing_ok=True)
        return True
    except OSError:
        return False


def wait_for(find, seconds, message):
    end = time.time() + seconds
    while time.time() < end:
        found = find()
        if found:
            return found
        time.sleep(0.3)
    raise Failed(message)


def program_files(install):
    return {n: c for n, c in read_folder(install).items() if not n.startswith(("data/", "backups/")) and "__pycache__" not in n}


def case(name, files, change, version, damaged=False, hold=None, cut=False):
    """Install the release that change() makes, then compare. version is the one that must run afterwards."""
    with temporary() as folder:
        install, web, errors = folder / "Network Scanner", folder / "web", folder / "errors.txt"
        old = {**files, "app/core/updates.py": files["app/core/updates.py"] + (PRETEND % (str(web), str(errors)) + CUT * cut).encode(), "app/dropped.py": b"x"}
        new = {**files, "app/VERSION.txt": (NEXT + "\r\n2099-01-01\r\n").encode(), **change}
        write_files(old, install)
        (install / "data").mkdir()
        write_files({"mine.txt": b"mine"}, install)
        publish(web, new, damaged)
        window = launch(install)
        address = wait_for(lambda: address_of(install), 60, "The pretend install didn't start")
        try:
            ask(address, "api/settings", b'{"theme": "dark"}')
            shown = json.loads(ask(address, "api/newest", b"{}"))
            need(shown["newer"] and shown["canInstall"], "The new release isn't offered")
            port = int(address.rsplit(":", 1)[1].strip("/"))
            before, browser = hello(port)["started"], Browser(port)
            held = open(install / hold, "rb") if hold else None  # Windows then refuses to delete it
            try:
                try:
                    ask(address, "api/update", json.dumps({"version": NEXT}).encode())
                    need(not damaged, "A damaged download was accepted")
                except urllib.error.HTTPError as error:
                    need(damaged and error.code == 400, "The update was refused: %s" % error.read().decode("utf-8", "replace"))

                if cut:
                    wait_for(lambda: cut_off(install), 90, "The update wasn't cut off")
                    if window.poll() is None:  # it waits for a key, as after a real error
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(window.pid)], capture_output=True)
                    need(program_files(install) != old, "Nothing was replaced before the cut")
                    launch(install)

                def again():
                    now = address_of(install)
                    return now and (damaged or hello(int(now.rsplit(":", 1)[1].strip("/"))).get("started") != before) and now

                address = wait_for(again, 240, "The app didn't start again")
            finally:
                browser.close()
                if held:
                    held.close()
            need(browser.asked, "The page never heard how far the update was")
            need(json.loads(ask(address, "api/state"))["version"] == version, "The wrong version runs")
            wait_for(lambda: not (install / UNFINISHED).exists(), 20, "The mark of an unfinished update is still there")
            need(json.loads(ask(address, "api/settings", b"{}"))["theme"] == "dark", "The data changed")
            want = dict(new) if version == NEXT else dict(old)
            want["mine.txt"] = b"mine"
            now = program_files(install)
            wrong = [n for n in want.keys() | now.keys() if want.get(n) != now.get(n)]
            need(not wrong, "%d files are wrong, such as %s" % (len(wrong), wrong[:3]))
            backups = [p.name for p in (install / "backups").glob("*_before_update.zip")] if (install / "backups").exists() else []
            need(len(backups) == (0 if damaged else 1), "There are %d backups" % len(backups))
        finally:
            address = address_of(install)
            if address:
                ask(address, "api/quit", b"{}")
                wait_for(lambda: not address_of(install), 30, "The app didn't quit")
                patiently(lambda p: p.open("r+b").close(), install / "python" / "python.exe")
        text = errors.read_text(encoding="utf-8") if errors.exists() else ""
        need("Traceback" not in text, "The black window showed error text: %s" % (text.strip().splitlines() or [""])[-1])
        print("OK: %s" % name, flush=True)


def leftovers():
    """Temporary folders that the updater made. The one of a Python update goes at the next start of the app."""
    return set(Path(tempfile.gettempdir()).glob("network-scanner-old-*"))


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--zip", type=Path, required=True, help="the full zip")
    options.add_argument("--jobs", type=int, default=6, help="how many cases run side by side")
    chosen = options.parse_args()
    need(sys.platform == "win32", "This needs Windows")
    with zipfile.ZipFile(chosen.zip) as archive:
        files = {n[len(TOP):]: archive.read(n) for n in archive.namelist() if not n.endswith("/")}
    now, mark = version_of(files), {"app/PYTHON.txt": b"99.0.0 made-up\r\n"}
    python = {**mark, "python/added.txt": b"x"}
    broken = {"app/main.py": b"raise SystemExit(3)\r\n"}
    cases = (("a normal update, with a new launcher and a new folder", {"Network Scanner.bat": files["Network Scanner.bat"] + b"rem new\r\n", "extra/new.txt": b"x"}, NEXT, {}),
             ("an update with a newer Python", python, NEXT, {}),
             ("a damaged download changes nothing", {}, now, {"damaged": True}),
             ("a version that doesn't start is undone", broken, now, {}),
             ("a version with a newer Python that doesn't start is undone", {**python, **broken}, now, {}),
             ("a Python that doesn't work is undone", {**python, "python/python.exe": b"not a program"}, now, {}),
             ("a file that can't be deleted undoes the update", {}, now, {"hold": "app/dropped.py"}),
             ("a file that can't be deleted undoes the update with a newer Python", python, now, {"hold": "app/dropped.py"}),
             ("an update that is cut off is undone at the next start", {}, now, {"cut": True}),
             ("an update with a newer Python that is cut off is undone at the next start", python, now, {"cut": True}))
    before = leftovers()

    def run(one):
        name, change, version, more = one
        try:
            case(name, files, change, version, **more)
            return 0
        except (Failed, OSError, ValueError, KeyError) as error:
            print("FAILED: %s: %s" % (name, error), flush=True)
            return 1

    with concurrent.futures.ThreadPoolExecutor(chosen.jobs) as pool:
        failed = sum(pool.map(run, cases))
    left = [p for p in leftovers() - before if not (p / "done").exists()]
    need(not left, "%d temporary folders were left without a mark to delete them" % len(left))
    print("%d of %d cases passed, with %d program files compared each time" % (len(cases) - failed, len(cases), len(files)))
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failed as error:
        sys.exit("FAILED: %s" % error)
