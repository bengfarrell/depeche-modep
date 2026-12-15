# Touchscreen MODEP interface: architectural decisions

Recorded: 2026-12-13.

Status: architecture selected and first application slice implemented. The
installed MODEP version and physical Pi display have not yet been tested.

## Goal

Build a touchscreen control surface for an existing Raspberry Pi 5 running
Pisound and MODEP. Support guitar effects, MIDI-controlled LV2 synthesizers,
and microphone effects without replacing MODEP's audio engine.

Keep the existing case and design primarily for its 5-inch display, with
layouts that also work on 7-inch displays. Use Quad Cortex as inspiration
for interaction and visual hierarchy, not as a promise of equivalent DSP,
amp capture, plugin compatibility, or seamless preset switching.

## 1. Keep audio and MIDI processing on the Pi

Decision: this application is a controller, not an audio engine.

MODEP, MOD-HOST, JACK, and installed LV2 plugins remain responsible for
processing and routing. A UI crash or Wi-Fi interruption must not deliberately
unload the pedalboard or stop those services.

The Mac controls the real Pi over the network; audio still enters and leaves
the Pi. Network audio streaming and running the Pi's plugins on macOS are
outside the initial scope. External MIDI performance input should go directly
to the Pi rather than through the UI or Wi-Fi.

## 2. Use two backends, not three application modes

Decision: one UI and application-state model, with two interchangeable backends:

| Backend | Use | Configuration |
| --- | --- | --- |
| MODEP | On-device control | Actual local MOD-UI HTTP base URL |
| MODEP | Mac controlling the Pi | Pi's reachable MOD-UI HTTP base URL |
| Mock | Offline UI development | Deterministic in-process fixtures |

Local and remote MODEP connections differ only by server address. Window size
and fullscreen are independent presentation settings, not backend modes.
Do not assume the service's port; use the address that actually serves the
existing MODEP web interface.

The mock must support the same application-level commands and events as the
real adapter, including parameter changes, bypass, loading, disconnection,
and failures. It does not produce audio. Never silently switch a failed real
connection to mock mode.

Start with an in-process mock. A separate fake HTTP/WebSocket server is only
justified later for protocol-level integration tests.

## 3. Control MODEP through MOD-UI

Decision: use MOD-UI's HTTP routes and WebSocket protocol, isolated inside a
MODEP adapter. Do not write pedalboard files directly or open a competing
MOD-HOST control connection.

The inspected Blokas fork exposes pedalboard listing, current-state information,
bundle loading, plugin metadata, and `/websocket`. Its WebSocket accepts
`param_set` and other control commands; MOD-UI reports current state and
subsequent changes to connected clients.

This is the web application's implementation interface, not a guaranteed
stable, versioned public API. Confirm the installed version before selecting
exact request formats. In particular, do not assume all control messages are
JSON or that every HTTP success means the audio state changed.

One inspected HTTP parameter handler can return true without applying a change
when the HMI is uninitialized. The adapter must therefore reconcile commands
with observed state rather than treating that response as proof of success.

The backend spike must verify:

- Initial state replay, `data_ready` flow control, and heartbeat handling.
- Plugin identity, parameter ranges and types, bypass, and pedalboard loading.
- Synchronization with changes made by MIDI and the existing browser UI.
- Reconnection followed by fresh state reconstruction, without replaying stale
  parameter commands.
- First/last WebSocket client behavior; MOD-UI starts and ends UI sessions.
- Preservation of audio when this controller disconnects or exits.

Network work must not block Kivy's UI thread. Marshal state updates onto the
UI thread, coalesce continuous parameter gestures, and show connection,
loading, pending, and error states explicitly. Keep MODEP's control service
on a trusted network; public Internet exposure is not part of this design.

## 4. Use Kivy/Python

Decision: use Kivy/Python for the native, touch-first interface on Linux and
macOS. The user has already built a similar Kivy application that worked well
on Raspberry Pi 4. This experience supports choosing Kivy for the Pi 5 rather
than treating framework selection as an open question. Keep backend and state
logic independent of Kivy widgets for maintainability and mock development.

Start with core Kivy and custom controls; do not add a large widget framework
before it is needed. Do not build another web UI or support a second UI
framework: MODEP's existing web interface already serves larger-screen editing.
The Kivy application serves the dedicated touchscreen use case.

Validate Kivy on the actual Pi OS and display early. Prefer SDL2 with hardware
acceleration through a supported display session initially. Older Raspberry Pi
`egl_rpi`/DispmanX guidance does not apply to Pi 5. Direct KMS/DRM operation is
a later deployment option, not a prerequisite.

## 5. Build a performance surface before a full editor

