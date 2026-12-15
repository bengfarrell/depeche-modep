# Depeche MODEP

A native Kivy touchscreen controller for an existing Pisound/MODEP installation.
Designed around an 800x480 landscape display, with responsive layouts
for other 5-inch and 7-inch resolutions.

## Run on a Mac or Pi

Use Python 3.9 or newer in a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
depeche-modep
```

If the system-created virtual environment has an older pip that cannot perform
editable `pyproject.toml` installs, run `python -m pip install --upgrade pip` first.

The default is a silent offline mock with three pedalboards: guitar, synth, and
voice. The app opens in the visual **Pedalboard** view. Tap a pedal to edit its
controls; Back returns to the board. **Effects** remains a quick bypass/control view.
Pedal settings use four-control pages in a 2x2 layout at 800x480. Use
**Previous / Next** and the **1 of 2** indicator in the footer; Back and bypass
remain accessible on every page. Smaller windows show fewer
controls per page rather than requiring scrolling. Tape Echo in the guitar
demo has six controls so you can try both pages. Effects and connection lists
still scroll when necessary.
Pan the board to see longer or branched paths. Connection colors distinguish
audio, MIDI, and CV; the graph reflects actual connections, not a fictional
linear chain. Use **Drop link** in Effects and the header's retry-arrow icon to exercise
disconnected UI states.

## Status at a glance

The single header groups the pedalboard name, save action, connection, audio
readings, and pedalboard/options action, leaving the body for the pedalboard or
pedal controls. A plug means connected, a slashed plug means disconnected,
sync arrows mean connecting/loading, and a warning triangle means state needs
resync. Color reinforces these icons rather than carrying their meaning alone.
The offline mock has a muted-speaker icon and an explicit **Demo / no audio**
subtitle. Tap the connection icon for details and the full, scrollable error message.

The processor icon shows JACK audio-processing load as a percentage; the warning
icon shows the xruns count. Only numbers appear beside these icons, without
JACK/xruns labels. These are read-only badges, not buttons; the connection badge
retains the labeled explanations and diagnostics.
JACK load is not overall Pi CPU utilization; xruns
counts reported audio buffer underruns/overruns. Unavailable readings show `--`,
and disconnected readings are hidden rather than presented as current.
Connection/reconnection is automatic. An extra retry-arrow button appears in the
header only when Retry or Resync is needed; the details popup labels the action.

The header's floppy-disk button opens the existing Save/Save as new dialog.
Its checkmark means saved; its pencil means unsaved changes or a board not saved
yet. Both the icon and its color change. The board name and save button remain
visible in the pedal editor, with the pedal name below. The stacked-board icon
opens pedalboard selection; in the pedal editor it becomes a sliders/options icon.
Errors and activity use a compact header subtitle rather than a separate body row.
Save status describes the pedalboard, not independent DSP verification.

Each header item has a rounded background enclosing its icon and any value.
Icons use lighter half-width strokes. Action badges retain touch feedback;
the JACK load and xruns badges do not open a modal or respond as buttons.

## Plugin presets and Dexed voices

Open a pedal's controls and tap **Presets** in the footer. Search by name, or
use **Previous / Next** to browse the installed presets in groups of 20.
Only one page of buttons is built at a time to keep large Dexed libraries
manageable on the Pi. Choose a preset and **Confirm** to replace that pedal's
settings. This can change or interrupt sound; use safe listening levels.
Browsing or closing the list does not change anything.

The list comes from MODEP's LV2 plugin metadata and supports both instrument
voices (including Dexed) and effect presets. It only lists presets already
installed and exposed by MODEP; it does not download voices or import raw DX7
SysEx/cartridge files. An empty list explains this explicitly. After installing
or saving presets through MODEP, use **Resync** to reread the metadata.

**Last selected** identifies the last reported/loaded preset, not a guarantee
that all controls still match it after further edits. MODEP's parameter events
update the controls after loading; the app does not replace them with guessed
defaults. Use the header's **Save** action to retain the selected voice and
other changes in the pedalboard. Creating or overwriting plugin presets remains
in MODEP's web UI. The offline synth demo includes three silent example presets.

## Building a pedalboard

- Tap **+** on a connection to open the pedal browser directly. Choose a pedal,
  then confirm insertion; an ordinary mono connection is wired automatically.
- For parallel links between the same pedals, **+2** (or another count) opens
  the browser for those channels. Stereo pedals get explicit input/output channel
  choices; a single-input pedal asks which channel to change and preserves the others.
- **Add pedal** offers **Stereo (L+R)**, **Mono left** (Output 1), and **Mono right**
  (Output 2) for the main hardware destination. The selected paths pass through
  the new pedal; other output paths stay unchanged. A shared mono feed can pass
  through one pedal to both outputs, including an unused opposite channel.
  Separate stereo feeds require separate pedal inputs and explicit channel
  mappings; they are never silently mixed. Adding a mono pedal to separate stereo
  feeds offers **Insert before [effect]** when an upstream input exists,
  **Use two pedals (keep stereo)**, or **Mix to mono (both outputs)**.
  Two instances have independent controls and extra DSP cost. Mono mixing
  explicitly sums the signals without attenuation, loses stereo separation,
  and warns about clipping and phase cancellation before confirmation.
  Other hardware output positions remain
  available. Instruments and other non-through devices open a guided new-path
  setup instead of replacing an incompatible audio connection.
- Tap **Output 1** or **Output 2** to choose **Stereo (L+R)**, **Mono left**, or
  **Mono right** for the main hardware destination. Stereo copies a mono feed to
  both channels; existing separate left/right mappings are preserved. A stereo
  pedal with an unconnected opposite output gets an explicit channel chooser.
  Mono modes use one hardware channel; when both are connected, the opposite
  side is disconnected, not automatically downmixed.
  The graph labels this recognized pair **Output 1 (Left)** and **Output 2 (Right)**;
  additional or unpaired hardware outputs retain their channel numbers.
- Tap **Input 1** or another input to change its hardware source. Additional
  hardware outputs remain available as individual-channel destinations.
  Confirmations list affected routes; pedals and other hardware assignments
  remain unchanged.
  On an empty board, tap an endpoint or **Add pedal** to build the first connected path.
- New-path setup uses friendly device names and matching signal types, including
  MIDI into a synth and audio out. New paths default to Stereo when the standard
  left/right hardware pair is available. Sole hardware sources can be preselected;
  multi-output pedals require separate left/right output choices for Stereo;
  ambiguous channels require a choice. Sharing an already-fed output shows a warning.
- **Advanced** holds individual-port wiring, connection inspection/disconnection,
  and intentionally unconnected additions.
  **Wire individual ports** has an explicit Audio/MIDI/CV signal-type selector
  and matching source/destination choices. Opening it for a synth with MIDI
  input and no audio input defaults to MIDI (for example, **All MIDI In** to
  **Dexed / MIDI Input**). Select Audio separately to connect the synth's sound
  output to an effect or hardware output. Missing MIDI sources are reported
  explicitly; devices must be exposed by MODEP.
- A pedal's **Options** menu shows its connections and offers confirmed removal.
- The header's **save icon** opens **Save** to overwrite the current board or
  **Save as new** to preserve the original.
  Changes are live and indicated by the pencil in the save icon until saved.
  Switching boards prompts before discarding unsaved edits.
- Close modals with the **X** in the top-right header. Confirm, Save, and other
  actions remain below the content; closing does not apply changes.

The browser reads plugin metadata without adding anything. Closing inspection
or channel selection leaves the board unchanged. Automatic insertion is deliberately
conservative: it requires exactly one matching input and output; multi-port
mapping is explicit. Only selected links change, preserving other channels and branches.
Removing a pedal removes its connections; it does not automatically bridge them.

Hardware outputs are distinct from the virtual output ports on pedals.
[Pisound](https://blokas.io/pisound/docs/specs/) has two audio output channels,
left and right through one stereo output jack. The hardware selector lists all
compatible endpoints MODEP reports, not a hardcoded pair; additional audio
interfaces must be configured and exposed through MODEP/JACK before their
channels are available here.
Stereo mode recognizes MODEP's standard `playback_1`/`playback_2` pair only;
it does not guess pairings for other interfaces or create missing hardware ports.
The graph continues to show actual per-channel connections. Existing boards are
not automatically rewired when loaded.

Routing edits can interrupt or briefly overlap audio. Confirmation is required
for adding, connecting, disconnecting, and removing. Avoid feedback loops and
test edits at safe levels, not during a performance. The real adapter builds the
replacement paths before disconnecting originals and attempts to restore them
and clean up on failure, including physical endpoint changes. If restoration
cannot be confirmed, it retains replacement paths where necessary, keeps a
visible warning, and requires explicit **Resync**
before further routing edits.

The mock catalog uses fixtures from its demo boards. Mock saves live in memory
for the current application session; real saves are stored by MODEP.

Control a real Pi from your Mac using the URL of its existing MODEP web UI:

```sh
depeche-modep --backend modep --server http://YOUR_PI_ADDRESS
```

Run the same backend on the Pi, using its actual local MOD-UI address:

```sh
depeche-modep --backend modep --server http://127.0.0.1 --fullscreen
```

These URLs are examples, not port detection. Include the port if your installation
needs one. Use `--size 1024x600` or another resolution for a different window.
`--fullscreen` uses the display's resolution rather than the requested window size.
It also enables Kivy's docked on-screen keyboard for searching and naming boards;
press Enter or tap outside the field to dismiss it.

## What works in this first slice

- A visual Pedalboard workspace, pedal-first insertion, guided channel/instrument
  setup, physical I/O selection, advanced port wiring, removal, and saving through both backends.
- Pedalboard selection, effect overview, and bypass.
- Searchable, paged LV2 plugin preset selection with confirmed loading.
- Generic numeric, logarithmic, integer, toggle, and enumeration controls.
- Paged pedal settings with stable control order and no scrolling.
- One MODEP backend for local and Wi-Fi operation, with background networking,
  latest-value gesture coalescing, state replay, and automatic reconnection.
- An in-process mock using the same application-state model.

Audio and MIDI stay on the Pi. This application does not install plugins, stream
audio to the Mac, or replace JACK/MOD-HOST. Continue using MODEP's browser UI for
advanced board construction, custom plugin features, and MIDI controller mappings.
Pedalboard loading can interrupt audio; it is not promised to be gapless.

## Real MODEP compatibility

The adapter targets the inspected Blokas MOD-UI `modep-1.13-ps` protocol. Verify it
against your installed version before relying on it live. It uses HTTP
`/pedalboard/list`, `/pedalboard/current`, `/pedalboard/load_bundle/`,
`/effect/get`, and the text protocol at `/websocket`.
Editing additionally uses HTTP GET `/effect/list`, `/effect/add/...`,
`/effect/remove/...`, `/effect/connect/...`, `/effect/disconnect/...`, and
`/effect/preset/load/...?uri=...`, and POST `/pedalboard/save`. Plugin preset lists
come from `/effect/get`; WebSocket `preset` and `param_set` events reconcile
the selected preset and control values, including changes from other clients.
If loading cannot be confirmed, it may have partially applied; a visible
warning requires explicit **Resync** before further pedalboard edits.

HTTP editing acknowledgments and WebSocket state describe MODEP's control state,
not an independently verified JACK audio graph. In the inspected fork,
disconnect reports success even when JACK's disconnect fails. The application
cannot guarantee physical audio-path changes or atomic insertion from that API.
Verify routing on the Pi before relying on live editing.

`/pedalboard/current` is a special case: the Blokas fork returns a plain bundle
path (or an empty body when no board is selected), while other versions may
return a JSON string. Both forms are supported. Other HTTP routes still require
JSON; empty or invalid responses report the failing URL, HTTP status, and
content type rather than a bare JSON decoding error. If an endpoint returns
HTML, check that `--server` points to MOD-UI with the correct port, not another
service or a login page. Kivy manages application logging so terminal warnings
are not duplicated by a second Python console handler.

MOD-UI does not acknowledge parameter commands to their sender. Controls show
the requested value without repetitive **SENT** tags or routine warnings. These
values remain separate from observed state internally. Subsequent observed
updates or fresh state replay replace that requested value. Tap the connection
indicator and choose **Resync** to reconcile requested values if necessary.
The connection details explain this limitation; real errors and recovery needs
remain visible.

Connection errors remain visible, controls disable during loading/disconnection,
and queued commands are discarded on loading/reconnection. The real backend
never falls back to the mock. Exiting closes only the UI connection; it does not
stop audio services. The installed MODEP's last-client lifecycle still needs
hardware validation.

## Install or update on Patchbox OS / Raspberry Pi OS

An internet-connected installer is available for Debian-based Pi systems with
**system Python 3.9 or newer**. Choose a minimal X11 kiosk (no desktop environment)
or launch inside an existing desktop. It installs this controller, not MODEP,
plugins, or an audio engine. Older Patchbox images with Python 3.7 are not supported
by this installer; do not replace their system Python.

Build on your Mac or Linux development machine (Python 3.9+, no Debian tools or
Docker required):

```sh
python3 scripts/build-deb.py --revision 4
scp dist/depeche-modep_0.1.0-4_all.deb dist/install-on-pi.sh YOUR_USER@YOUR_PI:~/
```

The app version comes from `pyproject.toml`. Increment `--revision` for each
iteration, then copy both artifacts again. The package is architecture-independent;
the installer downloads Python dependencies for the Pi's architecture.

On the Pi, run **as your normal console-login user, not with sudo**:

```sh
bash ~/install-on-pi.sh ~/depeche-modep_0.1.0-4_all.deb \
  --kiosk --server http://127.0.0.1
