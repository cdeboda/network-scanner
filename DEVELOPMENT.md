# Working on Network Scanner

For what the app does and how to use it, see [README.md](README.md). For what changed, see [CHANGELOG.md](CHANGELOG.md).

| Path | What it is |
| --- | --- |
| `app/pingsweep` | The scanner and its local web server, in standard Python |
| `app/web` | The page, in plain JavaScript |
| `app/defaults` | Default settings, built-in device rules and the manufacturer list |
| `app/lib` | openpyxl, the only bundled library |
| `tests` | Unit tests, and a pretend network for Linux |
| `build.py` | Makes the two release zips |

```
python3 -I tests/test_app.py
python3 build.py
```

`build.py` puts the full and app-only zips in `out`.
Before a build, put the version and date in `app/VERSION.txt` and rename "Unreleased" in `CHANGELOG.md` to match, such as `## 1.2.3 - 2026-01-31`.
`build.py` stops if they differ. It needs Python 3 and nothing else.
The `python` folder is not in the repository. `build.py` downloads the official [Windows Python package](https://www.nuget.org/packages/python),
checks it against the version and SHA-256 written at the top of the script, and leaves out the parts the app doesn't use.

- `--last <full zip>`: the last release's full zip, so the app-only zip gets the readme and launcher only if they changed.
- `--python <nupkg>`: use a package you downloaded yourself, if the download is blocked.

Scans, profiles, backups and Excel files are private and ignored by Git. Keep them out of the repository.
