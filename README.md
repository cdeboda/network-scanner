# Network Scanner

Finds the devices on a network and shows what each one is: address, manufacturer, model, hostname and type.
It is a portable folder for Windows with its own Python, and it opens in the browser. Nothing is installed.

- **Get the app:** download the full zip from Releases, extract it and open `Network Scanner.bat`.
- **Update it:** quit the app, then extract the app-only zip over the folder. The `data` and `backups` folders are kept.
- **How to use it:** [README.txt](app/docs/README.txt)
- **What changed:** [CHANGELOG.txt](app/docs/CHANGELOG.txt)

## Working on it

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

`build.py` puts the full and app-only zips in `out`. It needs Python 3 and nothing else.
The `python` folder is not in the repository. `build.py` downloads the official [Windows Python package](https://www.nuget.org/packages/python),
checks it against the version and SHA-256 written at the top of the script, and leaves out the parts the app doesn't use.

- `--last <full zip>`: the last release's full zip, so the app-only zip gets the readme and changelog only if they changed.
- `--python <nupkg>`: use a package you downloaded yourself, if the download is blocked.

Scans, profiles, backups and Excel files are private and ignored by Git. Keep them out of the repository.
