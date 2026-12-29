"""Start Network Scanner: run the local server and open it in the browser."""
import json
import os
import sys
import threading
import urllib.request
import webbrowser

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DATA = os.path.join(ROOT, "data")
sys.path[:0] = [APP, os.path.join(APP, "lib")]
FIRST_PORT = 8737


def remove_old_documents():
    """Remove the README.txt and CHANGELOG.txt that versions before 1.14.0 put beside the launcher."""
    for name in ("README", "CHANGELOG"):
        old = os.path.join(ROOT, name + ".txt")
        try:
            with open(old, "rb") as handle:
                ours = handle.read(15) == b"NETWORK SCANNER"
            if ours and os.path.exists(os.path.join(ROOT, name + ".md")):
                os.remove(old)
        except OSError:
            pass


def already_running(port):
    """True when a copy of this same folder is already serving on port."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:%d/api/hello" % port, timeout=2) as reply:
            hello = json.load(reply)
        return hello.get("app") == "network-scanner" and \
            os.path.normcase(hello.get("folder", "")) == os.path.normcase(DATA)
    except (OSError, ValueError, AttributeError):
        return False


def main():
    from core import updates
    if "--finish-update" in sys.argv:
        return updates.finish(ROOT)
    updates.clean()
    from core.server import App, Handler, Server
    with open(os.path.join(APP, "VERSION.txt"), encoding="utf-8") as handle:
        version = handle.readline().strip()  # the build date is on the next line
    show = "--no-browser" not in sys.argv
    try:
        os.makedirs(DATA, exist_ok=True)
        probe = os.path.join(DATA, ".write-test")
        with open(probe, "w"):
            pass
        os.remove(probe)
    except OSError:
        print("Network Scanner cannot save to its data folder:\n  %s\n"
              "Move the whole folder somewhere you can write to, such as Documents." % DATA)
        return 1
    remove_old_documents()
    server = None
    ports = list(range(FIRST_PORT, FIRST_PORT + 20))
    wanted = [p for p in ports if "--port=%d" % p in sys.argv]  # after an update, where the open page looks for it
    for port in wanted + [p for p in ports if p not in wanted]:
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            if already_running(port):
                print("Network Scanner is already running. Opening it in your browser.")
                if show:
                    webbrowser.open("http://127.0.0.1:%d/" % port)
                return 0
    if server is None:
        print("Network Scanner could not find a free port on this computer.")
        return 1
    try:
        app = Handler.app = App(APP, DATA, version)
    except PermissionError as error:
        print("Network Scanner could not open its data folder, because another program is using it:\n  %s\n"
              "Close programs that use the folder, then start Network Scanner again." % (error.filename or DATA))
        return 1
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = "http://127.0.0.1:%d/" % port
    print("Network Scanner %s is running.\n\n  %s\n\nKeep this window open while you use it. "
          "Close it, or choose Quit in the app, to stop." % (version, address), flush=True)
    if show:
        webbrowser.open(address)
    try:
        while not app.quit.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    if app.live and app.live.state == "running":
        app.live.stop.set()
        app.live.thread.join(15)
        app.finish(app.live)
    server.stop()
    if app.update:
        return updates.install(ROOT, app.update, port, show)
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # do not wait for a slow name lookup
