import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging/debian"
spec = importlib.util.spec_from_file_location("configure_startup", PACKAGING / "configure-startup.py")
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)


class StartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.config = self.home / "config"
        self.server_file = self.config / "depeche-modep/kiosk-server"
        self.desktop = self.config / "autostart/depeche-modep.desktop"
        for patch in (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config)}),
            mock.patch.object(startup.pwd, "getpwuid", return_value=SimpleNamespace(pw_shell="/bin/bash")),
            mock.patch("sys.stdout", new=io.StringIO()),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_kiosk_preserves_login_profile_and_updates_idempotently(self):
        profile = self.home / ".profile"
        original = 'export EXISTING_SETTING="unchanged"\n'
        profile.write_text(original)
        self.desktop.parent.mkdir(parents=True)
        self.desktop.write_text("old desktop autostart")
        startup.configure("kiosk", "http://localhost:8080")
        startup.configure("kiosk", "http://localhost:8081")
        self.assertTrue(profile.read_text().startswith(original))
        self.assertEqual(profile.read_text().count(startup.START), 1)
        self.assertEqual(profile.read_text().count(startup.END), 1)
        self.assertEqual((self.home / ".profile.depeche-modep.bak").read_text(), original)
        self.assertEqual(self.server_file.read_text(), "http://localhost:8081\n")
        self.assertFalse(self.desktop.exists())

    def test_bash_profile_precedence(self):
        for filename in (".bash_profile", ".bash_login", ".profile"):
            (self.home / filename).write_text(":\n")
        startup.configure("kiosk", "http://localhost")
        self.assertIn(startup.START, (self.home / ".bash_profile").read_text())
        self.assertEqual((self.home / ".bash_login").read_text(), ":\n")
        self.assertEqual((self.home / ".profile").read_text(), ":\n")

    def test_new_profile_and_switch_back_to_desktop(self):
        startup.configure("kiosk", "http://localhost")
        self.assertIn(startup.START, (self.home / ".profile").read_text())
        startup.configure("desktop", "http://localhost:8080")
        self.assertFalse(self.server_file.exists())
        self.assertIn('http://localhost:8080', self.desktop.read_text())

    def test_invalid_profiles_and_shells_do_not_enable_kiosk(self):
        profile = self.home / ".profile"
        for content in (
            startup.START + "\n",
            startup.END + "\n" + startup.START,
            startup.HOOK + startup.HOOK,
        ):
            with self.subTest(content=content):
                profile.write_text(content)
                with self.assertRaisesRegex(ValueError, "Malformed kiosk hook"):
                    startup.configure("kiosk", "http://localhost")
                self.assertEqual(profile.read_text(), content)
                self.assertFalse(self.server_file.exists())
        with mock.patch.object(startup.pwd, "getpwuid", return_value=SimpleNamespace(pw_shell="/bin/fish")):
            with self.assertRaisesRegex(ValueError, "supports bash/sh/dash"):
                startup.configure("kiosk", "http://localhost")
        self.assertFalse(self.server_file.exists())

    def test_sh_uses_profile_even_when_bash_profile_exists(self):
        bash_profile = self.home / ".bash_profile"
        bash_profile.write_text(":\n")
        with mock.patch.object(startup.pwd, "getpwuid", return_value=SimpleNamespace(pw_shell="/bin/dash")):
            startup.configure("kiosk", "http://localhost")
        self.assertEqual(bash_profile.read_text(), ":\n")
        self.assertIn(startup.START, (self.home / ".profile").read_text())


