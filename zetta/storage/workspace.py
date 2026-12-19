"""Private state per account, chat and topic. No paths come from the model."""
import hashlib
import shutil
import time
import os
import re
import tempfile
from pathlib import Path
from zetta.providers.local import ZAMError


def write_private(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(text.encode("utf-8"))
    os.replace(stream.name, path)


class Workspace:
    def __init__(self, path):
        self.temp = tempfile.TemporaryDirectory() if str(path)==":memory:" else None
        self.root = Path(self.temp.name) if self.temp else Path(path).with_suffix(".files")
        self.root.mkdir(mode=0o700, exist_ok=True)
        if self.root.is_symlink():
            raise ZAMError("Проверь каталог данных ZAM.")

        self.scratch = self.root / "scratch"
        self.scratch.mkdir(mode=0o700,exist_ok=True)
        if self.scratch.is_symlink():
            raise ZAMError("Проверь временный каталог ZAM.")
        self.sweep()

    def sweep(self):
        # Only our own expired job directories. Roles and skills live outside scratch.
        for job in self.scratch.glob("job-*"):
            if not re.fullmatch(r"job-[a-z0-9_]{8}", job.name) or job.is_symlink():
                continue
            try:
                if job.is_dir() and time.time()-job.stat().st_mtime>86400:
                    shutil.rmtree(job)
            except OSError:
                continue

    def folder(self, scope, kind):
        base = self.root / hashlib.sha256(scope.encode()).hexdigest()
        for directory in (base, base / kind):
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink():
                raise ZAMError("Проверь каталог данных ZAM.")
        return base / kind

    def roles(self, scope, legacy):
        folder = self.folder(scope, "roles")
        for name, body in legacy.items():
            if re.fullmatch(r"[\w-]{1,32}", name) and not (folder / f"{name}.md").exists():
                write_private(folder / f"{name}.md", body)
        return {p.stem:p.read_text("utf-8") for p in folder.glob("*.md")
                if not p.is_symlink() and p.is_file() and p.stat().st_size<=32768
                and re.fullmatch(r"[\w-]{1,32}", p.stem)}