Decision: retain MODEP's web UI for complex board construction initially.
The first useful touchscreen release should provide:

- Pedalboard selection.
- A readable signal-chain overview with large bypass controls.
- A plugin page with a small set of prominent controls and access to remaining
  parameters.
- A performance page with user-selected controls, plus connection and loading
  status.

Render generic controls from LV2 metadata, including units, bounds, enumeration,
toggle, integer, and logarithmic behavior. Do not try to embed every plugin's
browser GUI inside Kivy. File selectors, custom widgets, and unusual plugin
features can remain web-only until explicitly supported.

Design for measured resolution, aspect ratio, and physical touch-target size,
not diagonal size alone. Use paging and detail views instead of shrinking a
desktop pedalboard. Avoid hover-only interactions, dense grids, and drag-only
controls. Do not force all MODEP routing graphs into a fixed Quad Cortex grid.

## 6. Confirm hardware limits independently of the UI

Decision: preserve the case, but verify the display's connector, mounting,
rotation, touch input, power budget, cooling, and any GPIO overlap with Pisound
before selecting a display or deployment configuration.

Pisound provides two audio inputs and two outputs, not separate dedicated
guitar and microphone inputs. Simultaneous guitar and microphone processing
requires appropriate cabling, gain staging, and channel routing. Its published
specifications list no phantom power; microphones may need an external preamp
and, where required, phantom supply. A high-impedance instrument buffer may
also be appropriate.

Synth availability and MIDI behavior depend on installed LV2 plugins and
MODEP routing. Do not promise gapless pedalboard changes or hardware true
bypass based on the appearance of UI controls.

## Implementation order

1. Confirm the installed MODEP version, server URL, display specifications,
   and required simultaneous input/output routing.
2. Prove the real backend from the Mac: connect without a browser, reconstruct
   a board, change one parameter and bypass, load a board, and reconnect.
3. Build the shared state model, deterministic mock, and first Kivy screens;
   perform a small hardware-accelerated display/touch smoke test on the Pi.
4. Exercise the same screens against real MODEP over Wi-Fi and locally.
5. Add fullscreen startup and supervised launch without changing audio-service
   ownership; then expand editing features based on actual use.

## Sources

