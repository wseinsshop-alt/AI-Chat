"""Reproducible, flat Pterodactyl distribution. Never package local credentials."""
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
FILES = ("main.py", "requirements.txt", "README.md", "CONTRIBUTORS.md", "LICENSE",
         "test_main.py", "test_interface.py", "docs/guide.md")
EXAMPLE = '''{
  "telegram_token": "",
  "admin_ids": [],
  "data_dir": "./data"
}
'''


def build():
    target = ROOT / "dist" / "AI-Chat-Pterodactyl.zip"
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        package = Path(tmp) / target.name
        with ZipFile(package, "w") as archive:
            archive.writestr(ZipInfo("config.example.json"), EXAMPLE, ZIP_DEFLATED)
            for name in FILES:
                archive.writestr(ZipInfo(name), (ROOT / name).read_bytes(), ZIP_DEFLATED)
        with ZipFile(package) as archive:
            archive.extractall(tmp)
        subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", "test_main", "test_interface"],
                       cwd=tmp, check=True)
        package.replace(target)


if __name__ == "__main__":
    build()
