#!/usr/bin/env python3
"""Configure per-user desktop or tty1 kiosk startup."""

import argparse
import os
from pathlib import Path
import pwd
import shutil


START = "# BEGIN depeche-modep kiosk"
END = "# END depeche-modep kiosk"
HOOK = '''# BEGIN depeche-modep kiosk
if [ -z "${SSH_CONNECTION:-}${SSH_TTY:-}${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] &&
   [ "$(tty)" = /dev/tty1 ] &&
   [ -r "${XDG_CONFIG_HOME:-$HOME/.config}/depeche-modep/kiosk-server" ] &&
   [ -x /usr/bin/depeche-modep-kiosk ]; then
    if ! /usr/bin/depeche-modep-kiosk; then
        printf '%s\\n' 'Depeche MODEP kiosk failed; see ~/.local/state/depeche-modep/kiosk.log (or $XDG_STATE_HOME).' >&2
    fi
fi
# END depeche-modep kiosk
'''


def configure(mode, server):
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    if not config.is_absolute():
        raise ValueError("XDG_CONFIG_HOME must be absolute.")
    desktop = config / "autostart/depeche-modep.desktop"
    server_file = config / "depeche-modep/kiosk-server"
    if mode == "kiosk":
        shell = Path(pwd.getpwuid(os.getuid()).pw_shell).name
        if shell == "bash":
            profile = next(
                (home / name for name in (".bash_profile", ".bash_login", ".profile")
                 if (home / name).exists()), home / ".profile",
            )
        elif shell in ("sh", "dash"):
            profile = home / ".profile"
        else:
            raise ValueError(f"Kiosk login hook supports bash/sh/dash, not {shell}.")
        original = profile.read_text() if profile.exists() else ""
        if original.count(START) != original.count(END) or original.count(START) > 1:
            raise ValueError(f"Malformed kiosk hook in {profile}; repair it before retrying.")
        if START in original:
            start = original.index(START)
            end = original.index(END)
            if end < start:
                raise ValueError(f"Malformed kiosk hook in {profile}; repair it before retrying.")
            content = original[:start] + original[end + len(END):].lstrip("\n")
        else:
            content = original
        backup = profile.with_name(profile.name + ".depeche-modep.bak")
        if profile.exists() and not backup.exists():
            shutil.copy2(profile, backup)
        profile.write_text(content.rstrip("\n") + "\n\n" + HOOK)
        server_file.parent.mkdir(parents=True, exist_ok=True)
        server_file.write_text(server + "\n")
        desktop.unlink(missing_ok=True)
        print(f"Kiosk enabled in {profile}. Desktop autostart disabled.")
        print("Keep Console Autologin enabled for this user on tty1; then reboot.")
    else:
        # Exec quoting has both desktop-string and command-argument escaping layers.
        server = server.replace("%", "%%")
        for char in ("\\", '"', "`", "$"):
            server = server.replace(char, "\\" + char)
        server = server.replace("\\", "\\\\")
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Depeche MODEP\n"
            'Exec=/usr/bin/depeche-modep --backend modep --server "' + server + '" --fullscreen\n'
            "Terminal=false\n",
            encoding="utf-8",
        )
        server_file.unlink(missing_ok=True)
        print(f"Desktop autostart enabled: {desktop}. Kiosk startup disabled.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("kiosk", "desktop"))
    parser.add_argument("server")
    args = parser.parse_args()
    try:
        configure(args.mode, args.server)
    except ValueError as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