- [MODEP overview](https://blokas.io/modep/docs/): MODEP uses MOD-UI and MOD-HOST.
- [Blokas MOD-UI fork](https://github.com/BlokasLabs/mod-ui/tree/modep-1.13-ps):
  inspected `mod/webserver.py`, `mod/session.py`, and `mod/host.py` for routes,
  WebSocket commands, state reporting, and client lifecycle. This branch is
  reference evidence, not confirmation of the installed software version.
- [Kivy Raspberry Pi installation](https://kivy.org/doc/stable/installation/installation-rpi.html):
  SDL2, hardware acceleration, and legacy renderer limitations.
- [Pisound specifications](https://blokas.io/pisound/docs/specs/):
  audio channel count, input characteristics, phantom power, and GPIO usage.

## First implementation decisions

- Ship a runnable offline mock first, alongside the real adapter. Default launch
  is explicitly MOCK; real operation requires `--backend modep --server URL`.
- Use core Kivy widgets with a dark, category-colored effect overview and
  full-width touch controls. Prioritize four effects or four parameters at
  800x480; larger boards and parameter lists scroll. Narrow windows use one column.
- Show actual routing as a read-only connection list in this slice. A graphical
  routing editor and user-assigned performance controls remain future work.
- Use Python's standard HTTP client and `websocket-client` on one background
  worker. Publish copied state snapshots to Kivy through its Clock rather than
  mutate widgets from a network callback.
- Coalesce parameter gestures into a latest-value buffer. Discard commands when
  loading or reconnecting so old gestures cannot affect a different pedalboard.
- Source inspection found that WebSocket parameter commands are broadcast to
  other clients, excluding the sender. Keep requested values separate from
  observed values and visibly mark them SENT, not confirmed. Do not introduce
  an extra observer connection solely to manufacture acknowledgments.
- Filter host-designated, hidden, trigger, and fixed-value ports from generic
  controls. Patch/file/custom GUI controls remain web-only. Positive logarithmic
  ranges use geometric scaling; ranges starting at zero or below use linear
  scaling to avoid invalid logarithms.
- Expose metadata/connection errors, disable controls during disconnection or
  loading, and offer reconnect. A failed real adapter must never become a mock.
- Keep installation in a project virtual environment. Do not change system
  Python, MODEP services, GPIO configuration, or boot behavior in this slice.
- Exercise the transport with a local HTTP/WebSocket fixture and the actual
  Kivy window on macOS. This is not a substitute for Pi audio, MIDI, touchscreen,
  and installed-version compatibility checks.

First-slice verification on macOS: core and transport tests passed, including
HTTP/WebSocket replay, unconfirmed commands, board loading, and reconnection.
The actual Kivy window exercised both the mock and the real adapter against the
fixture. At 800x480, four effects and four parameter controls fit without
scrolling; 1024x600 and narrow 480x320 layouts were also exercised. Screenshots
were kept as session artifacts rather than application assets.

## Current-pedalboard response correction

A reported JSON decoding failure exposed an incorrect assumption in the first
adapter and its fixture. Inspection of the Blokas fork's `JsonRequestHandler`
confirmed that string responses are written verbatim: `/pedalboard/current`
returns a plain absolute bundle path, or an empty body for no current board.

Decision: parse this endpoint explicitly as a path, accepting a JSON string
where a version encodes it. Do not apply a generic text fallback to JSON
endpoints, and reject HTML, invalid JSON strings, and invalid path responses.
HTTP decoding errors must identify the request URL, status, and content type
without printing response bodies. Update the transport fixture to reproduce
the real plain-text response rather than mask this incompatibility.

Decision: let Kivy configure application logging. Remove the entry point's
`logging.basicConfig`, which added a second console handler before Kivy installed
its own handlers. Preserve warning visibility in the terminal and UI.

## Pedal parameter navigation proposal

The user asked for an alternative to scrolling through a pedal's settings.
Neural DSP's current hardware manual describes compact, device-specific
parameter editors: most occupy the bottom half of the screen, while special
devices use a full-screen editor. Continuous controls support vertical dragging
and numeric entry; physical rotary footswitch encoders also control assigned
parameters. This hardware interaction is important context, not something a
touch-only Pi interface can assume.

Direction proposed during discussion (implemented below): replace vertical scrolling in the pedal
editor with fixed pages of four controls in a 2x2 layout at 800x480. Provide large
Previous/Next buttons and an explicit page indicator, retaining stable parameter
order. Keep bypass and return navigation accessible on every page. Do not require
swiping, because parameter gestures can conflict with navigation gestures.

Keep the existing sliders initially rather than copy rotary controls designed
around Quad Cortex's encoders. Consider tap-to-enter numeric values and a
user-configurable main/favorites page later. Generic LV2 metadata does not reliably
identify which parameters matter most, so do not silently guess semantic groups.
Pagination is our proposed adaptation, not a verified claim about the Quad
Cortex hardware's exact overflow-navigation mechanism.

Reference: [Quad Cortex Parameter Editors](https://neuraldsp.com/manual/quad-cortex#Parameter-Editors).

## Pedal parameter pages implemented

Decision: use the existing footer for Back, bypass, Previous, a page indicator,
Next, and Reconnect while editing a pedal. This preserves the full control area
at 800x480 instead of adding a navigation row that would squeeze four controls.
The mock's Drop link action remains on the effects/routing footer.

Show four controls in a 2x2 page at 800x480 and larger landscape sizes. Smaller
windows reduce page capacity to the number of one/two-column and one/two-row
controls that fit. Resizing keeps the previously visible control within the new
page, and page boundaries disable Previous/Next. Pedal editors have scrolling
disabled; effect and routing lists retain their existing scrolling behavior.

Preserve metadata order and backend-owned values across page changes. Reset
navigation on opening a pedal or changing its board/plugin identity, clamp the
page if metadata removes controls, and continue receiving off-page updates.
Keep navigation and Reconnect usable while disconnected, but disable parameter
edits and bypass as before.

Add Tone and Wow & Flutter to the mock Tape Echo so offline development exposes
two pages without connecting to MODEP. Direct numeric entry and user-selected
main/favorites controls remain deferred; this change implements paging only.

## Quad Cortex grid versus our current views

Clarification after the routing discussion: separating an Effects performance
view from a Routing editor is our adaptation, not the Quad Cortex's exact
navigation model. Its main Grid combines signal-chain construction and access
to block settings. Tap an empty slot to browse/load a virtual device; tap an
existing block to open its parameter editor. Splitter/mixer blocks support
parallel paths. The documented Grid has four rows of eight device slots.

If we pursue a closer interaction model, evolve the read-only Routing view into
a visual Pedalboard view with add positions and tappable existing blocks. Keep
Effects as an optional quick-control view rather than imply that Quad Cortex
requires a separate routing tab. This is a future direction, not implemented
editing. Preserve MODEP's actual audio/MIDI port topology rather than assume
Quad Cortex's fixed slots and automatic audio-path rules fit arbitrary LV2
plugins.

Reference: [Quad Cortex Grid](https://neuraldsp.com/manual/quad-cortex#Grid's-Layout).

## Visual Pedalboard workflow implemented

The user selected leaning into the Quad Cortex workflow where it fits MODEP.
Make Pedalboard the main workspace, replacing the read-only Routing tab. Existing
pedals open the parameter editor and Back returns to the originating workspace;
Effects remains a quick-control view. Connection "+" points expose insertion
and disconnect actions. Add pedal opens a searchable installed-plugin browser.

Use a topology-based, pannable graph rather than a fixed four-by-eight grid.
Retain branches and cycles; show unconnected plugins without invented edges.
Unused hardware ports remain available in the Connect dialog rather than crowding
the board. Audio, MIDI, and CV have distinct connection colors. Arbitrary port
connections use explicit output/input selectors with matching-type validation.

Automatic insertion only replaces one explicitly selected link and requires
exactly one matching plugin input/output. Do not silently guess stereo channel
mapping, bridge branches, or treat a MIDI-controlled synth as an audio-through
effect. Multi-port plugins can be added unconnected and wired explicitly.
Pedal removal is confirmed and removes its links without automatic passthrough.

Queue real editing on the existing network worker and discard queued edits on
loading/reconnection. Build the replacement route before removing the original.
Attempt restoration and cleanup on failure; if restoration is uncertain, retain
the replacement rather than remove a potentially working path. Latch partial-edit
warnings across automatic reconnects and require explicit user reconnect before
further routing edits. Changes are live, with confirmation explaining possible
interruption/overlap, and require explicit Save/Save as new for persistence.

Source inspection verified MOD-UI's GET add/remove/connect/disconnect handlers
and POST save format. Important limitation: the inspected host's disconnect
callback reports true even when JACK disconnect fails. HTTP/WebSocket control
state is not proof of the physical audio graph; no atomic or glitch-free editing
guarantee is possible through this interface. Pi audio validation remains required.

Mock editing uses the same typed ports and insertion rules. Mock saved boards
persist only within the process; real saves remain MODEP-owned. No plugin
installation, drag-to-reorder, dedicated splitter/mixer creation, or Neural DSP
assets are added in this slice.

Group parallel port links between the same nodes under one counted "+" picker
instead of overlapping touch targets. Require choosing the exact channel before
insertion/disconnect. Keep pending parameter commands ahead of queued Save/edit
operations rather than drop the final gesture. Prompt before switching away from
unsaved edits.

Fullscreen launch enables Kivy's docked keyboard alongside hardware typing so
plugin search and Save naming do not require a physical keyboard on the Pi.
Windowed Mac development retains its system keyboard behavior.

Verification for this slice exercised the mock and real HTTP/WebSocket adapter,
including insertion/rollback, explicit connections, saving/reloading, grouped
channel selection, preserved parameter commands, and return navigation. The
running Kivy window also completed confirmed insertion and Save as new through
the adapter's local fixture. This does not establish Pi-side JACK/audio behavior.

## Compact connection and save status

Decision: remove the permanently visible Reconnect action from every footer.
The real backend already connects and retries automatically. Offer Retry in the
status row only while disconnected between attempts, and Resync when incomplete
metadata or a latched partial-edit warning requires fresh state. Expose that
requirement explicitly in backend snapshots rather than infer it from error text.
Reject non-object plugin metadata before caching it so an invalid response becomes
a visible, recoverable metadata error rather than stopping the connection worker.
Automatic reconnects retain partial-edit warnings; explicit Resync clears the
latch and requests a fresh replay, preserving the existing routing safeguards.

Decision: rename the graph-wiring action to Wire ports so it cannot be mistaken
for connecting the application. Replace routine MODEP/Connected text with a
drawn connection icon, grouping JACK load and xruns beside it. Use distinct shapes
as well as colors for connected, connecting/loading, disconnected, resync, and
demo states. Preserve the explicit Demo / no audio label; a mock must never look
like confirmed live audio operation. Hide disconnected readings and clear old
metrics before a new connection attempt.

Decision: move save state to a check/dot icon beside the actual pedalboard name.
A board without a saved bundle is unsaved even if its modified flag is false.
Keep that board context in the pedal editor and show the pedal name beneath it,
rather than imply that the save icon applies to only that pedal. Tapping the
save icon explains its state and offers the existing Save dialog when needed.
No new text inputs or dependencies are introduced.

Decision: use core-Kivy canvas icons with touch-sized targets, not font-dependent
Unicode glyphs or external assets. Keep the status row's height constant so
errors, recovery actions, and SENT feedback do not change parameter-page capacity
or reset graph pan. Full errors remain accessible in a scrollable status popup.
Unconfirmed parameter requests retain SENT feedback; their optional Resync action
is inside the popup rather than cluttering the normal interface after every edit.
Save status remains separate from parameter-delivery or physical-audio confirmation.

Verification: 31 core/transport tests and 16 graphical tests passed. The running
Kivy app used the real adapter against the local HTTP/WebSocket fixture to show
connection status, JACK load, xruns, and save state at 800x480, then resized its
native window to 480x320 and retained a fitting parameter page. This does not
replace verification of touch input or audio behavior on the Pi.

## Icon-based single header

Decision: consolidate the name, save action, connection, audio readings, and
pedalboard/options action into the existing fixed-height header. Remove the
separate body status row and footer Save button. Keep the board name visible in
the pedal editor; use Current pedalboard when no name is available. Activity,
errors, demo identity, and SENT feedback remain visible as header subtitles,
with full diagnostics in the existing scrollable popup.

Decision: replace standalone colored circles with meaningful drawn pictograms:
plug/slashed plug for connection, sync arrows for connection attempts and recovery,
muted speaker for the silent demo, processor for JACK load, and warning triangle
for xruns or uncertain connection state. Show only a percentage and integer beside
the audio icons, retaining labeled explanations on tap. Continue hiding stale
disconnected readings and explicitly distinguishing the mock from live audio.

Decision: make the save-state icon the actual Save button, using a floppy disk
with a checkmark or pencil rather than separate status and action controls.
Open the existing naming/Save as new dialog even when the board is already saved.
Use stacked-board and sliders icons for selection/options to preserve title space
on narrow displays. Retain at least 44-pixel logical touch widths, size numeric
readings to their content, and truncate long names rather than overlap controls.
No icon font, assets, or dependencies are added.

Keep the header height constant through status changes so graph pan and parameter
pages remain stable while returning the former status-row space to the workspace.

## Lighter header badges

Decision: halve each existing icon stroke without shrinking the icon geometry,
and scale the exclamation point's dot to match. Use Kivy's custom line renderer
so fractional widths do not fall back to platform-native one-pixel lines.
Give every item its own rounded,
44-pixel logical-height background enclosing both icon and value, while retaining
the existing header layout and touch areas. Action badges highlight on press.

Decision: make JACK load and xruns read-only badges. Opening the same explanatory
modal from both readings adds no distinct action and makes passive status look
interactive. Keep the labeled explanations, full errors, and recovery actions on
the connection badge; retain Save and pedalboard/options interactions unchanged.

## Routing usability assessment and proposed direction

The current board borrows the Quad Cortex's visual signal-chain concept, but its
editing workflow still exposes too much MODEP plumbing: raw graph paths,
output/input port lists, an intermediate connection menu before insertion, and
unconnected additions that require separate manual wiring. This is not yet a
faithful adaptation of the simpler device-placement workflow.

The official Quad Cortex 4.1.1 manual confirms that tapping an empty Grid slot
opens the device browser, tapping a device loads it, and input/output blocks let
users choose physical sources and destinations. Splitter/mixer blocks provide
explicit advanced routing. Its fixed four-by-eight grid and controlled device
catalog do not directly transfer to arbitrary MODEP plugins.

Direction proposed at assessment (implemented below): make insertion the primary "+" action;
use musician-facing input/output names and endpoint selection; connect ordinary
chains automatically only when their mapping is unambiguous; guide stereo,
instrument MIDI-in/audio-out, and other ambiguous cases with focused choices.
Move raw port-level wiring and destructive link operations into secondary
advanced controls. Preserve actual topology, live-edit safeguards, and explicit
errors rather than hide routing failures or invent connections.

The design goal is that the user chooses pedals and physical I/O, not JACK graph
semantics. Take responsibility for these UX decisions and document their rationale,
asking for input only where physical setup or genuinely ambiguous routing requires
it. The assessment initially did not change application behavior.

Reference: [Quad Cortex Grid and blocks](https://neuraldsp.com/manual/quad-cortex#Grid's-Layout).

## Pedal-first routing implemented

Decision: make "+" open the pedal browser directly and let Add pedal append
before a sole audio output. Multiple output paths require a position choice.
Read metadata before adding anything; canceling the browser, inspection, channel
setup, or confirmation leaves the graph unchanged. Correlate asynchronous
inspection responses with request tokens so stale results cannot advance a new
selection. Interrupted inspection requires a fresh Retry after reconnection.

Decision: separate ordinary insertion from explicit channel mapping. Automatically
connect only a single unambiguous matching input/output. For parallel connections,
let a single-input device replace one selected channel; multi-input devices get
per-connection input/output choices. Do not guess stereo ordering, merge different
sources into one input, or change unselected branches. A MIDI-input/audio-output
instrument starts a new path instead of falsely replacing an audio-through link.
Generators and input-only devices use the same typed setup where appropriate.

Decision: make physical endpoint blocks interactive and label standard audio
capture/playback ports Input 1/Output 1 rather than expose JACK's reversed graph
direction terminology. Select only compatible physical endpoints and update their
existing connections together. Show available physical I/O on an empty board
without drawing fictional wires. New-path choices use friendly device/port names;
preselect only sole hardware endpoints or an explicitly chosen endpoint.
Warn when adding a signal to an already-fed destination.

Decision: keep raw individual-port wiring, intentionally unconnected additions,
and destructive link operations under Advanced. Retain the topology-based board
and existing pedal/options editor rather than imitate a fixed Quad Cortex grid,
splitter/mixer DSP blocks, or capabilities MODEP does not provide.

Decision: validate typed mappings before graph mutation in both backends and
revalidate fresh metadata after real plugin addition. Build replacement links
before disconnecting originals. Compensate failures by restoring attempted
original disconnections, then remove replacements only when restoration succeeds.
Never remove a replacement connection that already existed before the edit.
Incomplete compensation latches a visible warning and blocks further real
routing edits until explicit Resync. These are control-state safeguards, not
atomic or independently verified physical JACK routing.

Decision: keep large touch controls and scrollable wizard/confirmation content
at small resolutions. Close routing dialogs when the pedalboard changes and check
board identity/readiness again before submission. Keep errors and recovery actions
explicit rather than silently treating incomplete mappings as unconnected additions.

Decision: remove routine SENT text from the header, effect tiles, and bypass
controls. Preserve requested-value tracking and the connection-details explanation;
normal unacknowledged commands are not an actionable warning. Save remains a
pedalboard-state indicator, not a claim that the DSP independently confirmed values.

Decision: malformed inspected metadata must produce a recoverable, logged
inspection error rather than terminate the network worker. Validate port/control
objects and their displayed names/properties/units before using them. Populate
the full mock catalog independently of which demo board was visited first,
without loading another board into the active UI.

Verification on macOS: 43 core/transport tests and 26 graphical tests passed,
including channel preservation, MIDI/audio paths, canceled/stale/interrupted
inspection, and successful/uncertain rollback. Graphical checks covered normal
and Retina density. Actual Kivy windows at 800x480 and 480x320 exercised the real
adapter against the local HTTP/WebSocket fixture, including insertion, physical
output selection, and reaching the stereo wizard's Continue button by scrolling.
The fixture is not a substitute for installed MODEP/Pi audio and touchscreen checks.

## Compact connection heading

Decision: put the selected route in the connection dialog title as
"Connection: Input 1 > Output 1", using a font-safe ASCII separator between the
friendly endpoint names. The initially chosen Unicode arrow displayed as a
missing-glyph placeholder, so do not depend on that glyph or add a font dependency
for this heading. Remove the separate three-line route label and its
95-pixel logical body row. Keep insertion/disconnection actions and metadata
recovery behavior unchanged.

Decision: make only the route after "Connection:" bold, keeping the prefix
regular. Enable markup on this dialog's native title label and escape endpoint
names before adding the bold span so names containing brackets or ampersands
remain literal. Other dialog headings are unchanged.

Decision: use the same compact bold-route heading for insertion confirmations,
for example "Insert pedal: Input 1 > Tape Echo > Amber Drive / Audio In".
Move the prospective signal path out of the body and retain the live-edit warning
there. Share title styling with Connection dialogs; keep route headings to one
line and use a middle ellipsis when long names do not fit, rather than leave a
separator on its own line.

## Explicit hardware endpoint changes

Decision: label endpoint selectors "Choose hardware source/destination" and
confirmations "Change hardware source/destination". State that only paths using
the selected endpoint move, keep the old/new hardware assignment in the compact
heading, and list every resulting path before confirmation. Preserve existing
pedals, other hardware assignments, mixed-output warnings, and live-edit
safeguards. Explain that moving an audio destination neither duplicates the
signal nor creates a stereo pair.

Decision: distinguish physical hardware channels from virtual pedal output ports.
Pisound's published specifications confirm two audio output channels (left/right)
through one stereo output jack. Do not impose that device's channel count on the
UI: enumerate every compatible hardware endpoint reported by MODEP. Other
interfaces require MODEP/JACK configuration before their channels can appear.
Reference: [Pisound specifications](https://blokas.io/pisound/docs/specs/).

## Stereo hardware destination implemented

Decision: treat MODEP's standard playback_1/playback_2 channels as the main stereo
destination when both are reported as hardware audio outputs. Offer Stereo (L+R)
first, followed by Mono left/right, from either channel's node. Keep actual
per-channel wires in the graph; do not invent a paired DSP block, missing ports,
or stereo pairings for arbitrary additional channels.

Decision: preserve existing left/right assignments when both channels are already
fed. For a mono feed on one side, Stereo copies it to both. If its pedal exposes
multiple audio outputs, require an explicit opposite-channel selection and retain
the already connected channel; do not guess LV2 output order or silently discard
a stereo signal. Selecting the same source explicitly remains a dual-mono option.

Decision: mono output modes keep the matching side when both are active, explicitly
disconnecting the opposite side without summing/downmixing. When only one side is
fed, move that mono signal to the requested channel. These modes affect the whole
standard output pair; confirmations list resulting paths and explain the scope.
Other hardware outputs stay available as selected-channel-only destinations.

Decision: new-path setup defaults to Stereo for the recognized pair and expands
mono output fan-out into typed connections. Multi-output pedals require explicit
left/right channel choices. Input mappings and DSP settings are not changed by
choosing an output mode. Existing loaded boards retain their routing until the
user confirms an edit.

Decision: include the expected hardware-output scope in queued rewires, rejecting
new, removed, or changed partner-channel feeds before real HTTP writes. Reuse
existing compensated routing rather than add another transport or a non-atomic
shortcut. Already-current modes are disabled; no-op mock rewires do not mark the
board unsaved. The mock now reports both output channels while keeping its loaded
mono demos unchanged so the new mode can be tried offline.

Validation: 50 core/transport tests and 33 normal-density graphical tests passed.
Five focused stereo flows also passed at Retina density. Native windows at
800x480 and 480x320 exercised Stereo -> Mono right through the real adapter against
the local HTTP/WebSocket fixture, including reachable scrolled controls, compact
confirmation headings, and preservation of upstream connections. This verifies
the controller workflow, not physical Pisound audio or on-device touch behavior.

## Hardware output choices when adding a pedal

Decision: Add pedal offers the same Stereo (L+R), Mono left, and Mono right
language as the hardware destination selector, even when the board currently
feeds only one channel.
Keep additional hardware outputs and new-path setup available.

Decision: insertion changes only paths on the selected outputs. Other outputs
remain wired as before; adding an effect on one side is not a global change of
the board's output mode. If the selected side is unused, start a new path there,
preselecting the existing mono feed when it is unambiguous.

Decision: a shared mono feed can pass through one mono pedal and fan out to both
hardware channels, creating the missing opposite route where needed. Preserve
separate stereo signals through explicit pedal input/output mappings. Reject
insertion through one pedal input when it would implicitly combine distinct
sources, instead of guessing or quietly dropping a channel.

Decision: reuse typed PluginWiring and the existing compensated add operation.
Replace only actual connections, never a fictional wire for an unused output.
Keep the compact, bold route heading for unambiguous insertions and require
confirmation before modifying the board. Distinguish pedal output channels
from hardware destinations in the channel-selection labels.

Validation: 50 core/transport tests and 38 normal-density graphical tests passed.
Six focused Add pedal flows passed at Retina density. Native mock windows at
800x480 and 480x320 exercised the destination menu and confirmed insertion to both
outputs, including the previously unused right channel. Existing upstream paths
were preserved. Physical Pisound audio and on-device touch remain unverified.

Decision: remove the introductory paragraph beneath "Where should the pedal go?"
The Stereo (L+R), Mono left, and Mono right choices stand on their own; keep the
destination menu focused on actions without changing its routing behavior.

## Modal dismissal in the header

Decision: replace all modal footer Cancel/Close buttons with a 44dp X badge at
the upper right, inline with the title. Use a shared TouchPopup that replaces
the native title row with a horizontal layout; the button reserves its own
space rather than overlaying the title, scrolling content, or action buttons.

Decision: draw the X using the existing thin-stroke icon renderer, avoiding
font-dependent glyphs. Keep titles on one line with center shortening and retain
escaped, bold route text. Leave Confirm, Connect, Save, and recovery actions in
the content area; do not retain an empty footer on informational dialogs.

Decision: the X uses the existing popup dismissal mechanism. Closing does not
submit an edit or save, canceled inspection results remain ignored, and catalog,
board-selector, and routing-popup dismissal handlers continue to run. Existing
outside-touch and keyboard dismissal behavior is unchanged.

Implementation detail: create a dedicated title label rather than reparenting
the native label with its texture-driven height binding. Center drawn icons
from current x/y/width/height in geometry callbacks; cached center aliases can
lag a resize and leave the X and its badge offset from the touch target.

Validation: all 40 graphical tests passed at normal and Retina densities.
Native mock windows exercised seven modal types at 800x480 and 480x320, checking
header separation, a visibly rendered X at the touch-target center, dismissal
cleanup, and absence of routing/save side effects. Syntax compilation passed.

## Guided mono-pedal insertion on stereo outputs

Decision: replace the mono-input/separate-source dead end with an explicit
choice of placement or stereo handling. For a common upstream effect such as
Echomatica, offer insertion on its input path while preserving its existing
stereo outputs. If several audio input paths exist, ask which one to change;
never guess or process only one side while implying both were changed. If no
common upstream effect/input exists, explain why the before-effect shortcut is
unavailable and point to the path's + control.

Decision: offer two mono instances when exactly one path feeds each output.
Wire one per channel and explain their independent controls and additional DSP
load. Do not silently link parameters, invent a stereo plugin, or fan one
channel out over an existing separate channel. More complex multi-branch cases
retain an explicit explanation and Advanced routing instead of guessing pairs.

Decision: also offer an explicitly confirmed sum into one mono pedal and fan its
output to both hardware channels. MODEP/JACK mixes multiple connections at the
audio input; this is a unity-gain sum, not a normalized downmix. Warn that stereo
separation is lost and correlated signals can rise about 6 dB, clip, or cancel
with phase differences. No automatic gain adjustment or extra DSP plugin is
introduced. Ordinary insertion still rejects implicit mixing; the allowance is
audio-only and carried explicitly by the confirmed command.

Decision: execute the two-instance edit as one worker-owned, compensated group,
not two independent queued commands. Validate every mapping and the expected
output scope first, create/connect both replacements before removing originals,
and restore all attempted original disconnections before deleting new instances
on failure. If restoration/cleanup cannot be confirmed, retain the existing
latched warning and require Resync. Routing is still not atomic or gapless.
The mock likewise validates all grouped mappings before changing its state.

The live board at patchbox.local was inspected read-only during the preceding
investigation. Development and validation of these options do not modify it.

Validation: 58 core/transport tests and 45 graphical tests passed, including
group preflight, rejected/lost second additions, metadata mismatches, failed
restoration, explicit mixing, stale output scopes, and input-path selection.
The local HTTP/WebSocket fixture exercised dual-instance insertion followed by
explicit mono summing. Five focused UI cases also passed at Retina density.
Native mock windows with an Echomatica-like stereo graph exercised all three
choices and their confirmations at 800x480 and 480x320, including scrolling to
each action and checking resulting connections. Syntax compilation passed.
These checks do not verify physical Pi audio or measured summing levels.

## Left/right labels on graph output nodes

Decision: label the recognized main hardware stereo pair "Output 1 (Left)" and
"Output 2 (Right)" in the graph, retaining channel numbers and the AUDIO type
line. This matches the destination choices without changing routing. Only use
left/right when both standard playback ports form the recognized audio pair;
do not infer stereo roles for additional or unpaired outputs or pedal ports.

## Explicit signal type when wiring an unconnected synth

Investigation: read-only metadata and a snapshot from patchbox.local confirmed
Dexed exposes MIDI Input plus Audio Output, and MODEP reports All MIDI In as
/graph/midi_merger_out. Neither port was missing. The wiring dialog preselected
the selected pedal's audio output and then filtered all destinations to audio,
making the MIDI input appear unavailable.

Decision: add an explicit Audio/MIDI/CV selector for reported signal kinds.
Use MIDI by default for a selected device with MIDI input and no audio input;
keep ordinary audio effects on Audio. Filter both source and destination by
type and reset destinations when the type/source changes. Never connect MIDI
to audio or treat MIDI channel numbers as graph ports.

Decision: preselect the selected device's source or destination only when
unambiguous. For incoming connections, preselect a sole matching hardware
source, such as All MIDI In. Use friendly device/port names with raw paths only
to distinguish duplicates. Explain that MIDI triggers the synth and its audio
output needs a separate connection. If MODEP exposes no matching source, say
so and ask the user to connect/configure a device and reopen wiring.

Decision: put the expanded form in a ScrollView while keeping Connect fixed
below it and the X in the header. Require the existing confirmation, validate
connection types and board/readiness again, and track the popup for normal
routing-dismissal cleanup. Do not invent hardware ports or change live routing
during investigation.

Validation: five focused wiring/modal regressions passed at normal and Retina
densities, covering unconnected synth defaults, MIDI/audio switching, missing
MIDI sources, ordinary effect defaults, and dismissal. Native mock windows with
Dexed-like MIDI/audio symbols exercised confirmed MIDI input and separate audio
output wiring at 800x480 and 480x320, including reachable scrolled selectors.
Validation errors scroll into view. Syntax compilation passed. The Pi was
read-only throughout; physical MIDI/audio operation remains unverified.
