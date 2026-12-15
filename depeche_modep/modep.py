"""A single worker owns MODEP I/O and state; only snapshots cross into the UI."""

import json
import logging
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Optional, Tuple
from urllib.error import URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import websocket

from .backend import AddPlugin, AddPlugins, ConnectPorts, Edit, Listener, LoadPreset, Publisher, RemovePlugin, RewirePorts, SaveBoard
from .model import InstalledPlugin, Pedalboard, Plugin, PluginWiring, State
from .protocol import ProtocolError, apply_message, apply_metadata
from .routing import connection_ports, new_plugin_position, plugin_connections, rewire_connections


LOG = logging.getLogger(__name__)
NETWORK_ERRORS = (OSError, URLError, websocket.WebSocketException)
DATA_ERRORS = (ValueError, KeyError, TypeError)


def server_urls(url: str) -> Tuple[str, str]:
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.query or parts.fragment or parts.username or parts.password):
        raise ValueError("Use an HTTP(S) MODEP base URL without credentials, query, or fragment")
    # Accessing port also validates malformed port numbers.
    _ = parts.port
    base = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/", "", ""))
    socket = urlunsplit((
        "wss" if parts.scheme == "https" else "ws",
        parts.netloc, parts.path.rstrip("/") + "/websocket", "", "",
    ))
    return base, socket


