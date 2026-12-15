"""Shared routing validation and topology-based visual layout."""

from typing import Dict, Optional, Tuple

from .model import Plugin, PluginWiring, Port, State


def connection_ports(state: State, source: str, target: str) -> Tuple[Port, Port]:
    ports = state.all_ports
    if source not in ports or target not in ports:
        raise ValueError("Connection information is unavailable; resync before editing")
    output, incoming = ports[source], ports[target]
    if output.incoming or not incoming.incoming:
        raise ValueError("Connect an output to an input")
    if output.kind != incoming.kind:
        raise ValueError("Audio, MIDI, and CV connections must have matching types")
    return output, incoming


def insertion_ports(state: State, plugin: Plugin, edge: Tuple[str, str]) -> Tuple[Port, Port]:
    if edge not in state.connections:
        raise ValueError("The selected connection changed; select it again")
    output, _ = connection_ports(state, *edge)
    inputs = [port for port in plugin.ports if port.kind == output.kind and port.incoming]
    outputs = [port for port in plugin.ports if port.kind == output.kind and not port.incoming]
    if len(inputs) != 1 or len(outputs) != 1:
        raise ValueError(
            "Insertion needs exactly one matching input and output. "
            "Choose the pedal's channels before inserting it."
        )
    return inputs[0], outputs[0]


def plugin_connections(
    state: State, plugin: Plugin, edge: Optional[Tuple[str, str]],
    wiring: Optional[Tuple[PluginWiring, ...]],
    *, mix_audio: bool = False,
) -> Tuple[Tuple[Tuple[str, str], ...], Tuple[Tuple[str, str], ...]]:
    if wiring is None:
        if edge is None:
            return (), ()
        incoming, output = insertion_ports(state, plugin, edge)
        return ((edge[0], incoming.path), (output.path, edge[1])), (edge,)
    if edge is not None:
        raise ValueError("Choose either automatic insertion or explicit channel mapping")
    if not wiring:
        raise ValueError("Choose at least one signal path")
    added, removed = [], []
    inputs = {}
    for route in wiring:
        if (route.source is None) != (route.input_symbol is None):
            raise ValueError("Select both a source and a pedal input")
        if (route.target is None) != (route.output_symbol is None):
            raise ValueError("Select both a destination and a pedal output")
        if route.source is None and route.target is None:
            raise ValueError("Select a signal source or destination")
        for external, symbol, incoming in (
            (route.source, route.input_symbol, True),
            (route.target, route.output_symbol, False),
        ):
            if external is None:
                continue
            port = next((port for port in plugin.ports
                         if port.incoming == incoming
                         and port.path.rsplit("/", 1)[-1] == symbol), None)
            outside = state.all_ports.get(external)
            if (port is None or outside is None or outside.incoming == incoming
                    or outside.kind != port.kind):
                raise ValueError("The selected channel mapping is unavailable or incompatible")
            if incoming:
                if (port.path in inputs and inputs[port.path] != external
                        and not (mix_audio and port.kind == "audio")):
                    raise ValueError("Use separate pedal inputs for separate channels")
                inputs[port.path] = external
            pair = (external, port.path) if incoming else (port.path, external)
            if pair not in added:
                added.append(pair)
        if route.replace is not None:
            if route.replace not in state.connections:
                raise ValueError("The selected signal path changed; choose its position again")
            connection_ports(state, *route.replace)
            if ((route.source, route.target) != route.replace
                    or route.input_symbol is None or route.output_symbol is None):
                raise ValueError("Insertion must preserve the selected signal path's endpoints")
            if route.replace in removed:
                raise ValueError("Map each selected connection only once")
            removed.append(route.replace)
    return tuple(added), tuple(removed)


def rewire_connections(
    state: State, remove: Tuple[Tuple[str, str], ...], add: Tuple[Tuple[str, str], ...],
    *, outputs: Optional[Tuple[str, ...]] = None,
) -> Tuple[Tuple[Tuple[str, str], ...], Tuple[Tuple[str, str], ...]]:
    if not remove or any(edge not in state.connections for edge in remove):
        raise ValueError("The signal path changed; select the endpoint again")
    if outputs is not None and any(
        path not in state.hardware_ports or state.hardware_ports[path].kind != "audio"
        or not state.hardware_ports[path].incoming for path in outputs
    ):
        raise ValueError("The selected hardware output scope is unavailable")
    if outputs is not None and (
        set(remove) != {edge for edge in state.connections if edge[1] in outputs}
        or any(target not in outputs for _, target in add)
    ):
        raise ValueError("Output routing changed; choose the output mode again")
    for edge in add:
        connection_ports(state, *edge)
    if not add:
        raise ValueError("Choose a connected destination or source")
    return (tuple(edge for edge in dict.fromkeys(add) if edge not in state.connections),
            tuple(edge for edge in dict.fromkeys(remove) if edge not in add))


def stereo_output_pair(state: State) -> Optional[Tuple[str, str]]:
    pair = ("/graph/playback_1", "/graph/playback_2")
    if all(path in state.hardware_ports and state.hardware_ports[path].kind == "audio"
           and state.hardware_ports[path].incoming for path in pair):
        return pair
    return None


