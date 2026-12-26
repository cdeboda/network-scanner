# Working on Network Scanner

For what the app does and how to use it, see [README.md](README.md). For what changed, see [CHANGELOG.md](CHANGELOG.md).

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
| `tools/check_release.py` | Checks the zips before a release and writes its notes |

```
python3 -I tests/test_app.py
python3 build.py
```

`build.py` puts the full and app-only zips in `out`.
In `CHANGELOG.md`, start each entry for a new feature with `**New:**` and put it before the others. Leave fixes and changes unlabeled.
Before a build, put the version and date in `app/VERSION.txt` and rename "Unreleased" in `CHANGELOG.md` to match, such as `## 1.2.3 - 2026-01-31`.
`build.py` stops if they differ. It needs Python 3 and nothing else.
The `python` folder is not in the repository. `build.py` downloads the official [Windows Python package](https://www.nuget.org/packages/python),
checks it against the version and SHA-256 in `tools/python-package.json`, and leaves out the parts the app doesn't use.

- `--last <full zip>`: the last release's full zip, so the app-only zip gets the readme and launcher only if they changed.
- `--python <nupkg>`: use a package you downloaded yourself, if the download is blocked.

## Releasing

Once a build is tested and its commit is on `main`, in a clean copy of that commit:

```
python build.py out --last <last full zip>
python -I tools/check_release.py out/Network-Scanner-<version>-full.zip out/Network-Scanner-<version>-app-only.zip out/notes.md
git tag -a v<version> -m "Network Scanner <version>"
git push origin v<version>
gh release create v<version> --verify-tag --title "Network Scanner <version>" --notes-file out/notes.md <both zips>
```

`check_release.py` stops if a zip holds anything but the app's files in Git and the Python package.
Then delete the `next/<version>` branch, but only if everything in it is already in `main`.

Scans, profiles, backups and Excel files are private and ignored by Git. Keep them out of the repository.
