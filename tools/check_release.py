"""Check the two zips before they go on GitHub, and write the release notes.

    python -I tools/check_release.py <full zip> <app-only zip> <notes file to write> [<version with the full zip>]

Give the last version when only the app-only zip is published, as for most patches. The notes then say where the full zip is.

Every file in a zip must be one that Git tracks in this folder, with the same contents, or come from the official
Python package. So scans, profiles, device names, settings, backups and Excel files can't be in a release.
"""
import os, re, subprocess, sys, zipfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import build


def tracked():
    return set(subprocess.run(["git", "-C", HERE, "ls-files", "-z"], capture_output=True, check=True).stdout.decode().split("\0"))


def problems(path, top, allowed, python):
    """What is wrong with one zip. top is the folder everything is in, python the package's files."""
    found = []
    with zipfile.ZipFile(path) as archive:
        if archive.testzip():
            return ["it is damaged"]
        names = archive.namelist()
        if len(names) != len(set(names)):
            found.append("a file is in it twice")
        for name in names:
            inside = name[len(top):]
            if not name.startswith(top):
                found.append("not expected: " + name)
            elif top and inside == "data/":
                continue  # the empty folder in the full zip
            elif top and inside.startswith("python/"):
                if python.get(inside[7:]) != archive.read(name):
                    found.append("not from the Python package: " + name)
            elif inside not in allowed or not (inside.startswith("app/") or inside in build.TOP_FILES):
                found.append("not expected: " + name)
            elif archive.read(name) != build.read(os.path.join(HERE, inside)):
                found.append("different from the source: " + name)
    return found


def notes(version):
    """This version's part of the changelog, without its heading."""
    text = open(os.path.join(HERE, "CHANGELOG.md"), encoding="utf-8").read()
    return re.search(r"(?ms)^## %s - [^\n]*\n(.*?)(?=^## |\Z)" % re.escape(version), text).group(1).strip() + "\n"


def main(full, small, target, last_full=None):
    if subprocess.run(["git", "-C", HERE, "status", "--porcelain"], capture_output=True, check=True).stdout.strip():
        sys.exit("There are changes here that are not committed, so the zips can't be checked.")
    version = build.version_and_date()[0]
    allowed = tracked()
    with zipfile.ZipFile(build.python_package(None)) as package:
        python = dict(build.python_files(package))
    wrong = ["%s: %s" % (os.path.basename(path), text) for path, top in ((full, "Network Scanner/"), (small, ""))
             for text in problems(path, top, allowed, python)]
    if wrong:
        sys.exit("Don't release these zips.\n  " + "\n  ".join(wrong))
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(notes(version))
        if last_full:
            handle.write("\nTo set up another computer, get the full zip of version %s, then update it: "
                         "https://github.com/cdeboda/network-scanner/releases/tag/v%s\n" % (last_full, last_full))
    print("Both zips hold only the app, its documents and Python. Version %s, notes in %s" % (version, target))


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        sys.exit(__doc__)
    main(*sys.argv[1:])