```

Use the actual MOD-UI address, including its port when needed. Installation can
run over SSH; the graphical session itself must start at the local console.
Use `--autostart` instead of `--kiosk` for a desktop installation. These flags are
mutually exclusive; choosing one disables this app's other startup mode.
Omit both flags and `--server` to update without changing existing startup settings.

The script requests sudo to install the local `.deb` and OS dependencies via apt,
then installs Kivy and the app from PyPI/local package sources into a private
`/opt/depeche-modep/venv`. Internet access is required, including during updates.
Only run installer/package files you trust. Run the companion script for every
update: installing the `.deb` alone does not prepare/update the Python runtime.
Installation failures are reported; updates are not transactional and a failed
update may require rerunning the installer. Close the controller before updating.
MODEP audio services are not restarted or reconfigured. The script does not
reconfigure the kernel/display driver, enable autologin, or reboot the Pi.

### Console kiosk (recommended for a dedicated touchscreen)

Keep **Console Autologin** enabled for the installer user on **tty1**. If the Pi
already boots to a terminal logged in as that user, leave this setting alone.
Otherwise select Console Autologin in `sudo raspi-config` or Patchbox's
boot-environment settings. Do not select Desktop Autologin for kiosk mode.

`--kiosk` installs Xorg, libinput touchscreen support, Mesa rendering dependencies,
and X11 startup utilities without their recommended desktop packages. It adds
an idempotent, marked login hook to the user's active login profile (`.bash_profile`,
`.bash_login`, or `.profile` for bash; `.profile` for sh/dash). Other login shells
are rejected explicitly. The original profile is backed up once with the suffix
`.depeche-modep.bak`; existing profile content is preserved.

At the next tty1 login, this hook starts **only X11 and the fullscreen app**:
no desktop shell, window manager, panel, display manager, or browser. X11 TCP
listening, its cursor, and supported screen-blanking features are disabled.
SSH logins, other consoles, and existing graphical sessions do not start a kiosk.
The app automatically reconnects while MODEP starts.

The kiosk launcher passes `--input-mode x11`: touch arrives only through X11's
pointer events, not also through Kivy's direct Linux input-device providers.
This prevents duplicate taps that can close dropdowns immediately or skip
parameter pages. The override is process-local; it does not rewrite your Kivy
configuration. Ordinary launches keep `--input-mode auto` and their existing
native providers. Use `--input-mode x11` when manually launching inside the same
X11 environment if needed; it is not intended for direct-device/DRM deployments.

To try it immediately, run this at the Pi's **local tty1 console**, not over SSH:

```sh
depeche-modep-kiosk
```

Or reboot after installation to exercise automatic startup. Closing the app or
a startup failure returns to the console; it is deliberately not a crash/restart
loop. Custom profile commands that exit or replace the shell before the appended
hook can prevent startup.

Kiosk output goes to `~/.local/state/depeche-modep/kiosk.log` (or
`$XDG_STATE_HOME/depeche-modep/kiosk.log`); one previous log is retained. For Xorg
failures, also read the Xorg log referenced there. Verify the Kivy log reports
the expected GPU renderer, not unintended software rendering. Display/touch
rotation and a working KMS driver still depend on the Pi's existing setup.
Do not run the kiosk as root or loosen device permissions to bypass an error.

To disable kiosk startup from SSH or a console, without stopping an active app:

```sh
depeche-modep-kiosk --disable
```

This removes the per-user `~/.config/depeche-modep/kiosk-server` file (or uses
`$XDG_CONFIG_HOME`), leaving the login hook inactive. Rerunning the installer with
`--kiosk` re-enables it. To remove the hook entirely, delete the marked
`BEGIN depeche-modep kiosk` / `END depeche-modep kiosk` block from the login profile.

### Existing desktop

Install with `--autostart` and enable **Desktop Autologin** for the same user.
This creates `~/.config/autostart/depeche-modep.desktop` (or uses
`$XDG_CONFIG_HOME`) and disables any configured kiosk hook. To test manually from
a terminal inside that desktop:

```sh
depeche-modep --backend modep --server http://127.0.0.1 --fullscreen
```

Remove the `.desktop` file to disable desktop autostart.

If Kivy must build from source instead of using a wheel, additional development
dependencies may be necessary; use the Kivy instructions linked below for your
OS/architecture. Packaging and scripted checks do not replace testing the actual
Pi's display, touch input, and MODEP connection.

To uninstall, disable the chosen startup mode, then run
`sudo apt-get purge depeche-modep`. Purge also removes the private Python runtime.
Per-user configuration, profile backups, logs, and Kivy settings remain in your
home directory. A leftover kiosk hook is inactive once its launcher is removed.
Removing this controller does not remove MODEP or the installed X11 dependencies.

## Pi display setup

Use either the minimal X11 kiosk above or a working graphical desktop, with
the display and touch input configured. Use Kivy's SDL2 provider and verify
hardware-accelerated rendering.
Do not use old Pi 1-3 DispmanX/`egl_rpi` instructions on Pi 5.

Pi OS may require SDL2/OpenGL and input dependencies if wheels are unavailable;
follow the [Kivy installation documentation](https://kivy.org/doc/stable/installation/installation-rpi.html)
for the installed OS. Do not alter the working MODEP audio setup just to launch
this controller. Minimal X11 kiosk and desktop autostart are supported; direct
KMS/DRM deployment is not implemented.

## Development

```sh
python -m unittest discover -s tests -v
```

Core backend/model tests do not open a graphical window. Architecture, scope,
and implementation decisions are recorded in [DECISIONS.md](DECISIONS.md).

To exercise Pedalboard editing, status indicators, parameter paging, and resizing with Kivy on a machine with a
working graphical session:

```sh
python -m unittest discover -s tests/ui -v
```
