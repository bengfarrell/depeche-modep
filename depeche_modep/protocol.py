"""The MOD-UI text protocol; intentionally independent of Kivy and sockets."""

import math
from typing import Callable, Dict, Any, Optional

from .model import Plugin, Port, State, parameters_from_metadata, presets_from_metadata


class ProtocolError(ValueError):
    pass


def apply_metadata(plugin: Plugin, metadata: Dict[str, Any]) -> None:
    name = metadata.get("label") or metadata.get("name") or plugin.instance.rsplit("/", 1)[-1]
    categories = metadata.get("category") or ["Effect"]
    if (not isinstance(name, str) or not isinstance(categories, list)
            or any(not isinstance(category, str) for category in categories)):
        raise ValueError("Plugin names and categories must be strings")
    plugin.parameters = parameters_from_metadata(metadata)
    plugin.name = name
    plugin.category = categories[0]
    ports = []
    for kind in ("audio", "midi", "cv"):
        group = metadata["ports"].get(kind, {})
        if not isinstance(group, dict):
            raise ValueError(f"Plugin {kind} ports must be an object")
        for direction in ("input", "output"):
            entries = group.get(direction, [])
            if not isinstance(entries, list) or any(not isinstance(port, dict) for port in entries):
                raise ValueError(f"Plugin {kind} {direction} ports must be an array of objects")
            for port in entries:
                symbol = port["symbol"]
                if not isinstance(symbol, str) or not symbol or not all(
                    character.isascii() and (character.isalnum() or character == "_")
                    for character in symbol
                ):
                    raise ValueError("Invalid connectable port symbol")
                name = port.get("name") or symbol
                if not isinstance(name, str):
                    raise ValueError("Plugin port names must be strings")
                ports.append(Port(plugin.instance + "/" + symbol, name, kind, direction == "input"))
    plugin.ports = tuple(ports)
    plugin.presets = presets_from_metadata(metadata)
    plugin.metadata_loaded = True


def apply_message(state: State, message: str, send: Callable[[str], None]) -> Optional[str]:
    """Apply a server event. Return a new instance needing metadata, if any."""
    command, _, body = message.partition(" ")
    try:
        if command == "ping":
            send("pong")
        elif command == "data_ready":
            send(f"data_ready {int(body)}")
        elif command == "loading_start":
            _, modified = body.split()
            state.modified = bool(int(modified))
            state.loading = True
            state.status = "Loading pedalboard"
            state.plugins.clear()
            state.connections.clear()
            state.hardware_ports.clear()
        elif command == "loading_end":
            state.loading = False
            state.status = "Connected"
        elif command == "add":
            instance, uri, x, y, bypass, *_ = body.split()
            old = state.plugins.get(instance)
            if old is not None and old.uri == uri:
                old.x, old.y, old.bypassed = float(x), float(y), bool(int(bypass))
            else:
                state.plugins[instance] = Plugin(
                    instance, uri, instance.rsplit("/", 1)[-1],
                    x=float(x), y=float(y), bypassed=bool(int(bypass)),
                )
            return instance
        elif command == "remove":
            state.plugins.pop(body, None)
            state.connections = [
                (source, target) for source, target in state.connections
                if not source.startswith(body + "/") and not target.startswith(body + "/")
            ]
        elif command == "add_hw_port":
            path, kind, incoming, name, _ = body.split()
            state.hardware_ports[path] = Port(path, name.replace("_", " "), kind, bool(int(incoming)))
        elif command == "remove_hw_port":
            state.hardware_ports.pop(body, None)
        elif command == "preset":
            instance, separator, uri = body.partition(" ")
            if not separator or any(
                char.isspace() or ord(char) < 32 or ord(char) == 127 for char in uri
            ):
                raise ValueError("Invalid preset event")
            state.plugins[instance].preset = "" if uri == "null" else uri
            if not state.loading:
                state.modified = True
        elif command == "param_set":
            instance, symbol, raw = body.split()
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError("Non-finite parameter value")
            plugin = state.plugins[instance]
            if symbol == ":bypass":
                plugin.bypassed = value >= 0.5
            else:
                plugin.values[symbol] = value
            plugin.sent.pop(symbol, None)
        elif command in ("connect", "disconnect"):
            source, target = body.split()
            edge = (source, target)
            if command == "connect" and edge not in state.connections:
                state.connections.append(edge)
            elif command == "disconnect" and edge in state.connections:
                state.connections.remove(edge)
        elif command == "stats":
            cpu, xruns = body.split()
            state.cpu, state.xruns = float(cpu), int(xruns)
        # Hardware ports, output meters, MIDI maps, and patch messages are not
        # editable in this first slice; unknown extensions are safely ignored.
    except (ValueError, KeyError, TypeError) as error:
        raise ProtocolError(f"Invalid MODEP message: {message!r}") from error
    return None
