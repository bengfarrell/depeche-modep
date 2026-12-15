import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent


def read_deb(path):
    members = {}
    with path.open("rb") as package:
        if package.read(8) != b"!<arch>\n":
            raise AssertionError("Invalid ar magic")
        while header := package.read(60):
            if len(header) != 60 or header[58:] != b"`\n":
                raise AssertionError("Invalid ar header")
            name = header[:16].decode("ascii").strip()
            size = int(header[48:58])
            members[name] = package.read(size)
            if size % 2:
                if package.read(1) != b"\n":
                    raise AssertionError("Invalid ar padding")
    return members


class PackagingTests(unittest.TestCase):
    def installer_python(self):
        script = (ROOT / "scripts/install-on-pi.sh").read_text()
        return [part.split("\nPY\n", 1)[0] for part in script.split("<<'PY'\n")[1:]]

    def test_build_deb_payload_and_metadata(self):
        with tempfile.TemporaryDirectory() as output:
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/build-deb.py"),
                 "--revision", "42", "--output-dir", output],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            packages = list(Path(output).glob("*.deb"))
            self.assertEqual(len(packages), 1)
            members = read_deb(packages[0])
            self.assertEqual(
                list(members), ["debian-binary", "control.tar.gz", "data.tar.gz"],
            )
            self.assertEqual(members["debian-binary"], b"2.0\n")
            if shutil.which("ar"):
                result = subprocess.run(
                    ["ar", "-p", str(packages[0]), "debian-binary"],
                    capture_output=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b"2.0\n")
            with tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"])) as archive:
                control = archive.extractfile("./control").read().decode()
                self.assertIn("Package: depeche-modep\n", control)
                self.assertIn("-42\n", control)
                self.assertIn("Architecture: all\n", control)
                self.assertIn("python3 (>= 3.9)", control)
                self.assertEqual(archive.getmember("./postrm").mode, 0o755)
            with tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"])) as archive:
                self.assertEqual(archive.getmember("./usr/bin/depeche-modep").mode, 0o755)
                for source, destination, mode in (
                    ("depeche-modep-kiosk", "usr/bin/depeche-modep-kiosk", 0o755),
                    ("kiosk-session", "usr/lib/depeche-modep/kiosk-session", 0o755),
                    ("configure-startup.py", "usr/lib/depeche-modep/configure-startup.py", 0o644),
                ):
                    member = archive.getmember("./" + destination)
                    self.assertEqual(member.mode, mode)
                    self.assertEqual(
                        archive.extractfile(member).read(),
                        (ROOT / "packaging/debian" / source).read_bytes(),
                    )
                source_prefix = "./usr/lib/depeche-modep/src/"
                self.assertEqual(
                    archive.extractfile(source_prefix + "pyproject.toml").read(),
                    (ROOT / "pyproject.toml").read_bytes(),
                )
                for source in (ROOT / "depeche_modep").rglob("*.py"):
                    name = source_prefix + source.relative_to(ROOT).as_posix()
                    self.assertEqual(archive.extractfile(name).read(), source.read_bytes())
                names = archive.getnames()
                self.assertFalse(any("__pycache__" in name for name in names))
                self.assertFalse(any(".egg-info" in name for name in names))
                self.assertFalse(any(name.startswith("./tests") for name in names))
            installer = Path(output) / "install-on-pi.sh"
            self.assertEqual(installer.read_bytes(), (ROOT / "scripts/install-on-pi.sh").read_bytes())
            self.assertEqual(installer.stat().st_mode & 0o777, 0o755)

    def test_invalid_revision_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/build-deb.py"),
                 "--revision", "../bad", "--output-dir", str(output)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--revision must", result.stderr)
            self.assertFalse(output.exists())

    def test_installer_validates_server_before_installing(self):
        validation, = self.installer_python()
        for server, valid in (
            ("http://127.0.0.1", True),
            ("http://localhost:8080/mod/", True),
            ("https://[::1]:8080", True),
            ("ftp://localhost", False),
            ("http://", False),
            ("http://localhost:bad", False),
            ("http://user:password@localhost", False),
            ("http://localhost?query=yes", False),
            ("http://localhost#fragment", False),
            ("http://localhost/\nnext", False),
        ):
            with self.subTest(server=server):
                result = subprocess.run(
                    [sys.executable, "-", server], input=validation,
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode == 0, valid, result.stderr)

    def test_autostart_location_and_desktop_argument_escaping(self):
        for server, expected in (
            ("http://localhost:8080", "http://localhost:8080"),
            ("http://localhost/a%20b", "http://localhost/a%%20b"),
            ('http://localhost/$`"\\', 'http://localhost/\\\\$\\\\`\\\\"\\\\\\\\'),
        ):
            with self.subTest(server=server), tempfile.TemporaryDirectory() as temporary:
                config = Path(temporary) / "custom-config"
                result = subprocess.run(
                    [sys.executable, str(ROOT / "packaging/debian/configure-startup.py"),
                     "desktop", server],
                    env={**os.environ, "XDG_CONFIG_HOME": str(config)},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                desktop = config / "autostart/depeche-modep.desktop"
                self.assertEqual(desktop.read_text(), (
                    "[Desktop Entry]\nType=Application\nName=Depeche MODEP\n"
                    'Exec=/usr/bin/depeche-modep --backend modep --server "'
                    + expected + '" --fullscreen\nTerminal=false\n'
                ))
                result = subprocess.run(
                    [sys.executable, str(ROOT / "packaging/debian/configure-startup.py"),
                     "desktop", server],
                    env={**os.environ, "XDG_CONFIG_HOME": str(config)},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(list(desktop.parent.iterdir())), 1)

    @unittest.skipUnless(shutil.which("bash"), "bash is required")
    def test_shell_syntax(self):
        for script in (
            "scripts/install-on-pi.sh",
            "packaging/debian/depeche-modep",
            "packaging/debian/depeche-modep-kiosk",
            "packaging/debian/kiosk-session",
            "packaging/debian/postrm",
        ):
            with self.subTest(script=script):
                result = subprocess.run(
                    ["bash", "-n", str(ROOT / script)], capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("bash"), "bash is required")
    def test_installer_help_and_argument_errors(self):
        script = str(ROOT / "scripts/install-on-pi.sh")
        for args, expected_status, message in (
            (["--help"], 0, "Usage:"),
            ([], 1, "Usage:"),
            (["--invalid"], 1, "Unknown option"),
            (["--server"], 1, "--server needs a URL"),
            (["one.deb", "two.deb"], 1, "exactly one"),
            (["one.deb", "--server", "http://localhost"], 1, "--server requires --kiosk or --autostart"),
            (["one.deb", "--kiosk", "--autostart"], 1, "mutually exclusive"),
        ):
            with self.subTest(args=args):
                result = subprocess.run(
                    ["bash", script, *args], capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, expected_status)
                self.assertIn(message, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
