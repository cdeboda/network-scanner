"""Start Network Scanner: run the local server and open it in the browser."""
import json
import os
import shutil
import sys
import threading
import urllib.request
import webbrowser

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DATA = os.path.join(ROOT, "data")
sys.path[:0] = [APP, os.path.join(APP, "lib")]
FIRST_PORT = 8737


def refresh_documents():
    """Keep the readme and changelog beside the launcher in step with the app folder."""
    for name in ("README.txt", "CHANGELOG.txt"):
        source, target = os.path.join(APP, "docs", name), os.path.join(ROOT, name)
        try:
            with open(source, "rb") as handle:
                wanted = handle.read()
            try:
                with open(target, "rb") as handle:
                    if handle.read() == wanted:
                        continue
            except FileNotFoundError:
                pass
            shutil.copyfile(source, target)
        except OSError:
            pass


def already_running(port):
    """True when a copy of this same folder is already serving on port."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:%d/api/hello" % port, timeout=2) as reply:
            hello = json.load(reply)
        return hello.get("app") == "ping-sweep" and \
            os.path.normcase(hello.get("folder", "")) == os.path.normcase(DATA)
    except (OSError, ValueError, AttributeError):
        return False


def main():
    from pingsweep.server import App, Handler, Server
    with open(os.path.join(APP, "VERSION"), encoding="utf-8") as handle:
        version = handle.read().strip()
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
    refresh_documents()
    server = None
    for port in range(FIRST_PORT, FIRST_PORT + 20):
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
    server.shutdown()
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # do not wait for a slow name lookup
