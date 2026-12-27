"""Open the app in a hidden browser on a copy of a data folder and check the screens you name.

    python tools/browser_check.py --data data --tabs "Free IPs"
    python tools/browser_check.py --data data --tabs all --settings all --themes dark,light --shots shots

Name only the screens that changed. Check both themes when colors or layout changed. It fails (exit code 1) on a
browser error, an error message in the app, a request the app refuses, a screen that doesn't open, or one wider than
the window. It doesn't judge how a screen looks: use --shots and look at the pictures. They can show real devices, so
keep them out of the repository. What it prints has no device names or addresses.

Needs Playwright for Python and its Chromium, or an installed browser (--browser chrome, or the path of one).
The app and the data are copied to a temporary folder, deleted at the end, and the original data is only read.
It never scans or updates anything, and the browser can reach nothing but the copy.
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import install

TABS = {"Scan": "scan", "Devices": "devices", "Compare": "compare", "Free IPs": "free", "History": "history"}
SETTINGS = {"Profiles": "profile", "Scan settings": "scan", "Profile rules": "own", "Global rules": "global", "Built-in rules": "rules",
            "Manufacturers": "vendors", "Appearance": "look", "Backup": "data", "About": "about"}


def pick(text, names):
    names = list(names)
    if text == "all":
        return names
    chosen = [t.strip() for t in text.split(",") if t.strip()]
    unknown = [c for c in chosen if c not in names]
    if unknown:
        sys.exit("Unknown screen: %s. Choose from: %s" % (", ".join(unknown), ", ".join(names)))
    return chosen


def copy_app(app, data, folder):
    """A complete copy of the app and its data that follows the browser's light or dark setting."""
    shutil.copytree(app / "app", folder / "app", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("README.md", "CHANGELOG.md"):
        shutil.copy(app / name, folder)
    shutil.copytree(data, folder / "data")
    path = folder / "data" / "settings.json"
    settings = json.loads(path.read_text("utf-8-sig"))
    path.write_text(json.dumps({**settings, "theme": "system"}), "utf-8")


def check(page, name, area, shots, problems):
    """Look at the screen that is open now. area is the part of the page that must show."""
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    if not page.locator(area).is_visible() or not page.locator(area).inner_text().strip():
        problems.append("%s: it didn't open, or is empty" % name)
    if page.locator("#message.error:visible, #settings-message.error:visible").count():
        problems.append("%s: the app shows an error message" % name)
    if page.evaluate("() => [document.documentElement, document.querySelector('#settings-body')].some(e => e.scrollWidth > e.clientWidth + 1)"):
        problems.append("%s: wider than the window" % name)
    if shots:
        page.screenshot(path=shots / (re.sub(r"\W+", "-", name.lower()) + ".png"))
    print("checked", name)


def walk(page, address, theme, tabs, sections, shots, problems):
    """Open each screen of one theme."""
    page.set_default_timeout(15000)
    page.on("pageerror", lambda error: problems.append("%s: browser error: %s" % (theme, error)))
    page.on("console", lambda message: message.type == "error" and problems.append("%s: browser console: %s" % (theme, message.text)))
    page.on("response", lambda reply: reply.status >= 400 and problems.append(
        "%s: %d from %s" % (theme, reply.status, reply.url.split("?")[0].replace(address, "/"))))
    page.route(lambda url: not url.startswith(address), lambda route: route.abort())
    page.goto(address)
    page.locator("#profile option").first.wait_for(state="attached")
    for tab in tabs:
        page.locator("nav [data-tab=%s]" % TABS[tab]).click()
        check(page, "%s %s" % (theme, tab), "#tab-" + TABS[tab], shots, problems)
    if sections:
        page.locator("#open-settings").click()
    for section in sections:
        page.locator("#settings-nav [data-set=%s]" % SETTINGS[section]).click()
        check(page, "%s Settings %s" % (theme, section), "#set-" + SETTINGS[section], shots, problems)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--data", type=Path, required=True, help="data folder to copy; the original is only read")
    options.add_argument("--app", type=Path, default=install.REPO, help="the folder with app, README.md and CHANGELOG.md (default: this checkout)")
    options.add_argument("--python", default=sys.executable, help="the Python that runs the app, such as python/python.exe")
    options.add_argument("--tabs", default="Scan", help='comma-separated, "all", or "" for none')
    options.add_argument("--settings", default="", help='sections of Settings, comma-separated or "all"')
    options.add_argument("--themes", default="dark", help="dark, light or dark,light")
    options.add_argument("--width", type=int, default=1440)
    options.add_argument("--shots", type=Path, help="save a picture of each screen in this folder")
    options.add_argument("--browser", default="", help='"chrome", "msedge" or the path of a browser (default: Playwright\'s own)')
    chosen = options.parse_args()
    tabs, sections, themes = pick(chosen.tabs, TABS), pick(chosen.settings, SETTINGS), pick(chosen.themes, ["dark", "light"])
    if not (chosen.data / "settings.json").is_file():
        sys.exit("%s isn't a data folder of the app" % chosen.data)
    if chosen.shots:
        chosen.shots.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import Error, sync_playwright
    browser = {"executable_path": chosen.browser} if Path(chosen.browser).is_file() else {"channel": chosen.browser or None}

    problems = []
    try:
        with install.temporary() as folder:
            copy_app(chosen.app, chosen.data, folder)
            with install.running_copy(folder, chosen.python) as address, sync_playwright() as playwright:
                window = playwright.chromium.launch(**browser)
                for theme in themes:
                    page = window.new_page(viewport={"width": chosen.width, "height": 1000}, color_scheme=theme)
                    walk(page, address, theme, tabs, sections, chosen.shots, problems)
                    page.close()
                window.close()
    except (install.Failed, Error) as error:
        problems.append(str(error))
    print("\n".join(["PROBLEMS:"] + problems) if problems else "No problems found.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
