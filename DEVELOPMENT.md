# Working on Network Scanner

For what the app does and how to use it, see [README.md](README.md). For what changed, see [CHANGELOG.md](CHANGELOG.md). Ideas for later are in [LATER.md](LATER.md).

| Path | What it is |
| --- | --- |
| `app/core` | The scanner and its local web server, in standard Python |
| `app/web` | The page, in plain JavaScript |
| `app/defaults` | Default settings, built-in device rules and the manufacturer list |
| `app/lib` | openpyxl, the only bundled library |
| `tests` | Unit tests, and a pretend network for Linux |
| `build.py` | Makes the two release zips |
| `Setup.bat`, `tools/setup-windows.ps1` | Get the `python` folder after a source download. Not in the zips |
| `tools/python-package.json` | The Python version, its SHA-256 and the parts left out, for both `build.py` and `Setup.bat` |
| `app/PYTHON.txt` | A mark for the `python` folder that goes with this version. When it changes, "Install update" also replaces `python`, from the newest full zip. `build.py` says what it must be |
| `tools/check_release.py` | Checks the zips before a release and writes its notes |
| `tools/check_private.py` | Looks for details of your own network in the source, new commits and zips. Prints counts and places only |
| `tools/browser_check.py` | Opens the screens you name in a hidden browser, on a copy of a data folder |
| `tools/update_check.py` | Tries "Install update" on a pretend install on Windows, with updates that work and that fail |
| `tools/install.py` | Tries a release on a copy of the data, then backs up the data and installs it |

```
python3 -I tests/test_app.py
python3 build.py
```

`build.py` puts the full and app-only zips in `out`.
In `CHANGELOG.md`, start each entry with `**New:**`, `**Changed:**` or `**Fixed:**`, in that order within a version. Something removed is a change.
Before a build, put the version and date in `app/VERSION.txt` and rename "Unreleased" in `CHANGELOG.md` to match, such as `## 1.2.3 - 2026-01-31`.
`build.py` stops if they differ. It needs Python 3 and nothing else.
The `python` folder is not in the repository. `build.py` downloads the official [Windows Python package](https://www.nuget.org/packages/python),
checks it against the version and SHA-256 in `tools/python-package.json`, and leaves out the parts the app doesn't use.

- `--python <nupkg>`: use a package you downloaded yourself, if the download is blocked.

To check screens, with Playwright installed in a virtual environment (`pip install playwright`):

```
python tools/browser_check.py --data <data folder> --tabs "Free IPs" --settings About --browser chrome
```

Without `--browser`, it needs Playwright's own browser (`playwright install chromium`). Start it with `--help` for the rest.

## Releasing

Once a build is tested and its commit is on `main`, in a clean copy of that commit:

```
python build.py out
python -I tools/check_release.py out/Network-Scanner-<version>-full.zip out/Network-Scanner-<version>-app-only.zip out/notes.md
git tag -a v<version> -m "Network Scanner <version>"
git push origin v<version>
gh release create v<version> --verify-tag --title "Network Scanner <version>" --notes-file out/notes.md <both zips>
```

A patch gets only the app-only zip, unless Python, the libraries or the build scripts changed. Then end the `check_release.py` command with the last version that has a full zip.

"Install update" in the app needs the app-only zip on every release, and a full zip on each release that changes Python, both with these names.
`check_release.py` stops if a zip holds anything but the app's files in Git and the Python package.

The repository is public, so before every push, and with the zips before a release:

```
python -I tools/check_private.py --data "<Network Scanner folder>/data" [--excel <your list>] [--allowed <file>] [out/<zips>]
```

It compares MAC and IP addresses, hostnames, device names, notes and serial numbers from your data with what would be published.
For a device with a common name, put that name in a text file outside the repository and give it with `--allowed`.

To try the zips on a copy of the data before the release, and to install them after it:

```
python tools/install.py start-check --zip out/Network-Scanner-<version>-full.zip --install "<Network Scanner folder>"
python tools/install.py install --zip out/Network-Scanner-<version>-full.zip --install "<Network Scanner folder>"
```

`install` stops if the app is open, backs up the data, compares every file and puts the old version back if anything fails.
Then delete the `next/<version>` branch, but only if everything in it is already in `main`.

Scans, profiles, backups and Excel files are private and ignored by Git. Keep them out of the repository.
