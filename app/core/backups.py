"""Backups of the data folder: saved as zip files in the backups folder, listed, checked and restored."""
import io
import json
import os
import re
import shutil
import time
import zipfile
from datetime import datetime

from .store import StoreError

NAME = "Network_Scanner_backup_%Y-%m-%d_%H-%M-%S"
BEFORE = "_before_restore"
KINDS = {"settings.json": dict, "vendor_corrections.json": list, "global_rules.json": list}
MAX_FILES, MAX_BYTES = 200_000, 2_000_000_000
# Names that mean something else to Windows, or lead out of the folder.
UNSAFE = re.compile(r'^$|[\\:*?"<>|\x00-\x1f]|[. ]$|^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)', re.I)
NOT_BACKUP = "This is not a Network Scanner backup. Nothing was changed."


def _move(source, target):
    """Rename, waiting a moment for a virus scanner or sync program that has the file open."""
    for wait in (0.1, 0.3, 0.6, 1, 0):
        try:
            return os.rename(source, target)
        except PermissionError:
            if not wait:
                raise
            time.sleep(wait)


def _move_all(source, target, spare):
    """Move everything in source to target. Something already there goes to the spare folder."""
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(source):
        if os.path.lexists(os.path.join(target, name)):
            os.makedirs(spare, exist_ok=True)
            _move(os.path.join(target, name), os.path.join(spare, name))
        _move(os.path.join(source, name), os.path.join(target, name))


def _files(archive):
    """{path inside data: zip entry} for the files that belong in a data folder. Refuses unsafe names."""
    found, seen = {}, set()
    entries = [e for e in archive.infolist() if not e.is_dir()]
    if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_BYTES:
        raise StoreError("This backup is too large to restore. Nothing was changed.")
    for entry in entries:
        parts = entry.filename.split("/")
        if any(UNSAFE.search(p) for p in parts):
            raise StoreError(NOT_BACKUP)
        if parts[0] != "data" or not 2 <= len(parts) <= 4:
            continue
        if not parts[-1].endswith((".json", ".tsv")):
            continue
        path = "/".join(parts[1:])
        if path.lower() in seen:
            raise StoreError(NOT_BACKUP)
        seen.add(path.lower())
        found[path] = entry
    if "settings.json" not in found or not any(re.fullmatch(r"profiles/[^/]+", p) for p in found):
        raise StoreError(NOT_BACKUP)
    return found


