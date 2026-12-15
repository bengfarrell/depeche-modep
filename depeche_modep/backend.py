"""Backends expose snapshots and commands, never UI widgets."""

from copy import deepcopy
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Tuple, Union

from .model import PluginWiring, State


Listener = Callable[[State], None]


@dataclass(frozen=True)
class AddPlugin:
    uri: str
    edge: Optional[Tuple[str, str]] = None
    wiring: Optional[Tuple[PluginWiring, ...]] = None
    mix_audio: bool = False


@dataclass(frozen=True)
class AddPlugins:
    pedals: Tuple[AddPlugin, ...]
    outputs: Tuple[str, ...]
    expected: Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class ConnectPorts:
    source: str
    target: str
    disconnect: bool = False


@dataclass(frozen=True)
class RewirePorts:
    remove: Tuple[Tuple[str, str], ...]
    add: Tuple[Tuple[str, str], ...]
    outputs: Optional[Tuple[str, ...]] = None


@dataclass(frozen=True)
class RemovePlugin:
    instance: str


@dataclass(frozen=True)
class SaveBoard:
    title: str
    as_new: bool


@dataclass(frozen=True)
class LoadPreset:
    instance: str
    uri: str


Edit = Union[AddPlugin, AddPlugins, ConnectPorts, RewirePorts, RemovePlugin, SaveBoard, LoadPreset]


class Backend(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def reconnect(self) -> None: ...
    def load_board(self, bundle: str) -> None: ...
    def set_parameter(self, instance: str, symbol: str, value: float) -> None: ...
    def load_preset(self, instance: str, uri: str) -> None: ...
    def refresh_catalog(self) -> None: ...
    def inspect_plugin(self, uri: str) -> str: ...
    def add_plugin(self, uri: str, edge: Optional[Tuple[str, str]] = None,
                   wiring: Optional[Tuple[PluginWiring, ...]] = None) -> None: ...
    def add_plugins(self, pedals: Tuple[AddPlugin, ...], *, outputs: Tuple[str, ...],
                    expected: Tuple[Tuple[str, str], ...]) -> None: ...
    def connect_ports(self, source: str, target: str, disconnect: bool = False) -> None: ...
    def rewire_ports(self, remove: Tuple[Tuple[str, str], ...],
                     add: Tuple[Tuple[str, str], ...],
                     *, outputs: Optional[Tuple[str, ...]] = None) -> None: ...
    def remove_plugin(self, instance: str) -> None: ...
    def save_board(self, title: str, as_new: bool) -> None: ...


class Publisher:
    def __init__(self, state: State, listener: Listener):
        self.state = state
        self.listener = listener

    def publish(self) -> None:
        self.listener(deepcopy(self.state))