@unittest.skipUnless(shutil.which("sh"), "POSIX shell is required")
class KioskShellTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.config = self.home / "config"
        self.server_file = self.config / "depeche-modep/kiosk-server"
        self.server_file.parent.mkdir(parents=True)
        self.server = 'http://localhost:8080/path%20with$literal'
        self.server_file.write_text(self.server + "\n")
        self.trace = self.home / "trace"
        self.env = {
            **os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config),
            "XDG_STATE_HOME": str(self.home / "state"), "PATH": f"{self.bin}:/usr/bin:/bin",
            "DISPLAY": "", "WAYLAND_DISPLAY": "", "SSH_CONNECTION": "", "SSH_TTY": "",
            "TEST_TRACE": str(self.trace), "TEST_SERVER": str(self.home / "server"),
            "TEST_UID": "1000", "TEST_TTY": "/dev/tty1", "TEST_STATUS": "0",
        }
        self.stub("id", 'printf "%s\\n" "$TEST_UID"\n')
        self.stub("tty", 'printf "%s\\n" "$TEST_TTY"\n')
        self.stub("startx", '''
printf '%s\\n' "$@" > "$TEST_TRACE"
printf '%s' "$DEPECHE_MODEP_SERVER" > "$TEST_SERVER"
echo "X11 and app output"
exit "$TEST_STATUS"
''')

    def stub(self, name, content):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + content)
        path.chmod(0o755)
        return path

    def launch(self, *args, **env):
        return subprocess.run(
            ["sh", str(PACKAGING / "depeche-modep-kiosk"), *args],
            env={**self.env, **env}, capture_output=True, text=True,
        )

    def test_minimal_x11_arguments_and_log_rotation(self):
        for _ in range(2):
            result = self.launch()
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.trace.read_text().splitlines(), [
            "/usr/lib/depeche-modep/kiosk-session", "--", "/usr/bin/Xorg",
            ":0", "vt1", "-keeptty", "-nolisten", "tcp", "-nocursor",
        ])
        self.assertEqual((self.home / "server").read_text(), self.server)
        for name in ("kiosk.log", "kiosk.log.previous"):
            self.assertIn("X11 and app output", (self.home / "state/depeche-modep" / name).read_text())

    def test_rejects_root_ssh_desktop_and_other_consoles(self):
        for env in (
            {"TEST_UID": "0"}, {"SSH_CONNECTION": "remote"},
            {"SSH_TTY": "/dev/pts/1"}, {"DISPLAY": ":1"},
            {"WAYLAND_DISPLAY": "wayland-0"}, {"TEST_TTY": "/dev/tty2"},
        ):
            with self.subTest(env=env):
                result = self.launch(**env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("local tty1", result.stderr)
                self.assertFalse(self.trace.exists())

    def test_failure_is_visible_and_disable_does_not_start_x(self):
        result = self.launch(TEST_STATUS="7")
        self.assertEqual(result.returncode, 7)
        self.assertIn("Kiosk failed (exit 7)", result.stderr)
        self.trace.unlink()
        result = self.launch("--disable", SSH_CONNECTION="remote")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.server_file.exists())
        self.assertFalse(self.trace.exists())
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not configured", result.stderr)

    def test_invalid_server_file_is_reported(self):
        for content in ("", "http://localhost"):
            self.server_file.write_text(content)
            result = self.launch()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("server URL is invalid", result.stderr)
            self.assertFalse(self.trace.exists())

    def test_login_hook_only_launches_local_tty1_and_keeps_shell_on_failure(self):
        launcher = self.stub(
            "kiosk", 'echo launched >> "$TEST_TRACE"\nexit "$TEST_STATUS"\n',
        )
        hook = startup.HOOK.replace("/usr/bin/depeche-modep-kiosk", str(launcher))
        for env, launches in (
            ({}, True), ({"SSH_CONNECTION": "remote"}, False),
            ({"SSH_TTY": "/dev/pts/1"}, False), ({"DISPLAY": ":0"}, False),
            ({"WAYLAND_DISPLAY": "wayland-0"}, False), ({"TEST_TTY": "/dev/tty2"}, False),
            ({"TEST_STATUS": "1"}, True),
        ):
            with self.subTest(env=env):
                self.trace.unlink(missing_ok=True)
                result = subprocess.run(
                    ["sh", "-c", hook + "\necho shell-still-running"],
                    env={**self.env, **env}, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("shell-still-running", result.stdout)
                self.assertEqual(self.trace.exists(), launches)
                if env.get("TEST_STATUS") == "1":
                    self.assertIn("kiosk failed", result.stderr)
        self.trace.unlink(missing_ok=True)
        self.server_file.unlink()
        subprocess.run(["sh", "-c", hook], env=self.env, check=True)
        self.assertFalse(self.trace.exists())

    def test_session_runs_only_app_with_sdl2_and_reports_xset_warnings(self):
        self.stub("xset", 'exit 1\n')
        self.stub("depeche-modep", '''
printf '%s\\n' "$@" > "$TEST_TRACE"
printf '%s\\n' "$SDL_VIDEODRIVER" "$KIVY_WINDOW"
exit "$TEST_STATUS"
''')
        result = subprocess.run(
            ["sh", str(PACKAGING / "kiosk-session")],
            env={**self.env, "DEPECHE_MODEP_SERVER": self.server, "TEST_STATUS": "3"},
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("Warning:", result.stderr)
        self.assertEqual(result.stdout, "x11\nsdl2\n")
        self.assertEqual(self.trace.read_text().splitlines(), [
            "--backend", "modep", "--server", self.server, "--fullscreen", "--input-mode", "x11",
        ])


if __name__ == "__main__":
    unittest.main()
