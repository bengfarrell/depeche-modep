#!/usr/bin/env python3
"""Build an architecture-independent Debian package using only Python's stdlib."""

import argparse
import io
from pathlib import Path
import re
import shutil
import tarfile
import time


ROOT = Path(__file__).resolve().parent.parent


def tar_archive(files, timestamp):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        directories = set()
        for name, _, _ in files:
            for parent in Path(name).parents:
                if parent != Path("."):
                    directories.add(parent.as_posix())
        for name in sorted(directories):
            info = tarfile.TarInfo(f"./{name}/")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.mtime = timestamp
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            archive.addfile(info)
        for name, content, mode in files:
            info = tarfile.TarInfo(f"./{name}")
            info.size = len(content)
            info.mode = mode
            info.mtime = timestamp
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def write_deb(path, members, timestamp):
    with path.open("wb") as package:
        package.write(b"!<arch>\n")
        for name, content in members:
            header = (
                f"{name:<16}{timestamp:<12}{0:<6}{0:<6}"
                f"{'100644':<8}{len(content):<10}`\n"
            )
            package.write(header.encode("ascii"))
            package.write(content)
            if len(content) % 2:
                package.write(b"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="1", help="Debian revision; increment for updates")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+~]*", args.revision):
        parser.error("--revision must start with a digit and contain only letters, digits, . + ~")

    project = (ROOT / "pyproject.toml").read_text()
    version = re.search(r'^version = "([0-9]+\.[0-9]+\.[0-9]+)"$', project, re.MULTILINE)
    if version is None:
        parser.error("Expected a numeric major.minor.patch version in pyproject.toml")
    version = f"{version.group(1)}-{args.revision}"
    timestamp = int(time.time())
    files = [
        ("usr/lib/depeche-modep/src/pyproject.toml", project.encode(), 0o644),
    ]
    for source in sorted((ROOT / "depeche_modep").rglob("*")):
        if source.is_file() and "__pycache__" not in source.parts and source.suffix != ".pyc":
            files.append((
                f"usr/lib/depeche-modep/src/{source.relative_to(ROOT).as_posix()}",
                source.read_bytes(),
                0o644,
            ))
    for source, destination, mode in (
        ("depeche-modep", "usr/bin/depeche-modep", 0o755),
        ("depeche-modep-kiosk", "usr/bin/depeche-modep-kiosk", 0o755),
        ("kiosk-session", "usr/lib/depeche-modep/kiosk-session", 0o755),
        ("configure-startup.py", "usr/lib/depeche-modep/configure-startup.py", 0o644),
    ):
        files.append((destination, (ROOT / "packaging/debian" / source).read_bytes(), mode))
    installed_size = (sum(len(content) for _, content, _ in files) + 1023) // 1024
    control = (
        f"Package: depeche-modep\n"
        f"Version: {version}\n"
        f"Architecture: all\n"
        f"Maintainer: Depeche MODEP contributors <noreply@github.com>\n"
        f"Section: sound\n"
        f"Priority: optional\n"
        f"Installed-Size: {installed_size}\n"
        f"Depends: python3 (>= 3.9), python3-venv, python3-pip, libgl1, libgles2,\n"
        f" libsdl2-2.0-0, libsdl2-image-2.0-0, libsdl2-mixer-2.0-0,\n"
        f" libsdl2-ttf-2.0-0, libmtdev1\n"
        f"Description: Touchscreen controller for an existing MODEP installation\n"
        f" Use the companion install-on-pi.sh to prepare the isolated Python runtime.\n"
        f" Supports minimal X11 kiosk or desktop sessions; does not configure MODEP.\n"
    )
    control_files = [
        ("control", control.encode(), 0o644),
        ("postrm", (ROOT / "packaging/debian/postrm").read_bytes(), 0o755),
    ]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / f"depeche-modep_{version}_all.deb"
    write_deb(output, [
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", tar_archive(control_files, timestamp)),
        ("data.tar.gz", tar_archive(files, timestamp)),
    ], timestamp)
    installer = args.output_dir / "install-on-pi.sh"
    shutil.copyfile(ROOT / "scripts/install-on-pi.sh", installer)
    installer.chmod(0o755)
    print(f"Built {output}\nInstaller: {installer}")


if __name__ == "__main__":
    main()