class Backups:
    def __init__(self, folder, data):
        self.folder, self.data = folder, data
        # A restore moves folders around in here:
        #   new    the backup's files, being checked
        #   part   today's data, being moved out. What is left in the data folder is also today's.
        #   old    today's data, all moved out. What is in the data folder is from the backup.
        #   trash  whatever is no longer needed, in one folder or more
        self.work = os.path.join(folder, ".work")
        self.new, self.part, self.old = (os.path.join(self.work, n) for n in ("new", "part", "old"))
        self.undo()  # the app was stopped in the middle of a restore

    # --- the list ------------------------------------------------------------
    def _path(self, name):
        if name not in self._names():
            raise StoreError("That backup is no longer in the backups folder.")
        return os.path.join(self.folder, name)

    def _names(self):
        try:
            return [e.name for e in os.scandir(self.folder) if e.is_file() and e.name.lower().endswith(".zip")]
        except FileNotFoundError:
            return []

    def _describe(self, name):
        path = os.path.join(self.folder, name)
        try:
            made = datetime.strptime(re.sub(r".*(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d).*", r"\1", name), "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            made = datetime.fromtimestamp(int(os.path.getmtime(path)))
        info = {"name": name, "size": os.path.getsize(path), "before": "a restore" if BEFORE in name else "an update" if "_before_update" in name else "", "scans": 0, "problem": "", "when": made.isoformat()}
        try:
            with zipfile.ZipFile(path) as archive:
                info["scans"] = sum(p.startswith("scans/") for p in _files(archive))
        except (OSError, zipfile.BadZipFile, StoreError):
            info["problem"] = "Damaged, or not a Network Scanner backup"
        return info

    def list(self):
        found = []
        for name in self._names():
            try:
                found.append(self._describe(name))
            except FileNotFoundError:
                pass
        return sorted(found, key=lambda b: (b["when"], b["name"]), reverse=True)

    def read(self, name):
        with open(self._path(name), "rb") as handle:
            return handle.read()

    def delete(self, name):
        os.remove(self._path(name))

    def _save(self, stem, body):
        os.makedirs(self.folder, exist_ok=True)
        taken, name, number = {n.lower() for n in self._names()}, stem + ".zip", 2
        while name.lower() in taken:
            name, number = "%s_%d.zip" % (stem, number), number + 1
        path = os.path.join(self.folder, name)
        with open(path + ".tmp", "wb") as handle:
            handle.write(body)
        os.replace(path + ".tmp", path)
        return name

    def make(self, store, ending=""):
        try:
            return self._save(datetime.now().strftime(NAME) + ending, store.backup())
        except OSError as error:
            raise StoreError("The backup could not be saved: %s" % (error.strerror or error))

    def add(self, body, name):
        """Keep a backup file the user picked. Returns its name in the list."""
        try:
            self._check(io.BytesIO(body))
        finally:
            shutil.rmtree(self.work, ignore_errors=True)
        for known in self._names():
            if os.path.getsize(os.path.join(self.folder, known)) == len(body) and self.read(known) == body:
                return known
        stem = re.sub(r"[^\w\- ()]+", "_", re.sub(r"(?i)\.zip$", "", name)).strip(" _")[:100]
        return self._save(stem or "Backup", body)

    # --- restoring -------------------------------------------------------------
    def _check(self, source):
        """Unpack a backup into the work folder. Reading an entry fails when its contents are damaged."""
        shutil.rmtree(self.new, ignore_errors=True)
        try:
            with zipfile.ZipFile(source) as archive:
                files = _files(archive)
                if archive.testzip():  # also those skipped above, as damage can change a name
                    raise ValueError(source)
                for path, entry in files.items():
                    target = os.path.join(self.new, *path.split("/"))
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    body = archive.read(entry)
                    if path in KINDS and not isinstance(json.loads(body.decode("utf-8-sig")), KINDS[path]):
                        raise ValueError(path)
                    with open(target, "wb") as handle:
                        handle.write(body)
        except StoreError:
            raise
        except OSError as error:
            raise StoreError("The backup could not be opened: %s. Nothing was changed." % (error.strerror or error))
        except Exception:  # damaged in any of many ways, or protected by a password
            raise StoreError("This backup is damaged or incomplete. Nothing was changed.")

    def restore(self, name, store, reopen):
        """Replace the data folder's contents. reopen() makes the app read them again, and fails if it can't."""
        self._check(self._path(name))
        saved = self.make(store, BEFORE)
        try:
            _move_all(self.data, self.part, self._trash())
            _move(self.part, self.old)
            _move_all(self.new, self.data, self._trash())
            reopen()
            _move(self.old, self._trash())  # from here on, the restored data counts
        except Exception as error:
            self.undo()
            reopen()
            raise StoreError("The backup could not be restored, so your data was left as it was: %s"
                             % (getattr(error, "strerror", None) or error))
        shutil.rmtree(self.work, ignore_errors=True)
        return saved

    def _trash(self):
        """A new place for what is no longer needed. The work folder is deleted at the end."""
        return os.path.join(self.work, "trash-%d" % time.time_ns())

    def undo(self):
        """Put today's data back after a restore that did not finish. Can itself be stopped and started again."""
        if os.path.isdir(self.old):
            trash = self._trash()
            _move_all(self.data, trash, trash)
            _move(self.old, self.part)
        if os.path.isdir(self.part):
            _move_all(self.part, self.data, self._trash())
        shutil.rmtree(self.work, ignore_errors=True)
