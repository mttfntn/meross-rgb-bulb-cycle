"""
Build the release zip.

    python build.py            -> dist/meross-rgb-bulb-cycle-<version>.zip

Everything is inside one folder, so unzipping doesn't scatter files. The tests and the
documents for maintainers are left out.
"""
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ["*.bat", "meross_*.py", "requirements.txt", "README.md", "LICENSE"]


def build():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    out = ROOT / "dist" / f"{project['name']}-{project['version']}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(f for pattern in FILES for f in ROOT.glob(pattern)):
            content = file.read_bytes().replace(b"\r\n", b"\n")
            if file.suffix == ".bat":               # Windows needs its own line endings here
                content = content.replace(b"\n", b"\r\n")
            entry = zipfile.ZipInfo(f"{project['name']}/{file.name}", (2026, 1, 1, 0, 0, 0))
            entry.compress_type, entry.create_system = zipfile.ZIP_DEFLATED, 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content)
    return out


if __name__ == "__main__":
    print("Wrote", build())