class ModepBackend(Publisher):
    def __init__(self, url: str, listener: Listener):
        self.base_url, self.socket_url = server_urls(url)
        super().__init__(State("MODEP"), listener)
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._lock = threading.Lock()
        self._parameters: Dict[Tuple[str, str], float] = {}
        self._load: Optional[str] = None
        self._thread: Optional[threading.Thread] = None
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._socket: Optional[websocket.WebSocket] = None
        self._edits: Deque[Edit] = deque()
        self._browse = False
        self._edit_warning = ""
        self._inspect: Optional[Tuple[str, str]] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="modep-client", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._restart.set()
        if self._thread is not None:
            self._thread.join(timeout=0.2)

    def reconnect(self) -> None:
        with self._lock:
            self._edit_warning = ""
        self._restart.set()

    def load_board(self, bundle: str) -> None:
        with self._lock:
            self._parameters.clear()
            self._edits.clear()
            self._load = bundle

    def set_parameter(self, instance: str, symbol: str, value: float) -> None:
        with self._lock:
            # A bounded latest-value buffer coalesces continuous touch gestures.
            self._parameters[instance, symbol] = value

    def _discard_commands(self) -> None:
        with self._lock:
            self._parameters.clear()
            self._load = None
            self._edits.clear()
            self._browse = False
            self._inspect = None
        self.state.plugin_info_loading = False

    def refresh_catalog(self) -> None:
        with self._lock:
            self._browse = True

    def _queue_edit(self, edit: Edit) -> None:
        with self._lock:
            self._edits.append(edit)

    def inspect_plugin(self, uri: str) -> str:
        request = uuid4().hex
        with self._lock:
            self._inspect = (request, uri)
        return request

    def add_plugin(self, uri: str, edge: Optional[Tuple[str, str]] = None,
                   wiring: Optional[Tuple[PluginWiring, ...]] = None) -> None:
        self._queue_edit(AddPlugin(uri, edge, wiring))

    def add_plugins(self, pedals: Tuple[AddPlugin, ...], *, outputs: Tuple[str, ...],
                    expected: Tuple[Tuple[str, str], ...]) -> None:
        self._queue_edit(AddPlugins(tuple(pedals), tuple(outputs), tuple(expected)))

    def connect_ports(self, source: str, target: str, disconnect: bool = False) -> None:
        self._queue_edit(ConnectPorts(source, target, disconnect))

    def rewire_ports(self, remove: Tuple[Tuple[str, str], ...],
                     add: Tuple[Tuple[str, str], ...],
                     *, outputs: Optional[Tuple[str, ...]] = None) -> None:
        self._queue_edit(RewirePorts(tuple(remove), tuple(add), outputs))

    def remove_plugin(self, instance: str) -> None:
        self._queue_edit(RemovePlugin(instance))

    def save_board(self, title: str, as_new: bool) -> None:
        self._queue_edit(SaveBoard(title, as_new))

    def load_preset(self, instance: str, uri: str) -> None:
        self._queue_edit(LoadPreset(instance, uri))

    def _set_error(self, message: str) -> None:
        if self._edit_warning:
            self.state.resync_required = True
        self.state.error = (
            self._edit_warning + "\n" + message
            if self._edit_warning and self._edit_warning not in message else message
        )

    def _http(
        self, route: str, data: Optional[Dict[str, str]] = None, *, expect_json: bool = True,
    ) -> Any:
        body = urlencode(data).encode("utf-8") if data is not None else None
        request = Request(self.base_url + route, data=body)
        with urlopen(request, timeout=5) as response:
            description = (
                f"{request.get_method()} {request.full_url} "
                f"(HTTP {response.status}; Content-Type "
                f"{response.headers.get('Content-Type', 'unspecified')})"
            )
            try:
                text = response.read().decode("utf-8")
            except UnicodeDecodeError as error:
                raise ProtocolError(f"{description} returned non-UTF-8 data") from error
            if not expect_json:
                return text
            try:
                return json.loads(text)
            except json.JSONDecodeError as error:
                kind = "an empty response" if not text.strip() else "non-JSON data"
                raise ProtocolError(
                    f"{description} returned {kind}; expected JSON. "
                    "Check the MODEP server URL/port and installed version."
                ) from error

    def _read_boards(self) -> None:
        raw = self._http("pedalboard/list")
        if not isinstance(raw, list):
            raise ProtocolError("MODEP pedalboard list must be an array")
        self.state.boards = [
            Pedalboard(item["bundle"], item["title"], bool(item.get("broken", False)))
            for item in raw
        ]

    def _read_current(self) -> None:
        # Blokas sends this string verbatim; some versions JSON-encode it.
        bundle = self._http("pedalboard/current", expect_json=False).strip()
        if bundle.startswith('"'):
            try:
                bundle = json.loads(bundle)
            except json.JSONDecodeError as error:
                raise ProtocolError(
                    f"GET {self.base_url}pedalboard/current returned an invalid JSON string"
                ) from error
        if (not isinstance(bundle, str)
                or (bundle and (not bundle.startswith("/") or any(
                    character in bundle for character in ("\r", "\n", "\0")
                )))):
            raise ProtocolError(
                f"GET {self.base_url}pedalboard/current expected an absolute bundle path "
                "or an empty string. Check the MODEP server URL/port and installed version."
            )
        self.state.bundle = bundle
        board = next((board for board in self.state.boards if board.bundle == bundle), None)
        self.state.title = board.title if board else "Current pedalboard"

    def _run(self) -> None:
        delay = 1.0
        while not self._stop.is_set():
            self._restart.clear()
            self._discard_commands()
            self.state.connected = False
            self.state.cpu = None
            self.state.xruns = None
            self.state.loading = True
            self.state.status = "Connecting"
            self.publish()
            try:
                self._metadata.clear()
                self._read_boards()
                self._socket = websocket.create_connection(
                    self.socket_url, timeout=5, enable_multithread=True,
                    # Match native clients rather than sending a foreign browser Origin.
                    suppress_origin=True,
                )
                self._socket.settimeout(0.05)
                self.state.connected = True
                self.state.resync_required = bool(self._edit_warning)
                self.state.error = self._edit_warning
                self.state.status = "Synchronizing"
                self._discard_commands()
                self.publish()
                self._connected_loop()
                delay = 1.0
            except NETWORK_ERRORS + DATA_ERRORS as error:
                if not self._stop.is_set():
                    LOG.warning("MODEP connection failed: %s", error)
                    self._set_error(f"MODEP connection failed: {error}")
            finally:
                if self._socket is not None:
                    try:
                        self._socket.close(timeout=0.1)
                    except NETWORK_ERRORS as error:
                        LOG.warning("Closing MODEP connection failed: %s", error)
                    self._socket = None
                self._discard_commands()
                self.state.connected = False
                self.state.loading = False
                self.state.status = "Disconnected - retrying"
                self.publish()
            if self._stop.is_set():
                break
            if not self._restart.is_set():
                self._restart.wait(delay)
                delay = min(delay * 2, 10.0)

    def _send(self, message: str) -> None:
        if self._socket is None:
            raise ConnectionError("MODEP socket is not connected")
        self._socket.send(message)

    def _connected_loop(self) -> None:
        loading_since: Optional[float] = time.monotonic()
        last_receive = time.monotonic()
        last_probe = last_receive
        while not self._stop.is_set() and not self._restart.is_set():
            if self._socket is None:
                raise ConnectionError("MODEP socket is not connected")
            self._commands()
            try:
                opcode, payload = self._socket.recv_data(control_frame=True)
                last_receive = time.monotonic()
                if opcode == websocket.ABNF.OPCODE_CLOSE:
                    raise ConnectionError("MODEP closed the connection")
                if opcode not in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_PING,
                                  websocket.ABNF.OPCODE_PONG):
                    raise ProtocolError("Expected a text MODEP message")
                message = payload.decode("utf-8") if opcode == websocket.ABNF.OPCODE_TEXT else None
            except websocket.WebSocketTimeoutException:
                message = None
            if message is not None:
                command = message.partition(" ")[0]
                if command == "loading_start":
                    self._discard_commands()
                    loading_since = time.monotonic()
                    self.state.error = self._edit_warning
                instance = apply_message(self.state, message, self._send)
                if instance is not None:
                    self._load_metadata(instance)
                if command == "loading_end":
                    loading_since = None
                    self.state.resync_required = bool(self._edit_warning) or any(
                        not plugin.metadata_loaded for plugin in self.state.plugins.values()
                    )
                    self._read_current()
                self.publish()
            now = time.monotonic()
            if loading_since is None and self.state.loading:
                loading_since = now
            if loading_since is not None and now - loading_since > 30:
                raise TimeoutError("MODEP did not finish synchronizing/loading within 30 seconds")
            if now - last_probe > 5:
                self._socket.ping()
                last_probe = now
            if now - last_receive > 20:
                raise TimeoutError("No MODEP messages or heartbeat responses for 20 seconds")

    def _load_metadata(self, instance: str) -> None:
        plugin = self.state.plugins[instance]
        try:
            if plugin.uri not in self._metadata:
                metadata = self._http("effect/get?" + urlencode({"uri": plugin.uri}))
                if not isinstance(metadata, dict):
                    raise ProtocolError("Invalid plugin metadata response; expected an object")
                self._metadata[plugin.uri] = metadata
            apply_metadata(plugin, self._metadata[plugin.uri])
        except NETWORK_ERRORS + DATA_ERRORS as error:
            LOG.warning("Cannot read plugin metadata for %s: %s", instance, error)
            self.state.resync_required = True
            self._set_error(f"Cannot read controls for {plugin.name}: {error}. Tap Resync.")

    def _commands(self) -> None:
        with self._lock:
            load, parameters = self._load, self._parameters
            self._load, self._parameters = None, {}
            browse, self._browse = self._browse, False
            inspect, self._inspect = self._inspect, None
            edit = self._edits.popleft() if self._edits else None
            if edit is not None and parameters and load is None:
                self._edits.appendleft(edit)
                edit = None
        if browse:
            self.state.catalog_loading = True
            self.publish()
            try:
                raw = self._http("effect/list")
                if not isinstance(raw, list):
                    raise ProtocolError("Installed plugin list must be an array")
                self.state.catalog = [
                    InstalledPlugin(item["uri"], item.get("label") or item["name"],
                                    (item.get("category") or ["Effect"])[0])
                    for item in raw
                ]
                self.state.error = self._edit_warning
            except NETWORK_ERRORS + DATA_ERRORS as error:
                LOG.warning("Cannot browse installed plugins: %s", error)
                self._set_error(f"Cannot browse installed plugins: {error}")
            finally:
                self.state.catalog_loading = False
                self.publish()
        if inspect is not None:
            request, uri = inspect
            self.state.plugin_info_request = request
            self.state.plugin_info_uri = uri
            self.state.plugin_info = None
            self.state.plugin_info_loading = True
            self.state.plugin_info_error = ""
            self.publish()
            try:
                metadata = self._http("effect/get?" + urlencode({"uri": uri}))
                if not isinstance(metadata, dict):
                    raise ProtocolError("Invalid plugin metadata response; expected an object")
                plugin = Plugin("/graph/preview", uri, uri)
                apply_metadata(plugin, metadata)
                self.state.plugin_info = plugin
            except NETWORK_ERRORS + DATA_ERRORS as error:
                LOG.warning("Cannot inspect pedal %s: %s", uri, error)
                self.state.plugin_info_error = f"Cannot read pedal information: {error}"
            finally:
                self.state.plugin_info_loading = False
                self.publish()
        if load is None and not parameters and edit is None:
            return
        if not self.state.ready:
            self.state.error = "Controls unavailable while MODEP is disconnected or loading"
            self.publish()
            return
        if edit is not None and load is None:
            if self._edit_warning:
                self.state.error = self._edit_warning
                self.publish()
                return
            self.state.editing = True
            self.state.error = ""
            self.publish()
            try:
                self._execute_edit(edit)
            except NETWORK_ERRORS + DATA_ERRORS as error:
                LOG.warning("Pedalboard edit failed: %s", error)
                self._set_error(f"Pedalboard edit failed: {error}")
                if isinstance(error, NETWORK_ERRORS):
                    self._restart.set()
            finally:
                self.state.editing = False
                self.publish()
            return
        if load is not None:
            board = next((board for board in self.state.boards if board.bundle == load), None)
            if board is None or board.broken:
                self.state.error = "Cannot load an unknown or broken pedalboard"
                self.publish()
                return
            self.state.loading = True
            self.state.status = "Loading pedalboard"
            self.state.error = ""
            self.publish()
            response = self._http("pedalboard/load_bundle/", {"bundlepath": load, "isDefault": "0"})
            if not isinstance(response, dict) or response.get("ok") is not True:
                raise ProtocolError(f"MODEP rejected loading {board.title}")
            return
        for (instance, symbol), value in parameters.items():
            try:
                plugin = self.state.plugins[instance]
                if symbol == ":bypass":
                    if value not in (0, 1):
                        raise ValueError("Bypass must be 0 or 1")
                else:
                    value = plugin.parameters[symbol].clamp(value)
            except DATA_ERRORS as error:
                self.state.error = f"Invalid control {instance}/{symbol}: {error}"
                self.publish()
                continue
            self._send(f"param_set {instance}/{symbol} {value:.9g}")
            plugin.sent[symbol] = value
            self.state.modified = True
        self.publish()

    def _execute_edit(self, edit: Edit) -> None:
        if isinstance(edit, AddPlugin):
            self._add_plugin(edit)
        elif isinstance(edit, AddPlugins):
            rewire_connections(self.state, edit.expected, edit.expected, outputs=edit.outputs)
            self._add_plugins(edit.pedals)
        elif isinstance(edit, ConnectPorts):
            connection_ports(self.state, edit.source, edit.target)
            if edit.disconnect and (edit.source, edit.target) not in self.state.connections:
                raise ValueError("The selected connection no longer exists")
            self._connection(edit.source, edit.target, edit.disconnect)
        elif isinstance(edit, RewirePorts):
            added, removed = rewire_connections(self.state, edit.remove, edit.add, outputs=edit.outputs)
            self._rewire(added, removed)
        elif isinstance(edit, RemovePlugin):
            if edit.instance not in self.state.plugins:
                raise ValueError("The selected pedal no longer exists")
            self._remove_plugin(edit.instance)
        elif isinstance(edit, LoadPreset):
            self._load_preset(edit.instance, edit.uri)
        elif isinstance(edit, SaveBoard):
            if not edit.title.strip():
                raise ValueError("Enter a pedalboard name")
            response = self._http("pedalboard/save", {
                "title": edit.title.strip(), "asNew": str(int(edit.as_new)),
            })
            if (not isinstance(response, dict) or response.get("ok") is not True
                    or not isinstance(response.get("bundlepath"), str) or not response["bundlepath"]):
                raise ProtocolError("MODEP rejected saving the pedalboard")
            board = Pedalboard(response["bundlepath"], response.get("title") or edit.title.strip())
            self.state.bundle, self.state.title = board.bundle, board.title
            self.state.boards = [
                item for item in self.state.boards if item.bundle != board.bundle
            ] + [board]
            self.state.modified = False

    def _load_preset(self, instance: str, uri: str) -> None:
        if self.state.resync_required:
            raise ValueError("Tap Resync before loading a preset")
        plugin = self.state.plugins.get(instance)
        if plugin is None or not plugin.metadata_loaded:
            raise ValueError("The selected pedal is no longer available")
        if not any(preset.uri == uri for preset in plugin.presets):
            raise ValueError("The selected preset is not available for this pedal")
        route = "effect/preset/load/" + quote(instance, safe="/") + "?" + urlencode({"uri": uri})
        try:
            if self._http(route) is not True:
                raise ProtocolError(f"MODEP did not confirm loading the preset for {plugin.name}")
        except NETWORK_ERRORS + DATA_ERRORS:
            self._edit_warning = (
                "Preset loading may have partially applied. Tap Resync before further pedalboard edits."
            )
            self.state.resync_required = True
            raise
        plugin.preset = uri
        self.state.modified = True

    def _connection(self, source: str, target: str, disconnect: bool = False) -> None:
        action = "disconnect" if disconnect else "connect"
        route = "effect/" + action + "/" + quote(source, safe="/") + "," + quote(target, safe="/")
        if self._http(route) is not True:
            raise ProtocolError(f"MODEP rejected {action}: {source} > {target}")
        apply_message(self.state, f"{action} {source} {target}", self._send)
        self.state.modified = True

    def _remove_plugin(self, instance: str) -> None:
        if self._http("effect/remove/" + quote(instance, safe="/")) is not True:
            raise ProtocolError(f"MODEP rejected removing {instance}")
        apply_message(self.state, f"remove {instance}", self._send)
        self.state.modified = True

    def _add_plugin(self, edit: AddPlugin) -> None:
        self._add_plugins((edit,))

    def _add_plugins(self, edits: Tuple[AddPlugin, ...]) -> None:
        if not edits:
            raise ValueError("Choose at least one pedal to add")
        planned, originals = [], set()
        for edit in edits:
            instance = "/graph/pedal_" + uuid4().hex[:10]
            metadata = self._http("effect/get?" + urlencode({"uri": edit.uri}))
            if not isinstance(metadata, dict):
                raise ProtocolError("Invalid plugin metadata response; expected an object")
            plugin = Plugin(instance, edit.uri, edit.uri)
            apply_metadata(plugin, metadata)
            plugin.x, plugin.y = new_plugin_position(self.state, edit.edge)
            _, removed = plugin_connections(self.state, plugin, edit.edge, edit.wiring,
                                            mix_audio=edit.mix_audio)
            if originals.intersection(removed):
                raise ValueError("Map each selected connection only once")
            originals.update(removed)
            planned.append((edit, plugin))
        disconnect_attempted = []
        attempted = []
        try:
            removed_paths = []
            for edit, plugin in planned:
                instance = plugin.instance
                attempted.append(instance)
                response = self._http("effect/add/" + instance + "?" + urlencode({
                    "uri": edit.uri, "x": str(plugin.x), "y": str(plugin.y),
                }))
                if response is False:
                    attempted.pop()
                    raise ProtocolError("MODEP rejected adding the pedal; no original connections were removed")
                if not isinstance(response, dict):
                    raise ProtocolError("MODEP returned invalid metadata after adding the pedal")
                apply_metadata(plugin, response)
                added, removed = plugin_connections(self.state, plugin, edit.edge, edit.wiring,
                                                    mix_audio=edit.mix_audio)
                self.state.plugins[instance] = plugin
                self.state.modified = True
                for pair in added:
                    self._connection(*pair)
                removed_paths.extend(removed)
            for original in removed_paths:
                disconnect_attempted.append(original)
                self._connection(*original, disconnect=True)
        except NETWORK_ERRORS + DATA_ERRORS as error:
            if not attempted:
                raise
            if isinstance(error, NETWORK_ERRORS):
                self._restart.set()
            restored = True
            for original in disconnect_attempted:
                try:
                    self._connection(*original)
                except NETWORK_ERRORS + DATA_ERRORS as rollback_error:
                    restored = False
                    LOG.error("Cannot restore original connection: %s", rollback_error)
                    if isinstance(rollback_error, NETWORK_ERRORS):
                        self._restart.set()
            if restored:
                try:
                    for instance in reversed(attempted):
                        self._remove_plugin(instance)
                except NETWORK_ERRORS + DATA_ERRORS as rollback_error:
                    LOG.error("Cannot clean up added pedal: %s", rollback_error)
                    self._edit_warning = (
                        f"{error}. Original connection retained/restored, but cleanup failed: "
                        f"{rollback_error}. Resync and inspect the board."
                    )
                    raise ProtocolError(self._edit_warning) from error
                raise ProtocolError(
                    f"{error}. Original connection retained/restored; added pedal(s) removed."
                ) from error
            self._restart.set()
            self._edit_warning = (
                f"{error}. Could not confirm restoration; the new pedal/path was left in place. "
                "Resync and inspect the board before further edits."
            )
            raise ProtocolError(self._edit_warning) from error

    def _rewire(self, added: Tuple[Tuple[str, str], ...],
                removed: Tuple[Tuple[str, str], ...]) -> None:
        attempted_add, attempted_remove = [], []
        try:
            for edge in added:
                attempted_add.append(edge)
                self._connection(*edge)
            for edge in removed:
                attempted_remove.append(edge)
                self._connection(*edge, disconnect=True)
        except NETWORK_ERRORS + DATA_ERRORS as error:
            if isinstance(error, NETWORK_ERRORS):
                self._restart.set()
            failures = []
            for edge in attempted_remove:
                try:
                    self._connection(*edge)
                except NETWORK_ERRORS + DATA_ERRORS as rollback_error:
                    LOG.error("Cannot restore endpoint connection: %s", rollback_error)
                    failures.append(str(rollback_error))
            if not failures:
                for edge in attempted_add:
                    try:
                        self._connection(*edge, disconnect=True)
                    except NETWORK_ERRORS + DATA_ERRORS as rollback_error:
                        LOG.error("Cannot remove replacement connection: %s", rollback_error)
                        failures.append(str(rollback_error))
            if failures:
                self._restart.set()
                self._edit_warning = (
                    f"{error}. Endpoint change could not be restored: {'; '.join(failures)}. "
                    "Replacement connections were retained where necessary. Resync and inspect the board."
                )
                raise ProtocolError(self._edit_warning) from error
            raise ProtocolError(f"{error}. Original endpoint connections retained/restored.") from error
