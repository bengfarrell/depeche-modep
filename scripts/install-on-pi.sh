#!/bin/bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: bash install-on-pi.sh PACKAGE.deb [--kiosk | --autostart] [--server URL]

Run as your login user, not root. Requires Debian/Patchbox OS, Python >= 3.9,
sudo access, and internet access. Installs or updates the app and its private
Python environment. --kiosk installs minimal X11 and launches at tty1 console
login without a desktop. --autostart launches inside an existing desktop.
--server defaults to http://127.0.0.1 and requires --kiosk or --autostart.
Does not enable autologin, change audio services, or launch the GUI.
EOF
}

die() {
    echo "Error: $*" >&2
    exit 1
}

package=
autostart=false
kiosk=false
server=http://127.0.0.1
server_set=false
while [ "$#" -gt 0 ]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --autostart) autostart=true; shift ;;
        --kiosk) kiosk=true; shift ;;
        --server)
            [ "$#" -ge 2 ] || die "--server needs a URL."
            server=$2
            server_set=true
            shift 2
            ;;
        -*) die "Unknown option: $1" ;;
        *)
            [ -z "$package" ] || die "Specify exactly one .deb package."
            package=$1
            shift
            ;;
    esac
done

[ -n "$package" ] || { usage >&2; exit 1; }
[ "$kiosk" = false ] || [ "$autostart" = false ] || die "--kiosk and --autostart are mutually exclusive."
[ "$server_set" = false ] || [ "$autostart" = true ] || [ "$kiosk" = true ] ||
    die "--server requires --kiosk or --autostart."
[ "$(uname -s)" = Linux ] || die "Run this installer on the Pi, not on the build machine."
[ "$EUID" -ne 0 ] || die "Run as your login user without sudo; the script requests sudo when needed."
command -v apt-get >/dev/null || die "This installer requires a Debian-based OS."
command -v python3 >/dev/null || die "Python 3.9 or newer is required."
command -v sudo >/dev/null || die "sudo is required."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' ||
    die "Python 3.9 or newer is required. Do not replace Patchbox's system Python."
[ -f "$package" ] || die "Package not found: $package"
package=$(realpath -- "$package")
[ "$(dpkg-deb --field "$package" Package)" = depeche-modep ] ||
    die "Not a depeche-modep package."

# Validate before making system changes; desktop Exec fields are escaped below.
python3 - "$server" <<'PY'
import sys
from urllib.parse import urlsplit

try:
    url = urlsplit(sys.argv[1])
    valid = (
        url.scheme in ("http", "https") and url.hostname and not url.username
        and not url.password and not url.query and not url.fragment
        and not any(ord(char) < 33 or ord(char) == 127 for char in sys.argv[1])
    )
    url.port
except ValueError:
    valid = False
if not valid:
    sys.exit("Error: --server must be an HTTP(S) MOD-UI base URL without credentials, query, or fragment.")
PY

echo "Installing package and OS dependencies..."
sudo apt-get update
sudo apt-get install -y --reinstall "$package"
if [ "$kiosk" = true ]; then
    sudo apt-get install -y --no-install-recommends \
        xserver-xorg-core xserver-xorg-input-libinput xinit xauth x11-xserver-utils \
        libgl1-mesa-dri libegl1
fi

echo "Preparing isolated Python runtime..."
sudo python3 -m venv /opt/depeche-modep/venv
sudo /opt/depeche-modep/venv/bin/python -m pip install --upgrade pip
sudo /opt/depeche-modep/venv/bin/python -m pip install /usr/lib/depeche-modep/src
sudo /opt/depeche-modep/venv/bin/python -m pip check
/usr/bin/depeche-modep --help >/dev/null

if [ "$kiosk" = true ]; then
    python3 /usr/lib/depeche-modep/configure-startup.py kiosk "$server"
elif [ "$autostart" = true ]; then
    python3 /usr/lib/depeche-modep/configure-startup.py desktop "$server"
fi

echo "Installed. Close any running controller before starting the updated version."
if [ "$kiosk" = true ]; then
    echo "At the local tty1 console, run: depeche-modep-kiosk"
    echo "For boot launch, keep Console Autologin enabled. No desktop is required."
else
    echo "In a graphical session, run: depeche-modep --backend modep --server $server --fullscreen"
fi
