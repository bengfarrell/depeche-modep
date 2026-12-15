"""Deterministic, silent pedalboards for offline UI development."""

from copy import deepcopy
from typing import Dict, Optional, Tuple
from uuid import uuid4

from .backend import AddPlugin, Listener, Publisher
from .model import InstalledPlugin, Parameter, Pedalboard, Plugin, PluginPreset, PluginWiring, Port, State
from .routing import connection_ports, new_plugin_position, plugin_connections, rewire_connections


SYNTH_PRESETS = (
    (PluginPreset("urn:mock:synth:keys", "Neon Keys"),
     {"wave": 0, "cutoff": 3200, "resonance": 0.2, "attack": 0.01}),
    (PluginPreset("urn:mock:synth:pad", "Glass Pad"),
     {"wave": 3, "cutoff": 1800, "resonance": 0.4, "attack": 0.8}),
    (PluginPreset("urn:mock:synth:lead", "Pulse Lead"),
     {"wave": 2, "cutoff": 6400, "resonance": 0.6, "attack": 0.005}),
)


class MockBackend(Publisher):
    def __init__(self, listener: Listener):
        super().__init__(State("MOCK"), listener)
        self.state.boards = [
            Pedalboard("mock:guitar", "01  Midnight Guitar"),
            Pedalboard("mock:synth", "02  Neon Synth"),
            Pedalboard("mock:voice", "03  Velvet Voice"),
        ]
        self._templates: Dict[str, Plugin] = {}
        self._saved: Dict[str, State] = {}
        self._catalog_complete = False

    def start(self) -> None:
        self.load_board(self.state.bundle or "mock:guitar")

    def stop(self) -> None:
        self.state.connected = False

    def reconnect(self) -> None:
        self.state.connected = True
        self.state.resync_required = False
        self.state.error = ""
        self.state.status = "Offline demo - no audio"
        self.publish()

    def simulate_disconnect(self) -> None:
        self.state.connected = False
        self.state.status = "Disconnected"
        self.state.error = "Simulated connection loss. Tap Retry to restore the demo."
        self.publish()

    def load_board(self, bundle: str) -> None:
        board = next((board for board in self.state.boards if board.bundle == bundle), None)
        if board is None:
            self.state.error = f"Unknown mock pedalboard: {bundle}"
            self.publish()
            return
        self.state.connected = True
        self.state.loading = True
        self.state.status = "Loading pedalboard"
        self.state.error = ""
        self.publish()
        if bundle in self._saved:
            saved = self._saved[bundle]
            self.state.plugins = deepcopy(saved.plugins)
            self.state.connections = list(saved.connections)
            self.state.hardware_ports = dict(saved.hardware_ports)
            self._loaded(board)
            return
        tone = Parameter("tone", "Tone", 0, 1, 0.55)
        mix = Parameter("mix", "Mix", 0, 100, 28, "%")
        presets = {
            "mock:guitar": [
                ("drive", "Amber Drive", "Distortion", [
                    Parameter("gain", "Gain", 0, 24, 8, "dB"), tone,
                    Parameter("level", "Level", -24, 6, -3, "dB"),
                ]),
                ("chorus", "Glass Chorus", "Modulator", [
                    Parameter("rate", "Rate", 0.1, 8, 1.2, "Hz", logarithmic=True),
                    Parameter("depth", "Depth", 0, 100, 40, "%"), mix,
                ]),
                ("delay", "Tape Echo", "Delay", [
                    Parameter("time", "Time", 20, 2000, 420, "ms", integer=True,
                              logarithmic=True),
                    Parameter("feedback", "Feedback", 0, 95, 35, "%"), mix,
                    Parameter("mode", "Mode", 0, 2, 0, integer=True,
                              choices=((0, "Clean"), (1, "Tape"), (2, "Lo-fi"))),
                    tone,
                    Parameter("wow", "Wow & Flutter", 0, 100, 12, "%"),
                ]),
                ("reverb", "Night Hall", "Reverb", [
                    Parameter("decay", "Decay", 0.2, 12, 3.5, "s", logarithmic=True),
                    tone, mix,
                    Parameter("freeze", "Freeze", 0, 1, 0, toggled=True),
                ]),
            ],
            "mock:synth": [
                ("synth", "Neon Oscillator", "Generator", [
                    Parameter("wave", "Waveform", 0, 3, 1, integer=True,
                              choices=((0, "Sine"), (1, "Saw"), (2, "Square"), (3, "Triangle"))),
                    Parameter("cutoff", "Cutoff", 20, 20000, 2400, "Hz", logarithmic=True),
                    Parameter("resonance", "Resonance", 0, 1, 0.3),
                    Parameter("attack", "Attack", 0.001, 4, 0.02, "s", logarithmic=True),
                ]),
                ("delay", "Stereo Echo", "Delay", [
                    Parameter("time", "Time", 20, 2000, 320, "ms", integer=True), mix,
                ]),
                ("reverb", "Orbit Space", "Reverb", [
                    Parameter("decay", "Decay", 0.2, 12, 5, "s"), mix,
                ]),
            ],
            "mock:voice": [
                ("compressor", "Vocal Level", "Dynamics", [
                    Parameter("threshold", "Threshold", -60, 0, -18, "dB"),
                    Parameter("ratio", "Ratio", 1, 20, 4),
                    Parameter("attack", "Attack", 1, 200, 15, "ms"),
                ]),
                ("eq", "Presence EQ", "Filter", [
                    Parameter("frequency", "Frequency", 80, 16000, 3000, "Hz",
                              logarithmic=True),
                    Parameter("gain", "Gain", -18, 18, 2, "dB"),
                ]),
                ("reverb", "Vocal Room", "Reverb", [
                    Parameter("decay", "Decay", 0.2, 12, 1.8, "s"), mix,
                ]),
            ],
        }
        self.state.plugins.clear()
        self.state.connections.clear()
        previous = "/graph/capture_1"
        for index, (key, name, category, parameters) in enumerate(presets[bundle]):
            instance = f"/graph/{key}"
            self.state.plugins[instance] = Plugin(
                instance, f"urn:mock:{key}", name, category, x=index * 200,
                parameters={parameter.symbol: parameter for parameter in parameters},
                values={parameter.symbol: parameter.default for parameter in parameters},
                metadata_loaded=True,
                ports=(
                    Port(instance + ("/midi" if key == "synth" else "/in"),
                         "MIDI In" if key == "synth" else "Audio In",
                         "midi" if key == "synth" else "audio", True),
                    Port(instance + "/out", "Audio Out", "audio", False),
                ),
            )
            if key == "synth":
                self.state.plugins[instance].presets = tuple(preset for preset, _ in SYNTH_PRESETS)
            self._templates[f"urn:mock:{key}"] = deepcopy(self.state.plugins[instance])
            self.state.connections.append((previous, instance + "/in"))
            previous = instance + "/out"
        self.state.connections.append((previous, "/graph/playback_1"))
        if bundle == "mock:synth":
            self.state.connections[0] = ("/graph/midi_in", "/graph/synth/midi")
        input_path = "/graph/midi_in" if bundle == "mock:synth" else "/graph/capture_1"
        self.state.hardware_ports = {
            input_path: Port(input_path, "MIDI In" if bundle == "mock:synth" else "Audio In",
                             "midi" if bundle == "mock:synth" else "audio", False),
            "/graph/playback_1": Port("/graph/playback_1", "Audio Out", "audio", True),
            "/graph/playback_2": Port("/graph/playback_2", "Audio Out", "audio", True),
        }
        self._loaded(board)

    def _loaded(self, board: Pedalboard) -> None:
        self.state.bundle, self.state.title = board.bundle, board.title
        self.state.loading = False
        self.state.modified = False
        self.state.resync_required = False
        self.state.status = "Offline demo - no audio"
        self.publish()

    def set_parameter(self, instance: str, symbol: str, value: float) -> None:
        if not self.state.ready:
            self.state.error = "Cannot change controls while disconnected or loading"
            self.publish()
            return
        try:
            plugin = self.state.plugins[instance]
            if symbol == ":bypass":
                if value not in (0, 1):
                    raise ValueError("Bypass must be 0 or 1")
                plugin.bypassed = bool(value)
            else:
                plugin.values[symbol] = plugin.parameters[symbol].clamp(value)
            self.state.modified = True
        except (KeyError, ValueError) as error:
            self.state.error = f"Invalid mock control: {error}"
        self.publish()

    def refresh_catalog(self) -> None:
        if not self._catalog_complete:
            preview = MockBackend(lambda _: None)
            for board in self.state.boards:
                if board.bundle.startswith("mock:") and board.bundle in (
                    "mock:guitar", "mock:synth", "mock:voice",
                ):
                    preview.load_board(board.bundle)
                    for uri, plugin in preview._templates.items():
                        self._templates.setdefault(uri, deepcopy(plugin))
            self._catalog_complete = True
        self.state.catalog = [
            InstalledPlugin(plugin.uri, plugin.name, plugin.category)
            for plugin in self._templates.values()
        ]
        self.publish()

    def load_preset(self, instance: str, uri: str) -> None:
        if not self.state.ready or self.state.resync_required:
            self.state.error = "Cannot load a preset while disconnected, loading, or awaiting resync"
            self.publish()
            return
        try:
            plugin = self.state.plugins[instance]
            if not any(preset.uri == uri for preset in plugin.presets):
                raise ValueError("The selected preset is not available for this pedal")
            values = next((values for preset, values in SYNTH_PRESETS if preset.uri == uri), None)
            if values is None:
                raise ValueError("No demo data is available for this preset")
            plugin.values.update({
                symbol: plugin.parameters[symbol].clamp(value) for symbol, value in values.items()
            })
            plugin.preset = uri
            self.state.modified = True
            self.state.error = ""
        except (KeyError, ValueError) as error:
            self.state.error = f"Cannot load mock preset: {error}"
        self.publish()

    def inspect_plugin(self, uri: str) -> str:
        request = uuid4().hex
        self.state.plugin_info_request = request
        self.state.plugin_info_uri = uri
        self.state.plugin_info_loading = False
        self.state.plugin_info_error = ""
        try:
            self.state.plugin_info = deepcopy(self._templates[uri])
        except KeyError:
            self.state.plugin_info = None
            self.state.plugin_info_error = "The selected pedal is no longer installed"
        self.publish()
        return request

    def add_plugin(self, uri: str, edge: Optional[Tuple[str, str]] = None,
                   wiring: Optional[Tuple[PluginWiring, ...]] = None) -> None:
        self.add_plugins((AddPlugin(uri, edge, wiring),))

    def add_plugins(self, pedals: Tuple[AddPlugin, ...], *, outputs: Tuple[str, ...] = (),
                    expected: Tuple[Tuple[str, str], ...] = ()) -> None:
        try:
            if not self.state.ready:
                raise ValueError("Cannot add pedals while disconnected or loading")
            if not pedals:
                raise ValueError("Choose at least one pedal to add")
            if outputs:
                rewire_connections(self.state, expected, expected, outputs=outputs)
            planned, links, originals = [], [], set()
            for edit in pedals:
                plugin = deepcopy(self._templates[edit.uri])
                plugin.instance = "/graph/pedal_" + uuid4().hex[:10]
                plugin.ports = tuple(Port(
                    plugin.instance + "/" + port.path.rsplit("/", 1)[-1],
                    port.name, port.kind, port.incoming,
                ) for port in plugin.ports)
                plugin.sent.clear()
                plugin.x, plugin.y = new_plugin_position(self.state, edit.edge)
                added, removed = plugin_connections(self.state, plugin, edit.edge, edit.wiring,
                                                    mix_audio=edit.mix_audio)
                if originals.intersection(removed):
                    raise ValueError("Map each selected connection only once")
                originals.update(removed)
                links.extend(added)
                planned.append(plugin)
            for original in originals:
                self.state.connections.remove(original)
            self.state.connections.extend(links)
            self.state.plugins.update((plugin.instance, plugin) for plugin in planned)
            self.state.modified = True
            self.state.error = ""
        except (ValueError, KeyError) as error:
            self.state.error = f"Cannot add pedal: {error}"
        self.publish()

    def rewire_ports(self, remove: Tuple[Tuple[str, str], ...],
                     add: Tuple[Tuple[str, str], ...],
                     *, outputs: Optional[Tuple[str, ...]] = None) -> None:
        try:
            if not self.state.ready:
                raise ValueError("Cannot change endpoints while disconnected or loading")
            added, removed = rewire_connections(self.state, remove, add, outputs=outputs)
            self.state.connections = [edge for edge in self.state.connections if edge not in removed]
            self.state.connections.extend(added)
            self.state.modified = self.state.modified or bool(added or removed)
            self.state.error = ""
        except ValueError as error:
            self.state.error = f"Cannot change endpoint: {error}"
        self.publish()

    def connect_ports(self, source: str, target: str, disconnect: bool = False) -> None:
        try:
            if not self.state.ready:
                raise ValueError("Cannot edit routing while disconnected or loading")
            connection_ports(self.state, source, target)
            edge = (source, target)
            if disconnect:
                self.state.connections.remove(edge)
            elif edge not in self.state.connections:
                self.state.connections.append(edge)
            self.state.modified = True
            self.state.error = ""
        except (ValueError, KeyError) as error:
            self.state.error = f"Cannot edit connection: {error}"
        self.publish()

    def remove_plugin(self, instance: str) -> None:
        if not self.state.ready or instance not in self.state.plugins:
            self.state.error = "Cannot remove this pedal while unavailable"
        else:
            del self.state.plugins[instance]
            self.state.connections = [
                edge for edge in self.state.connections
                if not any(port.startswith(instance + "/") for port in edge)
            ]
            self.state.modified = True
            self.state.error = ""
        self.publish()

    def save_board(self, title: str, as_new: bool) -> None:
        if not self.state.ready or not title.strip():
            self.state.error = "Connect and enter a pedalboard name before saving"
        else:
            bundle = "mock:saved_" + uuid4().hex[:10] if as_new else self.state.bundle
            board = Pedalboard(bundle, title.strip())
            self.state.boards = [item for item in self.state.boards if item.bundle != bundle] + [board]
            self.state.bundle, self.state.title = bundle, board.title
            self.state.modified = False
            self._saved[bundle] = deepcopy(self.state)
            self.state.error = ""
        self.publish()