def output_source_ports(state: State, source: str) -> Tuple[Port, ...]:
    port = state.all_ports.get(source)
    if port is None or port.kind != "audio" or port.incoming:
        raise ValueError("Output signal information is unavailable; resync before editing")
    plugin = state.plugins.get(port_owner(state, source))
    if plugin is None:
        return (port,)
    if not plugin.metadata_loaded:
        raise ValueError("Pedal output information is incomplete; resync before editing")
    return tuple(port for port in plugin.ports if port.kind == "audio" and not port.incoming)


def output_mode_connections(
    state: State, node: str, mode: str,
    stereo_sources: Optional[Tuple[Tuple[str, str], ...]] = None,
) -> Tuple[Tuple[Tuple[str, str], ...], Tuple[Tuple[str, str], ...]]:
    pair = stereo_output_pair(state)
    if pair is None or node not in pair:
        raise ValueError("The standard left/right hardware output pair is unavailable")
    if mode not in ("stereo", "left", "right"):
        raise ValueError("Choose Stereo, Mono left, or Mono right")
    original = tuple(edge for edge in state.connections if edge[1] in pair)
    if not original:
        raise ValueError("Connect a signal path before choosing an output mode")
    for edge in original:
        connection_ports(state, *edge)
    left = tuple(edge for edge in original if edge[1] == pair[0])
    right = tuple(edge for edge in original if edge[1] == pair[1])
    if mode != "stereo":
        if stereo_sources is not None:
            raise ValueError("Stereo channel choices are only used for Stereo output")
        target = pair[0 if mode == "left" else 1]
        feeds = (left if mode == "left" else right) if left and right else (left or right)
        return original, tuple((source, target) for source, _ in feeds)
    if left and right:
        if stereo_sources is not None:
            raise ValueError("Existing left/right mappings are already connected")
        return original, original
    feeds = left or right
    if stereo_sources is not None and len(stereo_sources) != len(feeds):
        raise ValueError("Choose left and right channels for every output feed")
    added = []
    for index, (source, target) in enumerate(feeds):
        options = {port.path for port in output_source_ports(state, source)}
        if stereo_sources is None:
            if len(options) != 1:
                raise ValueError("Choose the missing stereo channel; pedal output order is not assumed")
            sources = (source, source)
        else:
            sources = stereo_sources[index]
            if (any(path not in options for path in sources)
                    or sources[0 if target == pair[0] else 1] != source):
                raise ValueError("Keep the connected channel and choose a compatible opposite pedal output")
        for path, output in zip(sources, pair):
            edge = (path, output)
            if edge not in added:
                added.append(edge)
    return original, tuple(added)


def hardware_name(port: Port) -> str:
    leaf = port.path.rsplit("/", 1)[-1]
    for prefix, name in (("capture_", "Input"), ("playback_", "Output")):
        number = leaf.removeprefix(prefix)
        if leaf.startswith(prefix) and number.isdigit() and port.kind == "audio":
            return f"{name} {number}"
    if port.name in ("Audio In", "Audio Out", "MIDI In", "MIDI Out"):
        return ("MIDI " if port.kind == "midi" else "") + (
            "output" if port.incoming else "input"
        ).capitalize()
    return port.name.replace("_", " ")


def port_label(state: State, path: str) -> str:
    port = state.all_ports.get(path)
    if port is None:
        return "Unavailable connection"
    plugin = state.plugins.get(port_owner(state, path))
    return f"{plugin.name} / {port.name}" if plugin else hardware_name(port)


def port_owner(state: State, path: str) -> str:
    owner = path.rpartition("/")[0]
    return owner if owner in state.plugins else path


def graph_positions(state: State) -> Dict[str, Tuple[int, int]]:
    """Layer a directed graph, retaining branches and displaying cycles honestly."""
    if not state.plugins and not state.connections:
        positions = {}
        for incoming in (False, True):
            ports = sorted((port for port in state.hardware_ports.values()
                            if port.incoming == incoming and port.kind in ("audio", "midi")),
                           key=lambda port: port.path)
            for row, port in enumerate(ports):
                positions[port.path] = (int(incoming), row)
        return positions
    nodes = set(state.plugins)
    edges = {(port_owner(state, source), port_owner(state, target))
             for source, target in state.connections}
    nodes.update(node for edge in edges for node in edge)
    incoming = {node: set() for node in nodes}
    for source, target in edges:
        if source != target:
            incoming[target].add(source)
    levels: Dict[str, int] = {}
    remaining = set(nodes)
    while remaining:
        available = sorted(node for node in remaining if not (incoming[node] & remaining))
        if not available:
            # A cycle has no topological ordering. Keep its remaining nodes in
            # one column rather than inventing a linear signal path.
            level = max(levels.values(), default=-1) + 1
            levels.update((node, level) for node in remaining)
            break
        for node in available:
            levels[node] = max((levels[parent] + 1 for parent in incoming[node]), default=0)
        remaining.difference_update(available)
    rows: Dict[int, int] = {}
    positions = {}
    for node in sorted(nodes, key=lambda node: (levels[node], node)):
        level = levels[node]
        row = rows.get(level, 0)
        positions[node] = (level, row)
        rows[level] = row + 1
    return positions


def new_plugin_position(state: State, edge: Optional[Tuple[str, str]]) -> Tuple[float, float]:
    if edge is not None:
        source = state.plugins.get(port_owner(state, edge[0]))
        target = state.plugins.get(port_owner(state, edge[1]))
        if source is not None and target is not None:
            return (source.x + target.x) / 2, (source.y + target.y) / 2
    return max((plugin.x for plugin in state.plugins.values()), default=-200) + 200, 0
