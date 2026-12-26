"""Checks the release zip, and that the version is the same everywhere."""
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build
import meross_rgb_cycle as mrc


def main():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == mrc.VERSION, "pyproject.toml and meross_rgb_cycle.py disagree"
    assert project["name"] == mrc.NAME.lower().replace(" ", "-")

    package = build.build()
    with zipfile.ZipFile(package) as archive, tempfile.TemporaryDirectory() as folder:
        entries = {Path(i.filename).name: i for i in archive.infolist()}
        assert {"start.bat", "start.command", "meross_rgb_cycle.py", "meross_remote.py", "meross_tray.py",
                "requirements.txt", "README.md", "LICENSE"} <= entries.keys()
        assert not {"HANDOVER.md", "AGENTS.md", "build.py", "test_cycle.py"} & entries.keys()
        for name, entry in entries.items():
            assert entry.filename.startswith(project["name"] + "/")
            content = archive.read(entry)
            if name.endswith(".command"):
                assert entry.external_attr >> 16 & 0o111 and b"\r" not in content, name
            if name.endswith(".bat"):
                assert content.count(b"\n") == content.count(b"\r\n") > 0, name
        archive.extractall(folder)
        shown = subprocess.run([sys.executable, str(Path(folder) / project["name"] / "meross_rgb_cycle.py"),
                                "--version"], capture_output=True, text=True, check=True).stdout
        assert shown.strip() == f"{mrc.NAME} {mrc.VERSION}"
    print(f"OK package ({package.name}, {package.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
