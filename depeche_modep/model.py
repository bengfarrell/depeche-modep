"""UI-independent state and LV2 control semantics."""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Parameter:
    symbol: str
    name: str
    minimum: float
    maximum: float
    default: float
    unit: str = ""
    integer: bool = False
    toggled: bool = False
    logarithmic: bool = False
    choices: Tuple[Tuple[float, str], ...] = ()

    def clamp(self, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Parameter values must be finite")
        value = max(self.minimum, min(self.maximum, value))
        if self.choices:
            return min(self.choices, key=lambda point: abs(point[0] - value))[0]
        if self.toggled:
            return self.maximum if value >= (self.minimum + self.maximum) / 2 else self.minimum
        if self.integer:
            value = float(round(value))
        return max(self.minimum, min(self.maximum, value))

    def from_normalized(self, position: float) -> float:
        position = max(0.0, min(1.0, position))
        if self.logarithmic and self.minimum > 0:
            value = self.minimum * (self.maximum / self.minimum) ** position
        else:
            value = self.minimum + position * (self.maximum - self.minimum)
        return self.clamp(value)

    def to_normalized(self, value: float) -> float:
        value = self.clamp(value)
        if self.maximum == self.minimum:
            return 0.0
        if self.logarithmic and self.minimum > 0:
            return math.log(value / self.minimum) / math.log(self.maximum / self.minimum)
        return (value - self.minimum) / (self.maximum - self.minimum)

    def format(self, value: float) -> str:
        for number, label in self.choices:
            if math.isclose(number, value, abs_tol=1e-6):
                return label
        if self.toggled:
            return "On" if value > self.minimum else "Off"
        number = str(round(value)) if self.integer else f"{value:.3g}"
        return f"{number} {self.unit}".strip()


@dataclass(frozen=True)
class PluginPreset:
    uri: str
    name: str


@dataclass
class Plugin:
    instance: str
    uri: str
    name: str
    category: str = "Effect"
    x: float = 0.0
    y: float = 0.0
    bypassed: bool = False
    parameters: Dict[str, Parameter] = field(default_factory=dict)
    values: Dict[str, float] = field(default_factory=dict)
    # MOD-UI broadcasts UI commands to other clients, not their sender.
    sent: Dict[str, float] = field(default_factory=dict)
    metadata_loaded: bool = False
    ports: Tuple["Port", ...] = ()
    presets: Tuple[PluginPreset, ...] = ()
    preset: str = ""

    def displayed_value(self, symbol: str) -> float:
        return self.sent.get(symbol, self.values.get(symbol, self.parameters[symbol].default))

    @property
    def displayed_bypass(self) -> bool:
        return bool(self.sent.get(":bypass", float(self.bypassed)))


@dataclass(frozen=True)
class Pedalboard:
    bundle: str
    title: str
    broken: bool = False


@dataclass(frozen=True)
class Port:
    path: str
    name: str
    kind: str
    incoming: bool


@dataclass(frozen=True)
class InstalledPlugin:
    uri: str
    name: str
    category: str


@dataclass(frozen=True)
class PluginWiring:
    source: Optional[str]
    input_symbol: Optional[str]
    output_symbol: Optional[str]
    target: Optional[str]
    replace: Optional[Tuple[str, str]] = None


@dataclass
class State:
    backend: str
    status: str = "Starting"
    connected: bool = False
    loading: bool = False
    error: str = ""
    title: str = "Current pedalboard"
    bundle: str = ""
    boards: List[Pedalboard] = field(default_factory=list)
    plugins: Dict[str, Plugin] = field(default_factory=dict)
    connections: List[Tuple[str, str]] = field(default_factory=list)
    cpu: Optional[float] = None
    xruns: Optional[int] = None
    hardware_ports: Dict[str, Port] = field(default_factory=dict)
    catalog: List[InstalledPlugin] = field(default_factory=list)
    catalog_loading: bool = False
    editing: bool = False
    modified: bool = False
    resync_required: bool = False
    plugin_info: Optional[Plugin] = None
    plugin_info_uri: str = ""
    plugin_info_loading: bool = False
    plugin_info_error: str = ""
    plugin_info_request: str = ""

    @property
    def ready(self) -> bool:
        return self.connected and not self.loading and not self.editing

    @property
    def all_ports(self) -> Dict[str, Port]:
        ports = dict(self.hardware_ports)
        ports.update((port.path, port) for plugin in self.plugins.values() for port in plugin.ports)
        return ports


def presets_from_metadata(metadata: Dict[str, Any]) -> Tuple[PluginPreset, ...]:
    raw = metadata.get("presets", [])
    if not isinstance(raw, list):
        raise ValueError("Plugin presets must be an array")
    presets = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Plugin presets must be objects")
        uri, name = item.get("uri"), item.get("label")
        if (not isinstance(uri, str) or not uri
                or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in uri)
                or not isinstance(name, str) or not name.strip()):
            raise ValueError("Plugin presets must have a valid URI and label")
        if uri in seen:
            raise ValueError(f"Duplicate plugin preset URI: {uri}")
        seen.add(uri)
        presets.append(PluginPreset(uri, name))
    return tuple(presets)


def parameters_from_metadata(metadata: Dict[str, Any]) -> Dict[str, Parameter]:
    parameters = {}
    ports = metadata["ports"]["control"]["input"]
    if not isinstance(ports, list):
        raise ValueError("Plugin control inputs must be an array")
    for port in ports:
        if not isinstance(port, dict):
            raise ValueError("Plugin controls must be objects")
        raw_properties = port.get("properties", [])
        if not isinstance(raw_properties, list) or any(not isinstance(item, str) for item in raw_properties):
            raise ValueError("Plugin control properties must be strings")
        properties = {item.rsplit("#", 1)[-1] for item in raw_properties}
        if port.get("designation") or properties.intersection({"notOnGUI", "trigger"}):
            continue
        ranges = port["ranges"]
        minimum, maximum, default = (
            float(ranges[key]) for key in ("minimum", "maximum", "default")
        )
        if not all(math.isfinite(number) for number in (minimum, maximum, default)):
            raise ValueError(f"Non-finite ranges for {port['symbol']}")
        if minimum > maximum:
            raise ValueError(f"Invalid ranges for {port['symbol']}")
        if minimum == maximum:
            continue
        symbol = port["symbol"]
        name = port.get("shortName") or port["name"]
        if (not isinstance(symbol, str) or not symbol or any(char.isspace() for char in symbol)
                or not isinstance(name, str)):
            raise ValueError("Plugin controls must have a valid symbol and name")
        choices = tuple(sorted(
            (float(point["value"]), str(point["label"]))
            for point in port.get("scalePoints", [])
        )) if "enumeration" in properties else ()
        if any(not math.isfinite(value) or not minimum <= value <= maximum
               for value, _ in choices):
            raise ValueError(f"Invalid enumeration for {port['symbol']}")
        units = port.get("units") or {}
        if not isinstance(units, dict):
            raise ValueError("Plugin control units must be an object")
        parameter = Parameter(
            symbol=symbol,
            name=name,
            minimum=minimum,
            maximum=maximum,
            default=default,
            unit=units.get("symbol") or "",
            integer="integer" in properties,
            toggled="toggled" in properties,
            logarithmic="logarithmic" in properties,
            choices=choices,
        )
        parameters[parameter.symbol] = parameter
    return parameters
