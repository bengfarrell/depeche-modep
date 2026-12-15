"""A small-screen performance surface, without browser plugin GUIs."""

import threading
from typing import Dict, Optional, Tuple

from kivy.app import App
from kivy.clock import Clock
from kivy.graphics import Color, Ellipse, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.core.window import Window
from kivy.utils import escape_markup

from .backend import AddPlugin, Backend
from .mock import MockBackend
from .model import Parameter, Plugin, PluginWiring, State
from .modep import ModepBackend
from .routing import (connection_ports, graph_positions, hardware_name, plugin_connections,
                      output_mode_connections, output_source_ports, port_label, port_owner,
                      rewire_connections, stereo_output_pair)


BACKGROUND = (0.035, 0.045, 0.06, 1)
PANEL = (0.075, 0.09, 0.115, 1)
TEXT = (0.93, 0.95, 0.97, 1)
MUTED = (0.55, 0.62, 0.70, 1)
ACCENT = (0.20, 0.83, 0.72, 1)
WARNING = (1, 0.56, 0.34, 1)
ERROR = (0.96, 0.35, 0.35, 1)
PRESET_PAGE_SIZE = 20
CATEGORIES = {
    "Distortion": (0.97, 0.62, 0.27, 1),
    "Delay": (0.25, 0.68, 0.96, 1),
    "Reverb": (0.67, 0.48, 0.96, 1),
    "Modulator": (0.30, 0.82, 0.69, 1),
    "Generator": (0.96, 0.42, 0.60, 1),
    "Dynamics": (0.85, 0.77, 0.34, 1),
    "Filter": (0.37, 0.76, 0.91, 1),
}


def label(text: str = "", size: int = 18, color=TEXT, **kwargs) -> Label:
    widget = Label(text=text, font_size=dp(size), color=color, **kwargs)
    widget.bind(size=lambda instance, value: setattr(instance, "text_size", value))
    return widget


def button(text: str, callback, color=PANEL, **kwargs) -> Button:
    widget = Button(
        text=text, font_size=dp(17), color=TEXT,
        background_normal="", background_down="", background_color=color, **kwargs,
    )
    widget.halign, widget.valign = "center", "middle"
    widget.bind(size=lambda instance, value: setattr(
        instance, "text_size", (max(0, value[0] - dp(16)), max(0, value[1] - dp(8))),
    ))
    widget.bind(on_release=callback)
    return widget


def wrapped_label(text="", size=16, minimum=32):
    widget = Label(text=text, font_size=dp(size), color=TEXT, halign="left",
                   size_hint_y=None)
    widget.bind(width=lambda item, width: setattr(item, "text_size", (width, None)),
                texture_size=lambda item, value: setattr(item, "height", max(dp(minimum), value[1])))
    return widget


class StatusIcon(Button):
    def __init__(self, callback=None, with_value=False, **kwargs):
        super().__init__(background_normal="", background_down="",
                         background_color=(0, 0, 0, 0), size_hint_x=None,
                         width=dp(44), color=TEXT, font_size=dp(14),
                         halign="right", valign="middle", padding=(dp(4), 0), **kwargs)
        self.with_value = with_value
        self.interactive = callback is not None
        self.variant = ""
        self.tint = MUTED
        with self.canvas.before:
            self.badge_color = Color(*PANEL)
            self.badge_background = RoundedRectangle(radius=[dp(8)])
        if callback is not None:
            self.bind(on_release=callback)
        self.bind(pos=self._draw, size=self._draw,
                  disabled=self._draw, state=self._draw)
        self.bind(pos=self._resize_badge, size=self._resize_badge, state=self._resize_badge)
        self.bind(size=lambda widget, size: setattr(widget, "text_size", size))
        self._resize_badge()

    def on_touch_down(self, touch):
        if not self.interactive:
            return False
        return super().on_touch_down(touch)

    def _resize_badge(self, *_):
        height = min(dp(44), self.height)
        self.badge_background.pos = (self.x, self.y + (self.height - height) / 2)
        self.badge_background.size = (self.width, height)
        self.badge_color.rgba = (0.13, 0.17, 0.21, 1) if self.state == "down" else PANEL

    def set_status(self, variant, tint):
        if self.variant != variant or self.tint != tint:
            self.variant, self.tint = variant, tint
            self._draw()

    def _draw(self, *_):
        self.canvas.after.clear()
        # Cached center aliases can lag geometry changes inside size callbacks.
        x = self.x + (dp(12) if self.with_value else self.width / 2)
        y, radius = self.y + self.height / 2, dp(9)
        with self.canvas.after:
            opacity = 0.4 if self.disabled else 0.6 if self.state == "down" else 1
            Color(*self.tint[:3], self.tint[3] * opacity)
            if self.variant in ("online", "offline"):
                Line(points=[x - dp(6), y + dp(5), x - dp(6), y - dp(3),
                             x - dp(3), y - dp(6), x + dp(3), y - dp(6),
                             x + dp(6), y - dp(3), x + dp(6), y + dp(5),
                             x - dp(6), y + dp(5)], width=dp(0.9))
                for offset in (-3, 3):
                    Line(points=[x + dp(offset), y + dp(5),
                                 x + dp(offset), y + dp(10)], width=dp(0.9))
                Line(points=[x, y - dp(6), x, y - dp(11)], width=dp(0.9))
                if self.variant == "offline":
                    Line(points=[x - dp(11), y - dp(10), x + dp(11), y + dp(11)],
                         width=dp(1))
            elif self.variant in ("saved", "unsaved"):
                Line(points=[x - dp(10), y - dp(10), x - dp(10), y + dp(10),
                             x + dp(6), y + dp(10), x + dp(10), y + dp(6),
                             x + dp(10), y - dp(10), x - dp(10), y - dp(10)],
                     width=dp(0.8))
                Line(rectangle=(x - dp(5), y + dp(3), dp(10), dp(7)), width=dp(0.75))
                if self.variant == "saved":
                    Line(points=[x - dp(5), y - dp(4), x - dp(1), y - dp(7),
                                 x + dp(5), y - dp(1)], width=dp(0.9))
                else:
                    Line(points=[x - dp(5), y - dp(7), x - dp(3), y - dp(3),
                                 x + dp(3), y + dp(1), x + dp(5), y - dp(2),
                                 x - dp(1), y - dp(7), x - dp(5), y - dp(7)],
                         width=dp(0.75))
            elif self.variant == "demo":
                Line(points=[x - dp(9), y - dp(4), x - dp(4), y - dp(4),
                             x + dp(2), y - dp(9), x + dp(2), y + dp(9),
                             x - dp(4), y + dp(4), x - dp(9), y + dp(4),
                             x - dp(9), y - dp(4)], width=dp(0.9))
                Line(points=[x + dp(5), y - dp(4), x + dp(11), y + dp(4)], width=dp(0.9))
                Line(points=[x + dp(5), y + dp(4), x + dp(11), y - dp(4)], width=dp(0.9))
            elif self.variant in ("resync", "xruns"):
                Line(points=[x, y + dp(11), x + dp(11), y - dp(8),
                             x - dp(11), y - dp(8), x, y + dp(11)], width=dp(0.9))
                Line(points=[x, y + dp(4), x, y - dp(1)], width=dp(0.9))
                Ellipse(pos=(x - dp(0.75), y - dp(4.25)), size=(dp(1.5), dp(1.5)))
            elif self.variant in ("pending", "retry"):
                Line(circle=(x, y, radius, 30, 160), width=dp(0.9))
                Line(circle=(x, y, radius, 210, 340), width=dp(0.9))
                Line(points=[x - dp(9), y + dp(7), x - dp(9), y + dp(3),
                             x - dp(5), y + dp(3)], width=dp(0.9))
                Line(points=[x + dp(9), y - dp(7), x + dp(9), y - dp(3),
                             x + dp(5), y - dp(3)], width=dp(0.9))
            elif self.variant == "load":
                Line(rectangle=(x - dp(6), y - dp(6), dp(12), dp(12)), width=dp(0.75))
                for offset in (-3, 3):
                    for direction in (-1, 1):
                        Line(points=[x + dp(offset), y + dp(6 * direction),
                                     x + dp(offset), y + dp(10 * direction)], width=dp(0.75))
                        Line(points=[x + dp(6 * direction), y + dp(offset),
                                     x + dp(10 * direction), y + dp(offset)], width=dp(0.75))
            elif self.variant == "boards":
                Line(rectangle=(x - dp(10), y - dp(7), dp(16), dp(14)), width=dp(0.8))
                Line(points=[x - dp(6), y + dp(10), x + dp(10), y + dp(10),
                             x + dp(10), y - dp(4)], width=dp(0.8))
                for offset in (-3, 3):
                    Line(points=[x - dp(6), y + dp(offset), x + dp(2), y + dp(offset)],
                         width=dp(0.8))
            elif self.variant == "options":
                for row, offset in ((-7, -4), (0, 4), (7, -1)):
                    Line(points=[x - dp(10), y + dp(row), x + dp(10), y + dp(row)],
                         width=dp(0.75))
                    Line(rectangle=(x + dp(offset - 2), y + dp(row - 3), dp(4), dp(6)),
                         width=dp(0.75))
            elif self.variant == "close":
                Line(points=[x - dp(7), y - dp(7), x + dp(7), y + dp(7)], width=dp(0.9))
                Line(points=[x - dp(7), y + dp(7), x + dp(7), y - dp(7)], width=dp(0.9))
        for instruction in self.canvas.after.children:
            if isinstance(instruction, Line):
                instruction.force_custom_drawing_method = True


class TouchPopup(Popup):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = self.children[0]
        native_title = next(widget for widget in layout.children if isinstance(widget, Label))
        index = layout.children.index(native_title)
        layout.remove_widget(native_title)
        self.title_label = Label(
            text=self.title, font_size=self.title_size, font_name=self.title_font,
            color=self.title_color, halign=self.title_align, valign="middle",
            shorten=True, shorten_from="center", max_lines=1,
        )
        self.title_label.bind(width=lambda widget, width: setattr(
            widget, "text_size", (max(0, width - dp(16)), None),
        ))
        self.bind(title=self.title_label.setter("text"),
                  title_size=self.title_label.setter("font_size"),
                  title_font=self.title_label.setter("font_name"),
                  title_color=self.title_label.setter("color"),
                  title_align=self.title_label.setter("halign"))
        self.header = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        self.header.add_widget(self.title_label)
        self.close_button = StatusIcon(lambda _: self.dismiss())
        self.close_button.set_status("close", TEXT)
        self.header.add_widget(self.close_button)
        layout.add_widget(self.header, index=index)


class Panel(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*PANEL)
            self.background = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(10)])
        self.bind(pos=self._resize, size=self._resize)

    def _resize(self, *_):
        self.background.pos, self.background.size = self.pos, self.size


class TouchSlider(Slider):
    dragging = False

    def on_touch_down(self, touch):
        if not self.disabled and self.collide_point(*touch.pos) and not touch.is_mouse_scrolling:
            self.dragging = True
        return super().on_touch_down(touch)

    def on_touch_up(self, touch):
        handled = super().on_touch_up(touch)
        if touch.grab_current is self:
            self.dragging = False
        return handled


class ParameterControl(Panel):
    def __init__(self, app: "PedalboardApp", plugin: Plugin, parameter: Parameter):
        super().__init__(orientation="vertical", padding=dp(12), spacing=dp(3),
                         size_hint_y=None, height=dp(132))
        self.app, self.instance, self.parameter = app, plugin.instance, parameter
        self.updating = False
        self.add_widget(label(parameter.name, size=17, halign="left", size_hint_y=None,
                              height=dp(25)))
        self.value_label = label(size=21, halign="left", size_hint_y=None, height=dp(29))
        self.add_widget(self.value_label)
        self.control = None
        if parameter.choices:
            self.control = Spinner(
                values=[text for _, text in parameter.choices],
                font_size=dp(17), background_normal="", background_color=(0.13, 0.17, 0.21, 1),
            )
            self.control.bind(text=self._choice)
        elif parameter.toggled:
            self.control = button("", self._toggle, color=(0.13, 0.17, 0.21, 1))
        else:
            self.control = TouchSlider(
                min=0, max=1, cursor_size=(dp(32), dp(32)),
                value_track=True, value_track_color=ACCENT,
                padding=dp(18),
            )
            self.control.bind(value=self._slide)
        self.add_widget(self.control)
        self.refresh(plugin, True)

    def _send(self, value: float):
        if not self.updating and self.app.state.ready:
            self.value_label.text = self.parameter.format(value)
            self.app.backend.set_parameter(self.instance, self.parameter.symbol, value)

    def _slide(self, _, value):
        self._send(self.parameter.from_normalized(value))

    def _choice(self, _, text):
        for value, name in self.parameter.choices:
            if name == text:
                self._send(value)
                return

    def _toggle(self, _):
        plugin = self.app.state.plugins[self.instance]
        current = plugin.displayed_value(self.parameter.symbol)
        self._send(self.parameter.minimum if current > self.parameter.minimum
                   else self.parameter.maximum)

    def refresh(self, plugin: Plugin, ready: bool):
        value = plugin.displayed_value(self.parameter.symbol)
        self.control.disabled = not ready
        if isinstance(self.control, TouchSlider) and not ready:
            self.control.dragging = False
        if isinstance(self.control, TouchSlider) and self.control.dragging:
            return
        self.updating = True
        self.value_label.text = self.parameter.format(value)
        if self.parameter.choices:
            self.control.text = self.parameter.format(value)
        elif self.parameter.toggled:
            self.control.text = self.parameter.format(value)
        else:
            self.control.value = self.parameter.to_normalized(value)
        self.updating = False


class EffectCard(Panel):
    def __init__(self, app: "PedalboardApp", plugin: Plugin):
        super().__init__(orientation="vertical", padding=dp(12), spacing=dp(8),
                         size_hint_y=None, height=dp(132))
        self.instance = plugin.instance
        self.open = button(plugin.name, lambda _: app.show_plugin(plugin.instance))
        self.open.color = CATEGORIES.get(plugin.category, ACCENT)
        self.add_widget(self.open)
        self.bypass = button("", lambda _: app.toggle_bypass(plugin.instance),
                             size_hint_y=None, height=dp(48))
        self.add_widget(self.bypass)
        self.refresh(plugin, app.state.ready)

    def refresh(self, plugin: Plugin, ready: bool):
        self.open.text = f"{plugin.name}\n{plugin.category.upper()}"
        self.bypass.disabled = not ready
        self.bypass.text = "BYPASSED" if plugin.displayed_bypass else "ACTIVE"
        self.bypass.background_color = (0.15, 0.18, 0.22, 1) if plugin.displayed_bypass else (
            0.10, 0.32, 0.29, 1
        )


class BoardGraph(FloatLayout):
    def __init__(self, app: "PedalboardApp"):
        positions = graph_positions(app.state)
        width = max((column for column, _ in positions.values()), default=0) * dp(210) + dp(182)
        height = max((row for _, row in positions.values()), default=0) * dp(154) + dp(128)
        super().__init__(size_hint=(None, None),
                         size=(max(width, app.scroll.width), max(height, app.scroll.height)))
        self.app = app
        self.nodes = {}
        self.links = []
        coordinates = {
            node: (dp(16) + column * dp(210), self.height - dp(112) - row * dp(154))
            for node, (column, row) in positions.items()
        }
        ports = app.state.all_ports
        self._lines = []
        self._coordinates = coordinates
        self._link_positions = []
        groups = {}
        for edge in app.state.connections:
            owners = (port_owner(app.state, edge[0]), port_owner(app.state, edge[1]))
            groups.setdefault(owners, []).append(edge)
        for (source, target), edges in groups.items():
            sx, sy = coordinates[source]
            tx, ty = coordinates[target]
            middle = (sx + dp(150) + tx) / 2
            for index, edge in enumerate(edges):
                kind = ports[edge[0]].kind if edge[0] in ports else "unknown"
                color = {"audio": ACCENT, "midi": (0.96, 0.42, 0.60, 1),
                         "cv": WARNING}.get(kind, MUTED)
                offset = (index - (len(edges) - 1) / 2) * dp(8)
                end_y = ty + dp(48) + offset
                points = [sx + dp(150), sy + dp(48) + offset,
                          middle, sy + dp(48) + offset, middle, end_y,
                          tx, end_y, tx - dp(8), end_y + dp(5),
                          tx, end_y, tx - dp(8), end_y - dp(5)]
                with self.canvas.before:
                    Color(*color)
                    line = Line(points=points, width=dp(1.5))
                self._lines.append((line, points))
            link = button("+" if len(edges) == 1 else f"+{len(edges)}",
                          lambda _, edges=tuple(edges): app.show_link_group(edges),
                          color=(0.10, 0.24, 0.24, 1), size_hint=(None, None),
                          size=(dp(44), dp(44)),
                          pos=(middle - dp(22), (sy + ty) / 2 + dp(26)))
            self.links.append(link)
            self._link_positions.append(link.pos[:])
            self.add_widget(link)
        for node, position in coordinates.items():
            if node in app.state.plugins:
                action = lambda _, node=node: app.show_plugin(node)
            else:
                action = lambda _, node=node: app.show_endpoint(node)
            tile = button("", action, size_hint=(None, None),
                          size=(dp(150), dp(96)), pos=position)
            tile.font_size = dp(14)
            self.nodes[node] = tile
            self.add_widget(tile)
        if not positions:
            self.add_widget(label("Empty board\nTap Add pedal to get started", size=20))
        self.bind(pos=self._move)
        self.refresh(app.state)

    def _move(self, *_):
        for node, tile in self.nodes.items():
            x, y = self._coordinates[node]
            tile.pos = self.x + x, self.y + y
        for link, (x, y) in zip(self.links, self._link_positions):
            link.pos = self.x + x, self.y + y
        for line, points in self._lines:
            line.points = [
                value + (self.x if index % 2 == 0 else self.y)
                for index, value in enumerate(points)
            ]

    def refresh(self, state: State):
        pair = stereo_output_pair(state)
        for node, tile in self.nodes.items():
            plugin = state.plugins.get(node)
            if plugin is not None:
                routed = any(node == port_owner(state, path)
                             for edge in state.connections for path in edge)
                status = "BYPASSED" if plugin.displayed_bypass else "ACTIVE" if routed else "UNCONNECTED"
                tile.text = f"{plugin.name}\n{status}"
                tile.color = CATEGORIES.get(plugin.category, ACCENT)
            else:
                port = state.hardware_ports.get(node)
                tile.text = f"{hardware_name(port)}\n{port.kind.upper()}" if port else "Unavailable I/O"
                if pair and node in pair:
                    side = "Left" if node == pair[0] else "Right"
                    tile.text = f"{hardware_name(port)} ({side})\nAUDIO"
                tile.disabled = not state.ready or port is None
        for link in self.links:
            link.disabled = not state.ready


class PedalboardApp(App):
    title = "Depeche MODEP"

    def __init__(self, backend_name: str = "mock", server: Optional[str] = None, **kwargs):
        super().__init__(**kwargs)
        self.state = State("MOCK" if backend_name == "mock" else "MODEP")
        self._snapshot_lock = threading.Lock()
        self._snapshot: Optional[State] = None
        self._refresh_trigger = Clock.create_trigger(self._refresh, 0)
        if backend_name == "mock":
            self.backend: Backend = MockBackend(self._receive)
        else:
            if server is None:
                raise ValueError("A MODEP server URL is required")
            self.backend = ModepBackend(server, self._receive)
        self.selected: Optional[str] = None
        self.view = "board"
        self.editor_return_view = "board"
        self.signature = None
        self.cards: Dict[str, EffectCard] = {}
        self.controls: Dict[str, ParameterControl] = {}
        self.plugin_bypass: Optional[Button] = None
        self.board_popup: Optional[Popup] = None
        self.preset_popup: Optional[Popup] = None
        self.preset_signature = None
        self.preset_page = 0
        self.preset_page_count = 1
        self.parameter_page = 0
        self.page_size = 4
        self.page_count = 1
        self._editor_key: Optional[Tuple[str, str, str]] = None
        self.graph: Optional[BoardGraph] = None
        self.catalog_popup: Optional[Popup] = None
        self.catalog_signature = None
        self._catalog_edge: Optional[Tuple[str, str]] = None
        self.recovery_action: Optional[str] = None
        self._catalog_edges = ()
        self._catalog_source = None
        self._catalog_target = None
        self._catalog_unconnected = False
        self._pending_request = None
        self._pending_popup = None
        self._route_popups = []

    def build(self):
        Window.clearcolor = BACKGROUND
        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        self.header = BoxLayout(size_hint_y=None, height=dp(60), spacing=dp(8))
        self.title_area = BoxLayout(orientation="vertical")
        self.heading = label(size=23, halign="left", valign="middle", bold=True,
                             shorten=True, shorten_from="right", max_lines=1)
        self.title_area.add_widget(self.heading)
        self.editor_heading = label(size=13, halign="left", valign="middle",
                                    size_hint_y=None, height=dp(16),
                                    shorten=True, shorten_from="right", max_lines=1)
        self.header.add_widget(self.title_area)
        self.save_button = StatusIcon(lambda _: self.show_save())
        self.header.add_widget(self.save_button)
        self.status_row = BoxLayout(size_hint_x=None, width=dp(44), spacing=dp(6))
        self.connection_indicator = StatusIcon(lambda _: self.show_connection_status())
        self.jack_load_label = StatusIcon(with_value=True)
        self.xruns_label = StatusIcon(with_value=True)
        self.notice = label(size=13, color=MUTED, halign="left", valign="middle",
                            size_hint_y=None, height=dp(16), max_lines=1,
                            shorten=True, shorten_from="right")
        self.header.add_widget(self.status_row)
        self.boards_button = StatusIcon(self._header_action)
        self.header.add_widget(self.boards_button)
        root.add_widget(self.header)
        self.scroll = ScrollView(do_scroll_x=False)
        self.content = GridLayout(cols=2, spacing=dp(10), size_hint_y=None)
        self.content.bind(minimum_height=self.content.setter("height"))
        self.scroll.add_widget(self.content)
        root.add_widget(self.scroll)
        self.footer = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        self.effects_button = button("Effects", lambda _: self._back_action())
        self.routes_button = button("Pedalboard", lambda _: self._footer_action())
        self.add_button = button("Add pedal", lambda _: self.show_add_choices())
        self.connect_button = button("Advanced", lambda _: self.show_connections())
        self.reconnect_button = StatusIcon(lambda _: self.backend.reconnect())
        self.reconnect_button.set_status("retry", TEXT)
        self.previous_button = button("Previous", lambda _: self.change_parameter_page(-1))
        self.next_button = button("Next", lambda _: self.change_parameter_page(1))
        self.presets_button = button("Presets", lambda _: self.show_presets())
        self.page_label = label(size=16, halign="center", valign="middle",
                                size_hint_x=None, width=dp(74))
        self.drop_button = None
        if isinstance(self.backend, MockBackend):
            self.drop_button = button("Drop link", lambda _: self.backend.simulate_disconnect())
        root.add_widget(self.footer)
        self.scroll.bind(size=lambda *_: self._render())
        self._render()
        return root

    def on_start(self):
        self.backend.start()

    def on_stop(self):
        self.backend.stop()

    def _receive(self, snapshot: State):
        with self._snapshot_lock:
            self._snapshot = snapshot
        self._refresh_trigger()

    def _refresh(self, _):
        with self._snapshot_lock:
            snapshot, self._snapshot = self._snapshot, None
        if snapshot is None:
            return
        previous_bundle = self.state.bundle
        self.state = snapshot
        if self.state.bundle != previous_bundle:
            for popup in self._route_popups[:]:
                popup.dismiss()
        if self.board_popup is not None and self.state.bundle != previous_bundle:
            self.board_popup.dismiss()
        if self.selected not in self.state.plugins:
            self.selected = None
            if self.view == "plugin":
                self.view = self.editor_return_view
        self._render()

    def _render(self):
        plugin = self.state.plugins.get(self.selected)
        editing = self.view == "plugin" and plugin is not None
        self.content.cols = 1 if self.view == "board" or self.scroll.width < dp(520) else 2
        control_height = min(dp(132), self.scroll.height)
        if editing:
            key = (self.state.bundle, plugin.instance, plugin.uri)
            if key != self._editor_key:
                self.parameter_page = 0
            self._editor_key = key
            rows = 2 if self.scroll.height >= dp(274) else 1
            capacity = self.content.cols * rows
            if capacity != self.page_size:
                self.parameter_page = self.parameter_page * self.page_size // capacity
                self.page_size = capacity
            self.page_count = max(1, (len(plugin.parameters) + self.page_size - 1) // self.page_size)
            self.parameter_page = min(self.parameter_page, self.page_count - 1)
        else:
            self._editor_key = None
            self.parameter_page = 0
        self.scroll.do_scroll_y = not editing
        self.scroll.do_scroll_x = self.view == "board"
        self.scroll.bar_width = 0 if editing else dp(2)
        self.heading.text = self.state.title or "Current pedalboard"
        self.editor_heading.text = plugin.name if editing else ""
        saved = bool(self.state.bundle) and not self.state.modified
        self.save_button.set_status("saved" if saved else "unsaved", ACCENT if saved else WARNING)
        self.boards_button.disabled = not self.state.ready
        self.boards_button.set_status("options" if editing else "boards", TEXT)
        self.effects_button.text = "Back" if self.view == "plugin" else "Effects"
        self.routes_button.disabled = False
        self.routes_button.text = "Pedalboard"
        for action in (self.add_button, self.connect_button, self.save_button):
            action.disabled = not self.state.ready
        narrow = self.scroll.width < dp(600)
        self.previous_button.text = "Prev" if narrow else "Previous"
        self.routes_button.font_size = dp(14) if editing and narrow else dp(17)
        self.presets_button.font_size = dp(14) if narrow else dp(17)
        self.presets_button.disabled = (
            plugin is None or not editing or not self.state.ready
            or self.state.resync_required or not plugin.metadata_loaded
        )
        self.page_label.text = f"{self.parameter_page + 1} of {self.page_count}"
        self.previous_button.disabled = self.parameter_page == 0
        self.next_button.disabled = self.parameter_page + 1 >= self.page_count
        self._render_status()
        signature = (
            self.view, self.selected,
            tuple((item.instance, item.uri, item.name, item.metadata_loaded,
                   tuple(item.parameters.values()))
                  for item in self.state.plugins.values()),
            (tuple(self.state.connections), tuple(self.state.hardware_ports.values()),
             tuple(item.ports for item in self.state.plugins.values()),
             tuple(self.scroll.size)) if self.view == "board" else (),
            (self.parameter_page, self.page_size, control_height) if editing else None,
        )
        if signature != self.signature:
            self.signature = signature
            self._rebuild()
        for instance, card in self.cards.items():
            card.refresh(self.state.plugins[instance], self.state.ready)
        if self.graph is not None:
            self.graph.refresh(self.state)
        if plugin is not None:
            for control in self.controls.values():
                control.refresh(plugin, self.state.ready)
            if self.plugin_bypass is not None:
                self.plugin_bypass.disabled = not self.state.ready
                self.plugin_bypass.text = "BYPASSED" if plugin.displayed_bypass else "ACTIVE"
        if self.board_popup is not None and not self.state.ready:
            self.board_popup.dismiss()
        if self.preset_popup is not None:
            self._preset_choices()
        if self.catalog_popup is not None:
            catalog_signature = (
                tuple(self.state.catalog), self.state.catalog_loading, self.state.ready,
                self.state.error,
            )
            if catalog_signature != self.catalog_signature:
                self.catalog_signature = catalog_signature
                self._catalog_choices()
        if self._pending_request is not None and not self.state.ready:
            self._inspection_interrupted = True
            self._inspect_message.text = "Disconnected or busy. Retry when connected, or close this dialog."
            self._inspect_retry.disabled = True
        elif self._pending_request is not None and self._inspection_interrupted:
            self._inspect_message.text = "Connection restored. Tap Retry to read the pedal information again."
            self._inspect_retry.disabled = False
        elif (self._pending_request is not None
                and self.state.plugin_info_request == self._pending_request
                and not self.state.plugin_info_loading):
            if self.state.plugin_info_error:
                self._inspect_message.text = self.state.plugin_info_error
                self._inspect_retry.disabled = not self.state.ready
            elif self.state.plugin_info is not None:
                plugin = self.state.plugin_info
                edges, source, target, unconnected, destinations = self._pending_context
                self._pending_request = None
                self._pending_popup.dismiss()
                self._place_plugin(plugin, edges, source, target, unconnected, destinations)

    def _rebuild(self):
        self.content.clear_widgets()
        self.cards.clear()
        self.controls.clear()
        self.plugin_bypass = None
        self.graph = None
        self.content.size_hint_x = None if self.view == "board" else 1
        self.footer.clear_widgets()
        if self.view == "plugin":
            footer_widgets = (
                self.effects_button, self.routes_button, self.presets_button, self.previous_button,
                self.page_label, self.next_button,
            )
        elif self.view == "board":
            footer_widgets = [
                self.effects_button, self.add_button, self.connect_button,
            ]
        else:
            footer_widgets = [self.effects_button, self.routes_button]
            if self.drop_button is not None:
                footer_widgets.append(self.drop_button)
        for widget in footer_widgets:
            self.footer.add_widget(widget)
        if self.view == "board":
            self.graph = BoardGraph(self)
            self.content.width = self.graph.width
            self.content.add_widget(self.graph)
        elif self.view == "plugin" and self.selected in self.state.plugins:
            plugin = self.state.plugins[self.selected]
            self.plugin_bypass = self.routes_button
            start = self.parameter_page * self.page_size
            parameters = list(plugin.parameters.values())[start:start + self.page_size]
            for parameter in parameters:
                control = ParameterControl(self, plugin, parameter)
                control.height = min(dp(132), self.scroll.height)
                self.controls[parameter.symbol] = control
                self.content.add_widget(control)
            if not plugin.parameters:
                self.content.add_widget(label(
                    "No supported controls.\nUse MODEP's web UI for custom plugin features.",
                    size=16, size_hint_y=None, height=dp(100),
                ))
        else:
            for plugin in sorted(self.state.plugins.values(), key=lambda item: (item.y, item.x)):
                card = EffectCard(self, plugin)
                self.cards[plugin.instance] = card
                self.content.add_widget(card)
            if not self.state.plugins:
                self.content.add_widget(label(
                    "No effects loaded.\nChoose a pedalboard when connected.",
                    size=18, size_hint_y=None, height=dp(150),
                ))
        self.scroll.scroll_y = 1

    def _render_status(self):
        self.recovery_action = None
        if not self.state.connected:
            pending = self.state.loading or self.state.status == "Starting"
            self.connection_indicator.set_status("pending" if pending else "offline",
                                                 WARNING if pending else ERROR)
            if not pending:
                self.recovery_action = "Retry"
        elif self.state.resync_required:
            self.connection_indicator.set_status("resync", WARNING)
            if not self.state.loading and not self.state.editing:
                self.recovery_action = "Resync"
        elif self.state.loading:
            self.connection_indicator.set_status("pending", WARNING)
        elif self.state.backend == "MOCK":
            self.connection_indicator.set_status("demo", CATEGORIES["Delay"])
        else:
            self.connection_indicator.set_status("online", ACCENT)
        live_stats = self.state.connected and not self.state.loading
        self.jack_load_label.text = (
            f"{self.state.cpu:.0f}%" if live_stats and self.state.cpu is not None else "--"
        )
        self.xruns_label.text = (
            str(self.state.xruns) if live_stats and self.state.xruns is not None else "--"
        )
        for metric, variant in ((self.jack_load_label, "load"), (self.xruns_label, "xruns")):
            metric.set_status(variant, MUTED)
            metric.width = dp(max(44, 32 + len(metric.text) * 8))
            metric.color = MUTED if metric.text == "--" else TEXT
        if self.state.error:
            info = self.state.error.removeprefix("MODEP ")
        elif not self.state.connected:
            info = "Connecting..." if self.state.loading or self.state.status == "Starting" else ""
        elif self.state.loading:
            info = "Loading pedalboard..."
        elif self.state.editing:
            info = "Applying changes..."
        elif self.state.backend == "MOCK":
            info = "Demo / no audio"
        else:
            info = ""
        self.notice.text = info
        self.notice.color = WARNING if self.state.error else MUTED
        title_widgets = [self.heading]
        if self.editor_heading.text:
            title_widgets.append(self.editor_heading)
        if info:
            title_widgets.append(self.notice)
        if list(reversed(self.title_area.children)) != title_widgets:
            self.title_area.clear_widgets()
            for widget in title_widgets:
                self.title_area.add_widget(widget)
        widgets = [self.connection_indicator]
        if self.state.connected and self.state.backend != "MOCK":
            widgets.extend((self.jack_load_label, self.xruns_label))
        self.reconnect_button.disabled = self.recovery_action is None
        if self.recovery_action is not None:
            widgets.append(self.reconnect_button)
        self.status_row.width = sum(widget.width for widget in widgets) + dp(6) * (len(widgets) - 1)
        if list(reversed(self.status_row.children)) != widgets:
            self.status_row.clear_widgets()
            for widget in widgets:
                self.status_row.add_widget(widget)

    def show_connection_status(self):
        if not self.state.connected:
            pending = self.state.loading or self.state.status == "Starting"
            status = "Connecting automatically" if pending else "Disconnected; retrying automatically"
        elif self.state.resync_required:
            status = "Connected, but state needs resynchronization"
        elif self.state.loading:
            status = "Connected; loading pedalboard"
        elif self.state.backend == "MOCK":
            status = "Offline demo; no audio processing"
        else:
            status = "Connected"
        content = BoxLayout(orientation="vertical", spacing=dp(12))
        details = status
        if self.state.connected and self.state.backend != "MOCK":
            details += f"\nJACK load: {self.jack_load_label.text} / xruns: {self.xruns_label.text}"
        details += "\nJACK load is audio processing load, not overall CPU usage.\n" \
                   "xruns counts audio buffer underruns/overruns; zero is ideal."
        if self.state.error:
            details += "\n\n" + self.state.error
        sent = any(plugin.sent for plugin in self.state.plugins.values())
        if sent:
            details += "\n\nParameter values show your requested settings; direct acknowledgments " \
                       "are not provided. Resync rereads the current control state."
        scroll = ScrollView(do_scroll_x=False)
        details_label = Label(text=details, font_size=dp(16), color=TEXT,
                              halign="left", valign="top", size_hint_y=None)
        details_label.bind(
            width=lambda widget, width: setattr(widget, "text_size", (width, None)),
            texture_size=lambda widget, size: setattr(widget, "height", size[1]),
        )
        scroll.add_widget(details_label)
        content.add_widget(scroll)
        popup = TouchPopup(title="Connection and audio status", content=content, size_hint=(0.94, 0.94))
        action = self.recovery_action or ("Resync" if sent and self.state.ready else None)
        if action is not None:
            actions = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
            actions.add_widget(button(action, lambda _: (popup.dismiss(), self.backend.reconnect())))
            content.add_widget(actions)
        popup.open()

    def _port_name(self, port: str) -> str:
        return port_label(self.state, port)

    def show_effects(self):
        self.view, self.selected = "effects", None
        self._render()

    def show_plugin(self, instance: str):
        self.parameter_page = 0
        if self.view != "plugin":
            self.editor_return_view = self.view
        self.view, self.selected = "plugin", instance
        self._render()

    def change_parameter_page(self, direction: int):
        if self.view != "plugin":
            return
        page = max(0, min(self.page_count - 1, self.parameter_page + direction))
        if page != self.parameter_page:
            self.parameter_page = page
            self._render()

    def show_board(self):
        self.view, self.selected = "board", None
        self._render()

    def _back_action(self):
        if self.view == "plugin" and self.editor_return_view == "board":
            self.show_board()
        else:
            self.show_effects()

    def _footer_action(self):
        if self.view == "plugin" and self.selected is not None:
            self.toggle_bypass(self.selected)
        else:
            self.show_board()

    def toggle_bypass(self, instance: str):
        if self.state.ready:
            plugin = self.state.plugins[instance]
            self.backend.set_parameter(instance, ":bypass", float(not plugin.displayed_bypass))

    def show_presets(self):
        plugin = self.state.plugins.get(self.selected)
        if plugin is None or self.view != "plugin":
            return
        if self.preset_popup is not None:
            self.preset_popup.dismiss()
        popup, self.preset_choices = self._choices_popup(f"{plugin.name} presets")
        self.preset_popup = popup
        self._preset_context = (self.state.bundle, plugin.instance, plugin.uri)
        self.preset_signature = None
        self.preset_page = 0
        self.preset_search = TextInput(
            hint_text="Search presets", multiline=False, font_size=dp(17),
            size_hint_y=None, height=dp(48),
        )
        self.preset_message = wrapped_label(size=15)
        popup.content.add_widget(self.preset_search, index=1)
        popup.content.add_widget(self.preset_message, index=2)
        navigation = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        self.preset_previous = button("Previous", lambda _: self._change_preset_page(-1))
        self.preset_next = button("Next", lambda _: self._change_preset_page(1))
        self.preset_page_label = label(size=15)
        for widget in (self.preset_previous, self.preset_page_label, self.preset_next):
            navigation.add_widget(widget)
        popup.content.add_widget(navigation)
        def search_changed(*_):
            self.preset_page = 0
            self._preset_choices()
        self.preset_search.bind(text=search_changed)
        popup.bind(on_dismiss=lambda _: setattr(self, "preset_popup", None))
        self._track_route_popup(popup)
        self._preset_choices()
        popup.open()

    def _preset_choices(self):
        if self.preset_popup is None:
            return
        bundle, instance, uri = self._preset_context
        plugin = self.state.plugins.get(instance)
        if (self.state.bundle != bundle or self.view != "plugin" or self.selected != instance
                or plugin is None or plugin.uri != uri):
            self.preset_popup.dismiss()
            return
        signature = (
            plugin.presets, plugin.preset, self.state.ready, self.state.resync_required,
            self.preset_search.text, self.preset_page,
        )
        if signature == self.preset_signature:
            return
        self.preset_signature = signature
        available = self.state.ready and not self.state.resync_required
        if self.state.resync_required:
            self.preset_message.text = "Resync required. Close this list and tap Resync before loading presets."
        elif not self.state.ready:
            self.preset_message.text = "Disconnected or busy. Reconnect before loading a preset."
        else:
            name = next((preset.name for preset in plugin.presets if preset.uri == plugin.preset),
                        "Preset not in this list" if plugin.preset else "None reported")
            self.preset_message.text = f"Last selected: {name}\nLoading replaces this pedal's settings."
        self.preset_choices.clear_widgets()
        query = self.preset_search.text.casefold().strip()
        matches = sorted(
            (preset for preset in plugin.presets
             if query in (preset.name + " " + preset.uri).casefold()),
            key=lambda preset: (preset.name.casefold(), preset.uri),
        )
        self.preset_page_count = max(1, (len(matches) + PRESET_PAGE_SIZE - 1) // PRESET_PAGE_SIZE)
        self.preset_page = min(self.preset_page, self.preset_page_count - 1)
        self.preset_signature = signature[:-1] + (self.preset_page,)
        self.preset_page_label.text = f"{self.preset_page + 1} of {self.preset_page_count}"
        self.preset_previous.disabled = self.preset_page == 0
        self.preset_next.disabled = self.preset_page + 1 >= self.preset_page_count
        start = self.preset_page * PRESET_PAGE_SIZE
        for preset in matches[start:start + PRESET_PAGE_SIZE]:
            choice = button(
                preset.name, lambda _, preset=preset: self._choose_preset(instance, preset),
                size_hint_y=None, height=dp(60),
            )
            choice.disabled = not available
            self.preset_choices.add_widget(choice)
        if not self.preset_choices.children:
            self.preset_choices.add_widget(wrapped_label(
                "No presets exposed by MODEP. Install or save LV2 presets in MODEP, then Resync. "
                "Raw DX7 cartridge import is not supported here."
                if not plugin.presets else "No matching presets.",
            ))
        self.preset_choices.parent.scroll_y = 1

    def _change_preset_page(self, direction):
        self.preset_page = max(0, min(self.preset_page_count - 1, self.preset_page + direction))
        self._preset_choices()

    def _choose_preset(self, instance, preset):
        if self.preset_popup is None:
            return
        if not self.state.ready or self.state.resync_required:
            self._preset_choices()
            return
        self.preset_popup.dismiss()
        self._confirm(
            "Load preset",
            f"Load {preset.name}? This replaces the selected pedal's settings and can change "
            "or interrupt sound. Unsaved settings for this pedal will be lost.",
            lambda: self.backend.load_preset(instance, preset.uri),
        )

    def _header_action(self, _):
        if self.view != "plugin":
            self.show_boards(None)
            return
        instance = self.selected
        popup, choices = self._choices_popup("Pedal options")
        choices.add_widget(button(
            "Connections", lambda _: (popup.dismiss(), self.show_connections(instance)),
            size_hint_y=None, height=dp(60),
        ))
        choices.add_widget(button(
            "Remove pedal", lambda _: (
                popup.dismiss(), self._confirm(
                    "Remove pedal",
                    "Remove this pedal and all its connections? This can interrupt audio. "
                    "Surrounding pedals will NOT be automatically reconnected.",
                    lambda: self.backend.remove_plugin(instance),
                ),
            ), size_hint_y=None, height=dp(60), color=(0.35, 0.15, 0.12, 1),
        ))
        popup.open()

    def _choices_popup(self, title):
        content = BoxLayout(orientation="vertical", spacing=dp(8))
        scroll = ScrollView(do_scroll_x=False)
        choices = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        choices.bind(minimum_height=choices.setter("height"))
        scroll.add_widget(choices)
        content.add_widget(scroll)
        popup = TouchPopup(title=title, content=content, size_hint=(0.94, 0.94))
        return popup, choices

    def _style_route_title(self, popup, prefix, route):
        title_label = popup.title_label
        popup.title = f"{prefix}: {route}"
        title_label.markup = True
        title_label.shorten = True
        title_label.shorten_from = "center"
        title_label.max_lines = 1
        title_label.text = f"{prefix}: [b]{escape_markup(route)}[/b]"

    def _confirm(self, title, message, action, *, route=None):
        bundle = self.state.bundle
        content = BoxLayout(orientation="vertical", spacing=dp(12))
        message_label = wrapped_label(message, size=17)
        scroll = ScrollView(do_scroll_x=False)
        scroll.add_widget(message_label)
        content.add_widget(scroll)
        buttons = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        popup = TouchPopup(title=title, content=content, size_hint=(0.92, 0.85))
        if route is not None:
            self._style_route_title(popup, title, route)
        def confirmed(_):
            if self.state.bundle != bundle:
                message_label.text = "The pedalboard changed. Close and choose the action again."
                return
            if not self.state.ready:
                message_label.text = "Disconnected or busy. Close and reconnect before editing."
                return
            popup.dismiss()
            action()

        buttons.add_widget(button("Confirm", confirmed))
        content.add_widget(buttons)
        self._track_route_popup(popup)
        popup.open()

    def _track_route_popup(self, popup):
        self._route_popups.append(popup)
        popup.bind(on_dismiss=lambda _: self._route_popups.remove(popup)
                   if popup in self._route_popups else None)

    def show_add_choices(self):
        tails = [edge for edge in self.state.connections
                 if edge[1] in self.state.hardware_ports
                 and self.state.hardware_ports[edge[1]].kind == "audio"]
        pair = stereo_output_pair(self.state)
        if pair and tails:
            popup, choices = self._choices_popup("Where should the pedal go?")
            sources = ({edge[0] for edge in tails if edge[1] in pair}
                       or {edge[0] for edge in tails})
            source = next(iter(sources)) if len(sources) == 1 else None

            def choose(destinations):
                edges = tuple(edge for edge in tails if edge[1] in destinations)
                popup.dismiss()
                self.show_catalog(edges=edges, source=source, destinations=destinations)

            for name, destinations in (("Stereo (L+R)", pair),
                                      ("Mono left", (pair[0],)),
                                      ("Mono right", (pair[1],))):
                choices.add_widget(button(
                   name, lambda _, destinations=destinations: choose(destinations),
                   size_hint_y=None, height=dp(60),
                ))
            for edge in tails:
                if edge[1] not in pair:
                   choices.add_widget(button(
                       f"Before {self._port_name(edge[1])}",
                       lambda _, edge=edge: (popup.dismiss(), self.show_catalog(edge)),
                       size_hint_y=None, height=dp(60),
                   ))
            choices.add_widget(button("Start a new signal path",
                                     lambda _: (popup.dismiss(), self.show_catalog()),
                                     size_hint_y=None, height=dp(60)))
            self._track_route_popup(popup)
            popup.open()
        elif len(tails) == 1:
            self.show_catalog(tails[0])
        elif not tails:
            self.show_catalog()
        else:
            popup, choices = self._choices_popup("Where should the pedal go?")
            for edge in tails:
                choices.add_widget(button(
                    f"Before {self._port_name(edge[1])}",
                    lambda _, edge=edge: (popup.dismiss(), self.show_catalog(edge)),
                    size_hint_y=None, height=dp(60),
                ))
            choices.add_widget(button("Start a new signal path",
                                      lambda _: (popup.dismiss(), self.show_catalog()),
                                      size_hint_y=None, height=dp(60)))
            self._track_route_popup(popup)
            popup.open()

    def show_catalog(self, edge=None, *, edges=(), source=None, target=None, unconnected=False,
                     destinations=()):
        if not self.state.ready:
            return
        self._catalog_edge = edge
        self._catalog_edges = (edge,) if edge is not None else tuple(edges)
        self._catalog_source, self._catalog_target = source, target
        self._catalog_unconnected = unconnected
        self._catalog_destinations = tuple(destinations)
        content = BoxLayout(orientation="vertical", spacing=dp(8))
        self.catalog_search = TextInput(
            hint_text="Search installed plugins or categories", multiline=False,
            size_hint_y=None, height=dp(52), font_size=dp(17),
        )
        self.catalog_search.bind(text=lambda *_: self._catalog_choices())
        content.add_widget(self.catalog_search)
        self.catalog_message = label(size=14, size_hint_y=None, height=dp(42))
        content.add_widget(self.catalog_message)
        scroll = ScrollView(do_scroll_x=False)
        self.catalog_choices = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        self.catalog_choices.bind(minimum_height=self.catalog_choices.setter("height"))
        scroll.add_widget(self.catalog_choices)
        content.add_widget(scroll)
        popup = TouchPopup(title="Choose a pedal",
                          content=content, size_hint=(0.94, 0.94))
        self.catalog_popup = popup
        popup.bind(on_dismiss=lambda _: setattr(self, "catalog_popup", None))
        self._track_route_popup(popup)
        self._catalog_choices()
        popup.open()
        self.backend.refresh_catalog()

    def _catalog_choices(self):
        if self.catalog_popup is None:
            return
        self.catalog_choices.clear_widgets()
        self.catalog_message.text = (
            self.state.error or ("Loading installed plugins..." if self.state.catalog_loading else
                                 "Choose a pedal for the selected signal path."
                                 if self._catalog_edges else
                                 "Add without wiring (advanced)."
                                 if self._catalog_unconnected else
                                 "Choose a pedal; we'll help connect its signal path.")
        )
        query = self.catalog_search.text.casefold()
        for installed in sorted(self.state.catalog, key=lambda item: (item.category, item.name)):
            if query not in (installed.name + " " + installed.category).casefold():
                continue
            choice = button(
                installed.category + " / " + installed.name,
                lambda _, installed=installed: self._choose_plugin(installed),
                size_hint_y=None, height=dp(60),
            )
            choice.disabled = not self.state.ready or self.state.catalog_loading
            self.catalog_choices.add_widget(choice)
        if not self.catalog_choices.children and not self.state.catalog_loading:
            self.catalog_choices.add_widget(label(
                "No matching installed plugins", size_hint_y=None, height=dp(60),
            ))

    def _choose_plugin(self, installed):
        self._pending_context = (self._catalog_edges, self._catalog_source,
                                 self._catalog_target, self._catalog_unconnected,
                                 self._catalog_destinations)
        self.catalog_popup.dismiss()
        popup, choices = self._choices_popup(f"Connect {installed.name}")
        self._pending_popup = popup
        self._inspect_message = wrapped_label("Reading pedal information...")
        choices.add_widget(self._inspect_message)
        def inspect(_=None):
            self._inspection_interrupted = False
            self._inspect_message.text = "Reading pedal information..."
            self._inspect_retry.disabled = True
            self._pending_request = self.backend.inspect_plugin(installed.uri)
        self._inspect_retry = button("Retry", inspect, size_hint_y=None, height=dp(52))
        self._inspect_retry.disabled = True
        choices.add_widget(self._inspect_retry)
        popup.bind(on_dismiss=lambda _: setattr(self, "_pending_request", None))
        self._track_route_popup(popup)
        popup.open()
        inspect()

    def _place_plugin(self, plugin, edges, source=None, target=None, unconnected=False,
                      destinations=()):
        if not self.state.ready:
            popup, choices = self._choices_popup("Pedal unavailable")
            choices.add_widget(wrapped_label("Reconnect before adding a pedal."))
            self._track_route_popup(popup)
            popup.open()
            return
        if unconnected:
            self._confirm("Add unconnected pedal", f"Add {plugin.name} without a signal path?",
                          lambda: self.backend.add_plugin(plugin.uri))
            return
        if any(path not in self.state.hardware_ports
               or not self.state.hardware_ports[path].incoming
               or self.state.hardware_ports[path].kind != "audio"
               for path in destinations):
            self._output_problem(ValueError(
                "Hardware output changed. Close and choose the destination again."
            ))
            return
        if edges:
            try:
                kinds = [connection_ports(self.state, *edge)[0].kind for edge in edges]
            except ValueError as error:
                popup, choices = self._choices_popup("Signal path changed")
                choices.add_widget(wrapped_label(str(error)))
                self._track_route_popup(popup)
                popup.open()
                return
            incoming = [port for port in plugin.ports if port.incoming and port.kind == kinds[0]]
            outgoing = [port for port in plugin.ports if not port.incoming and port.kind == kinds[0]]
            if destinations and incoming and outgoing and len(set(kinds)) == 1:
                sources = {edge[0] for edge in edges}
                missing = [path for path in destinations if not any(edge[1] == path for edge in edges)]
                if missing and len(sources) != 1:
                    self._output_problem(ValueError(
                        "The unused output has more than one possible source. "
                        "Choose Mono left or Mono right, or use Advanced routing "
                        "to map these branches explicitly."
                    ))
                    return
                if len(sources) > 1 and len(incoming) == 1:
                    if len(destinations) == 2 and len(outgoing) == 1 and kinds[0] == "audio":
                        self._mono_stereo_choices(plugin, edges, destinations)
                        return
                    self._output_problem(ValueError(
                        "This pedal has one input, but the selected paths carry separate signals. "
                        "Choose Mono left or Mono right to change one channel, or tap a path's + "
                        "to insert on one branch. Stereo needs separate pedal inputs."
                    ))
                    return
                if len(sources) == 1 and len(incoming) == 1 and len(outgoing) == 1:
                    shared_source = next(iter(sources))
                    wiring = tuple(PluginWiring(
                        shared_source, incoming[0].path.rsplit("/", 1)[-1],
                        outgoing[0].path.rsplit("/", 1)[-1], path,
                        next((edge for edge in edges if edge[1] == path), None),
                    ) for path in destinations)
                    try:
                        plugin_connections(self.state, plugin, None, wiring)
                    except ValueError as error:
                        self._output_problem(error)
                        return
                    destination = "Stereo (L+R)" if len(destinations) == 2 else self._port_name(destinations[0])
                    self._confirm(
                        "Insert pedal",
                        "Only the chosen output paths change. Other outputs stay unchanged."
                        + ("\nThe pedal's mono output is sent to both left and right." if len(destinations) == 2 else "")
                        + "\nLive audio may briefly overlap or stop.",
                        lambda: self.backend.add_plugin(plugin.uri, wiring=wiring),
                        route=f"{self._port_name(shared_source)} > {plugin.name} > {destination}",
                    )
                    return
                self._placement_editor(plugin, edges, source, target,
                                       hardware_destinations=destinations)
                return
            if len(set(kinds)) == 1 and len(incoming) == 1 and outgoing:
                if len(edges) == 1 and len(outgoing) == 1:
                    edge = edges[0]
                    self._confirm(
                        "Insert pedal",
                        "Only this connection changes. Live audio may briefly overlap or stop.",
                        lambda: self.backend.add_plugin(plugin.uri, edge),
                        route=f"{self._port_name(edge[0])} > {plugin.name} > {self._port_name(edge[1])}",
                    )
                    return
                elif len(edges) > 1:
                    popup, choices = self._choices_popup("Choose a channel")
                    choices.add_widget(wrapped_label(
                        "This pedal accepts one input channel. The other signal paths will stay unchanged."
                    ))
                    for edge in edges:
                        choices.add_widget(button(
                            f"{self._port_name(edge[0])} > {self._port_name(edge[1])}",
                            lambda _, edge=edge: (popup.dismiss(), self._place_plugin(plugin, (edge,))),
                            size_hint_y=None, height=dp(64),
                        ))
                    self._track_route_popup(popup)
                    popup.open()
                return
            if not incoming or not outgoing:
                target = edges[0][1]
                edges = ()
        self._placement_editor(plugin, edges, source, target, hardware_destinations=destinations)

    def _mono_stereo_choices(self, plugin, edges, destinations):
        popup, choices = self._choices_popup(f"Add {plugin.name} to stereo")
        bundle = self.state.bundle
        expected = tuple(edges)
        choices.add_widget(wrapped_label(
            f"{plugin.name} is mono; the selected outputs carry separate signals. "
            "Choose how to handle stereo."
        ))

        def confirm(title, message, pedals, route):
            if not self.state.ready or self.state.bundle != bundle:
                popup.dismiss()
                self._output_problem(ValueError(
                    "Disconnected, busy, or pedalboard changed. Close and try again."
                ))
                return
            try:
                rewire_connections(self.state, expected, expected, outputs=destinations)
                for pedal in pedals:
                    plugin_connections(self.state, plugin, pedal.edge, pedal.wiring,
                                       mix_audio=pedal.mix_audio)
            except ValueError as error:
                popup.dismiss()
                self._output_problem(error)
                return
            popup.dismiss()
            self._confirm(
                title, message + "\nOther paths stay unchanged. "
                "Live audio may briefly overlap or stop. Keep levels low.",
                lambda: self.backend.add_plugins(pedals, outputs=destinations, expected=expected),
                route=route,
            )

        owners = {port_owner(self.state, source) for source, _ in edges}
        upstream = []
        if len(owners) == 1:
            owner = next(iter(owners))
            stereo_pedal = self.state.plugins.get(owner)
            if stereo_pedal is not None:
                upstream = [edge for edge in self.state.connections
                            if port_owner(self.state, edge[1]) == owner
                            and self.state.all_ports[edge[1]].kind == "audio"]
                if upstream:
                    def before(_):
                        if len(upstream) == 1:
                            edge = upstream[0]
                            confirm(
                                "Insert pedal",
                                f"Insert {plugin.name} on the input path before {stereo_pedal.name}. "
                                "Its existing stereo output routing stays unchanged.",
                                (AddPlugin(plugin.uri, edge=edge),),
                                f"{self._port_name(edge[0])} > {plugin.name} > {self._port_name(edge[1])}",
                            )
                        else:
                            popup.dismiss()
                            selection, paths = self._choices_popup("Choose an input path")
                            paths.add_widget(wrapped_label(
                                f"Choose one input path before {stereo_pedal.name}. "
                                "Its other inputs and stereo outputs stay unchanged."
                            ))
                            for edge in upstream:
                                def insert(_, edge=edge):
                                    selection.dismiss()
                                    confirm(
                                        "Insert pedal",
                                        "Only the selected input path changes. "
                                        "Existing stereo outputs stay connected.",
                                        (AddPlugin(plugin.uri, edge=edge),),
                                        f"{self._port_name(edge[0])} > {plugin.name} > {self._port_name(edge[1])}",
                                    )
                                paths.add_widget(button(
                                    f"{self._port_name(edge[0])} > {self._port_name(edge[1])}",
                                    insert, size_hint_y=None, height=dp(60),
                                ))
                            self._track_route_popup(selection)
                            selection.open()
                    choices.add_widget(button(
                        f"Insert before {stereo_pedal.name}", before,
                        size_hint_y=None, height=dp(60),
                    ))
                    choices.add_widget(wrapped_label(
                        "Process an input before the stereo effect; keep its stereo outputs."
                    ))
        if not upstream:
            choices.add_widget(wrapped_label(
                "No single upstream effect with an audio input path was found. "
                "To insert earlier, close this dialog and tap a path's +."
            ))
        if len(edges) == 2 and {target for _, target in edges} == set(destinations):
            def dual(_):
                confirm(
                    "Insert two mono pedals",
                    f"Add two instances of {plugin.name}, one per channel. "
                    "Left and right stay separate. This uses twice the pedal processing "
                    "and the two pedals have independent controls, not linked settings.",
                    tuple(AddPlugin(plugin.uri, edge=edge) for edge in edges),
                    f"Stereo > {plugin.name} x2 > Stereo (L+R)",
                )
            choices.add_widget(button(
                "Use two pedals (keep stereo)", dual, size_hint_y=None, height=dp(60),
            ))
            choices.add_widget(wrapped_label(
                "One instance per channel, with independent controls and extra DSP load."
            ))
        else:
            choices.add_widget(wrapped_label(
                "Two-pedal stereo needs exactly one feed per output. "
                "Use Advanced routing to separate these branches first."
            ))
        incoming = next(port for port in plugin.ports if port.kind == "audio" and port.incoming)
        outgoing = next(port for port in plugin.ports if port.kind == "audio" and not port.incoming)
        wiring = tuple(PluginWiring(
            source, incoming.path.rsplit("/", 1)[-1],
            outgoing.path.rsplit("/", 1)[-1], target, (source, target),
        ) for source, target in edges)

        def mix(_):
            confirm(
                "Mix stereo to mono",
                f"Sum the selected signals into one {plugin.name}, then send its mono output "
                "to both left and right. Stereo separation is lost. "
                "This is an unattenuated sum, not an averaged mix: correlated left/right "
                "can gain about 6 dB, clip, or cancel if out of phase. Lower levels first.",
                (AddPlugin(plugin.uri, wiring=wiring, mix_audio=True),),
                f"Left + right > {plugin.name} > Both outputs (mono)",
            )
        choices.add_widget(button(
            "Mix to mono (both outputs)", mix, size_hint_y=None, height=dp(60),
        ))
        choices.add_widget(wrapped_label(
            "Lose stereo separation; summed signals can be louder or cancel. Confirmation required."
        ))
        self._track_route_popup(popup)
        popup.open()

    def _placement_editor(self, plugin, edges, preferred_source, preferred_target,
                          *, hardware_destinations=()):
        popup, choices = self._choices_popup(f"Connect {plugin.name}")
        bundle = self.state.bundle
        choices.add_widget(wrapped_label(
            "Choose channels for each connection." if edges else
            "Start a new signal path. Existing connections will stay unchanged."
        ))
        fields = []
        destinations = None
        right_output = None
        def selector(title, options, default=None):
            choices.add_widget(wrapped_label(title, size=14))
            if not options:
                choices.add_widget(wrapped_label(
                    "No available choices. Connect a compatible device or use Advanced routing."
                ))
                return lambda: None
            if len(options) == 1:
                text, value = next(iter(options.items()))
                choices.add_widget(wrapped_label(text, minimum=24))
                return lambda: value
            selected = next((text for text, value in options.items() if value == default), "Choose...")
            widget = Spinner(text=selected, values=list(options), font_size=dp(16),
                             size_hint_y=None, height=dp(52),
                             background_normal="", background_color=PANEL)
            choices.add_widget(widget)
            return lambda: options.get(widget.text)

        def symbols(ports):
            return {
                port.name + (f" ({port.path.rsplit('/', 1)[-1]})"
                             if sum(item.name == port.name for item in ports) > 1 else ""):
                port.path.rsplit("/", 1)[-1] for port in ports
            }

        def externals(ports):
            result = {}
            for port in sorted(ports, key=lambda port: port.path):
                name = self._port_name(port.path)
                text = name
                number = 2
                while text in result:
                    text = f"{name} ({number})"
                    number += 1
                result[text] = port.path
            return result

        if edges:
            routes = [(edge[0], edge[1], edge) for edge in edges]
            if hardware_destinations:
                routes += [(edges[0][0], path, None) for path in hardware_destinations
                           if not any(edge[1] == path for edge in edges)]
            pair = stereo_output_pair(self.state)
            for source, target, edge in routes:
                kind = self.state.all_ports[source].kind
                choices.add_widget(wrapped_label(
                    f"{self._port_name(source)} > {self._port_name(target)}"
                ))
                incoming = selector("Pedal input channel", symbols([
                    port for port in plugin.ports if port.incoming and port.kind == kind
                ]))
                output_title = "Pedal output channel"
                if hardware_destinations and pair and target in pair:
                    output_title = "Left pedal output" if target == pair[0] else "Right pedal output"
                outgoing = selector(output_title, symbols([
                    port for port in plugin.ports if not port.incoming and port.kind == kind
                ]))
                fields.append((lambda source=source: source, incoming, outgoing,
                               lambda target=target: target, edge))
        else:
            inputs = [port for port in plugin.ports if port.incoming]
            outputs = [port for port in plugin.ports if not port.incoming]
            preferred = self.state.all_ports.get(preferred_source)
            input_kind = next((kind for kind in (
                preferred.kind if preferred else "",
                "midi" if plugin.category in ("Generator", "Instrument") else "",
                "audio", "midi", "cv",
            ) if any(port.kind == kind for port in inputs)), None)
            output_kind = next((kind for kind in ("audio", "midi", "cv")
                                if any(port.kind == kind for port in outputs)), None)
            incoming = [port for port in inputs if port.kind == input_kind]
            outgoing = [port for port in outputs if port.kind == output_kind]
            sources = [port for port in self.state.all_ports.values()
                       if not port.incoming and port.kind == input_kind]
            targets = [port for port in self.state.all_ports.values()
                       if port.incoming and port.kind == output_kind]
            hardware_sources = [port.path for port in sources if port.path in self.state.hardware_ports]
            hardware_targets = [port.path for port in targets if port.path in self.state.hardware_ports]
            source_default = preferred_source if preferred_source in [port.path for port in sources] else (
                hardware_sources[0] if len(hardware_sources) == 1 and preferred_source is None else None
            )
            target_default = preferred_target if preferred_target in [port.path for port in targets] else (
                hardware_targets[0] if len(hardware_targets) == 1 else None
            )
            if incoming:
                source = selector(f"{input_kind.upper()} source", externals(sources), source_default)
                incoming_symbol = selector("Pedal input", symbols(incoming))
            else:
                source, incoming_symbol = lambda: None, lambda: None
                choices.add_widget(wrapped_label("This device generates its own signal; no input is used."))
            if outgoing:
                pair = stereo_output_pair(self.state) if output_kind == "audio" else None
                outgoing_symbol = selector("Pedal output (left for Stereo)" if pair else "Pedal output",
                                           symbols(outgoing))
                target_options = {name: (path,) for name, path in externals(targets).items()}
                if pair:
                    target_options = {"Stereo (L+R)": pair, **{
                        ("Mono left (Output 1)" if path == pair[0] else
                         "Mono right (Output 2)" if path == pair[1] else name): (path,)
                        for name, (path,) in target_options.items()
                    }}
                    destination_default = hardware_destinations or (
                        pair if preferred_target is None or preferred_target in pair else (
                            (target_default,) if target_default else None
                        )
                    )
                else:
                    destination_default = hardware_destinations or (
                        (target_default,) if target_default else None
                    )
                destinations = selector(f"{output_kind.upper()} destination", target_options,
                                        destination_default)
                target = lambda: destinations()[0] if destinations() else None
                if pair and len(outgoing) > 1:
                    right_output = selector("Right pedal output (Stereo only)", symbols(outgoing))
                else:
                    right_output = outgoing_symbol
            else:
                outgoing_symbol, target = lambda: None, lambda: None
                choices.add_widget(wrapped_label("This device has no signal output; it cannot pass audio on."))
            if not inputs and not outputs:
                choices.add_widget(wrapped_label(
                    "No connectable ports. Use Advanced routing to add this device unconnected."
                ))
            fields.append((source, incoming_symbol, outgoing_symbol, target, None))
        message = wrapped_label("Live audio may briefly overlap or stop. Keep levels low.", size=14)
        choices.add_widget(message)

        def submit(_):
            if not self.state.ready or self.state.bundle != bundle:
                message.text = "Disconnected, busy, or pedalboard changed. Close and try again."
                return
            wiring = tuple(PluginWiring(source(), incoming(), outgoing(), target(), edge)
                           for source, incoming, outgoing, target, edge in fields)
            selected_destinations = destinations() if destinations else None
            if selected_destinations and len(selected_destinations) == 2:
                if right_output() is None:
                    message.text = "Choose the right pedal output for Stereo (L+R)."
                    return
                first = wiring[0]
                wiring += (PluginWiring(first.source, first.input_symbol, right_output(),
                                        selected_destinations[1]),)
            if any((any(port.incoming for port in plugin.ports) and route.input_symbol is None)
                   or (any(not port.incoming for port in plugin.ports) and route.output_symbol is None)
                   for route in wiring):
                message.text = "Choose the pedal's input and output channels."
                return
            try:
                plugin_connections(self.state, plugin, None, wiring)
            except ValueError as error:
                message.text = str(error)
                return
            summary = []
            for route in wiring:
                path = []
                if route.source is not None:
                    path.append(self._port_name(route.source))
                path.append(plugin.name)
                if route.target is not None:
                    path.append(self._port_name(route.target))
                summary.append(" > ".join(path))
            replaced = {route.replace for route in wiring if route.replace is not None}
            mixed = any(route.target is not None
                        and any(target == route.target and (source, target) not in replaced
                                for source, target in self.state.connections)
                        for route in wiring)
            popup.dismiss()
            self._confirm(
                "Connect pedal", "\n".join(summary) +
                ("\nThis destination already has a signal; both paths will play together." if mixed else "") +
                "\nLive audio may briefly overlap or stop. Keep levels low.",
                lambda: self.backend.add_plugin(plugin.uri, wiring=wiring),
            )
        choices.add_widget(button("Continue", submit, size_hint_y=None, height=dp(56)))
        self._track_route_popup(popup)
        popup.open()

    def show_endpoint(self, node):
        port = self.state.hardware_ports.get(node)
        if port is None or not self.state.ready:
            return
        pair = stereo_output_pair(self.state)
        if pair and node in pair and any(target in pair for _, target in self.state.connections):
            self._show_output_modes(node, pair)
            return
        edges = tuple(edge for edge in self.state.connections if node in edge)
        if not edges:
            self.show_catalog(source=node if not port.incoming else None,
                              target=node if port.incoming else None)
            return
        role = "destination" if port.incoming else "source"
        direction = "output" if port.incoming else "input"
        path_count = f"{len(edges)} signal path" + ("s" if len(edges) != 1 else "")
        popup, choices = self._choices_popup(f"Choose hardware {role}")
        choices.add_widget(wrapped_label(
            f"Current hardware {role}: {hardware_name(port)}.\n"
            f"Replace this {direction} for {path_count} only. "
            "Pedals and other hardware assignments stay unchanged."
        ))
        for candidate in self.state.hardware_ports.values():
            if candidate.incoming != port.incoming or candidate.kind != port.kind:
                continue
            def choose(_, candidate=candidate):
                popup.dismiss()
                if candidate.path == node:
                    return
                added = tuple((candidate.path if source == node else source,
                               candidate.path if target == node else target) for source, target in edges)
                mixed = port.incoming and any(
                    target == candidate.path and (source, target) not in added
                    for source, target in self.state.connections
                )
                paths = "\n".join(f"{self._port_name(source)} > {self._port_name(target)}"
                                  for source, target in added)
                self._confirm(
                    f"Change hardware {role}",
                    f"Use {hardware_name(candidate)} as the hardware {role} for {path_count}:\n{paths}\n\n"
                    "Pedals and other hardware assignments stay unchanged.\n"
                    + ("This moves the signals; it does not copy them or create a stereo pair.\n"
                       if port.incoming and port.kind == "audio" else "")
                    + ("This output already has a signal; both paths will play together.\n" if mixed else "")
                    + "Live audio may briefly overlap or stop.",
                    lambda: self.backend.rewire_ports(edges, added),
                    route=f"{hardware_name(port)} > {hardware_name(candidate)}",
                )
            choices.add_widget(button(hardware_name(candidate), choose,
                                      size_hint_y=None, height=dp(60)))
        self._track_route_popup(popup)
        popup.open()

    def _output_problem(self, error):
        popup, choices = self._choices_popup("Output routing unavailable")
        choices.add_widget(wrapped_label(str(error)))
        self._track_route_popup(popup)
        popup.open()

    def _show_output_modes(self, node, pair):
        original = tuple(edge for edge in self.state.connections if edge[1] in pair)
        left = any(target == pair[0] for _, target in original)
        right = any(target == pair[1] for _, target in original)
        current = "Stereo (L+R)" if left and right else "Mono left" if left else "Mono right"
        popup, choices = self._choices_popup("Choose hardware destination")
        choices.add_widget(wrapped_label(
            f"Current mode: {current}.\n"
            "Output 1 (left) and Output 2 (right) form the main stereo destination. "
            "This changes paths on both channels, not other hardware outputs. "
            "Stereo preserves existing left/right mappings or copies a mono feed to both."
        ))
        def choose(mode):
            try:
                if mode == "stereo" and not (left and right):
                    options = tuple(output_source_ports(self.state, source) for source, _ in original)
                    if any(len(ports) > 1 for ports in options):
                        popup.dismiss()
                        self._stereo_output_editor(node, pair, original, options)
                        return
                popup.dismiss()
                self._confirm_output_mode(node, mode, expected=original)
            except ValueError as error:
                popup.dismiss()
                self._output_problem(error)
        for mode, name in (("stereo", "Stereo (L+R)"), ("left", "Mono left"), ("right", "Mono right")):
            choice = button(name, lambda _, mode=mode: choose(mode), size_hint_y=None, height=dp(60))
            choice.disabled = name == current
            choices.add_widget(choice)
        extra = [port for port in self.state.hardware_ports.values()
                 if port.kind == "audio" and port.incoming and port.path not in pair]
        if extra:
            choices.add_widget(wrapped_label(
                "Other outputs move only the tapped channel. Use Advanced for custom channel mapping."
            ))
        for candidate in extra:
            choice = button(
                hardware_name(candidate) + " (selected channel only)",
                lambda _, candidate=candidate: (
                    popup.dismiss(), self._confirm_individual_output(node, candidate)
                ), size_hint_y=None, height=dp(60),
            )
            choice.disabled = not any(target == node for _, target in original)
            choices.add_widget(choice)
        self._track_route_popup(popup)
        popup.open()

    def _confirm_individual_output(self, node, candidate):
        original = tuple(edge for edge in self.state.connections if edge[1] == node)
        added = tuple((source, candidate.path) for source, _ in original)
        mixed = any(target == candidate.path and (source, target) not in added
                    for source, target in self.state.connections)
        self._confirm(
            "Change hardware destination",
            "Move only the tapped channel:\n" +
            "\n".join(f"{self._port_name(source)} > {self._port_name(target)}" for source, target in added) +
            ("\nThis output already has a signal; both paths will play together." if mixed else "") +
            "\nThe other hardware channels stay unchanged. Live audio may briefly overlap or stop.",
            lambda: self.backend.rewire_ports(original, added),
            route=f"{self._port_name(node)} > {hardware_name(candidate)}",
        )

    def _stereo_output_editor(self, node, pair, original, options):
        popup, choices = self._choices_popup("Choose stereo channels")
        choices.add_widget(wrapped_label(
            "Keep each connected channel and choose the opposite pedal output. "
            "Choose the same output for dual mono; separate outputs preserve stereo. "
            "Pedal output order is not guessed."
        ))
        fields = []
        for (source, target), ports in zip(original, options):
            side = "left" if target == pair[0] else "right"
            choices.add_widget(wrapped_label(f"Keep {self._port_name(source)} on {side}."))
            if len(ports) == 1:
                choices.add_widget(wrapped_label("Mono feed: the same signal will feed both channels."))
                fields.append(lambda source=source: source)
                continue
            values = {
                port.name + (f" ({port.path.rsplit('/', 1)[-1]})"
                             if sum(item.name == port.name for item in ports) > 1 else ""): port.path
                for port in ports
            }
            selector = Spinner(text="Choose opposite output...", values=list(values), font_size=dp(16),
                               size_hint_y=None, height=dp(52),
                               background_normal="", background_color=PANEL)
            choices.add_widget(selector)
            fields.append(lambda selector=selector, values=values: values.get(selector.text))
        message = wrapped_label("No routes change until confirmation.", size=14)
        choices.add_widget(message)
        def submit(_):
            if not self.state.ready:
                message.text = "Disconnected or busy. Close and try again."
                return
            opposite = tuple(field() for field in fields)
            if any(source is None for source in opposite):
                message.text = "Choose the opposite output for every stereo pedal."
                return
            mappings = tuple((source, other) if target == pair[0] else (other, source)
                             for (source, target), other in zip(original, opposite))
            try:
                self._confirm_output_mode(node, "stereo", mappings, expected=original)
            except ValueError as error:
                message.text = str(error)
                return
            popup.dismiss()
        choices.add_widget(button("Continue", submit, size_hint_y=None, height=dp(56)))
        self._track_route_popup(popup)
        popup.open()

    def _confirm_output_mode(self, node, mode, mappings=None, *, expected):
        pair = stereo_output_pair(self.state)
        if pair is None or set(expected) != {
            edge for edge in self.state.connections if edge[1] in pair
        }:
            raise ValueError("Output routing changed; choose the output mode again")
        original, added = output_mode_connections(self.state, node, mode, mappings)
        names = {"stereo": "Stereo (L+R)", "left": "Mono left", "right": "Mono right"}
        left = any(target == pair[0] for _, target in original)
        right = any(target == pair[1] for _, target in original)
        current = "Stereo (L+R)" if left and right else "Mono left" if left else "Mono right"
        detail = (
            "A mono feed is copied to both channels (dual mono)." if mode == "stereo" and mappings is None else
            "Left and right channels are mapped explicitly." if mode == "stereo" else
            "Only the chosen side is kept; the opposite side is disconnected. No automatic downmix."
            if left and right else "The connected mono feed is moved to the chosen channel."
        )
        disconnected = tuple(edge for edge in original if edge not in added)
        self._confirm(
            "Change hardware destination",
            f"Use {names[mode]}:\n" +
            "\n".join(f"{self._port_name(source)} > {self._port_name(target)}" for source, target in added) +
            ("\n\nDisconnect:\n" + "\n".join(
                f"{self._port_name(source)} > {self._port_name(target)}" for source, target in disconnected
            ) if disconnected else "") +
            f"\n\n{detail}\nThis changes Output 1 and Output 2 only. "
            "Other hardware destinations and pedals stay unchanged. Live audio may briefly overlap or stop.",
            lambda: self.backend.rewire_ports(original, added, outputs=pair),
            route=f"{current} > {names[mode]}",
        )

    def show_connection(self, edge):
        route = f"{self._port_name(edge[0])} > {self._port_name(edge[1])}"
        popup, choices = self._choices_popup("Connection")
        self._style_route_title(popup, "Connection", route)
        try:
            connection_ports(self.state, *edge)
            available = True
        except ValueError:
            available = False
            choices.add_widget(label(
                "Port metadata is unavailable. Resync before editing.",
                size=15, size_hint_y=None, height=dp(60),
            ))
            resync = button("Resync", lambda _: (popup.dismiss(), self.backend.reconnect()),
                            size_hint_y=None, height=dp(60))
            resync.disabled = not self.state.ready
            choices.add_widget(resync)
        insert = button("Insert pedal", lambda _: (popup.dismiss(), self.show_catalog(edge)),
                        size_hint_y=None, height=dp(60))
        insert.disabled = not self.state.ready or not available
        choices.add_widget(insert)
        disconnect = button(
            "Disconnect", lambda _: (
                popup.dismiss(), self._confirm(
                    "Disconnect", "Disconnect only this link? This may interrupt audio.",
                    lambda: self.backend.connect_ports(*edge, disconnect=True),
                ),
            ), size_hint_y=None, height=dp(60),
        )
        disconnect.disabled = not self.state.ready or not available
        choices.add_widget(disconnect)
        popup.open()

    def show_link_group(self, edges):
        missing = next((edge for edge in edges if any(
            path not in self.state.all_ports for path in edge
        )), None)
        if missing is not None:
            self.show_connection(missing)
            return
        kinds = {self.state.all_ports[edge[0]].kind
                 for edge in edges if edge[0] in self.state.all_ports}
        if len(kinds) == 1:
            self.show_catalog(edges=edges)
            return
        popup, choices = self._choices_popup("Choose signal type")
        for kind in sorted(kinds):
            selected = tuple(edge for edge in edges if self.state.all_ports[edge[0]].kind == kind)
            choices.add_widget(button(
                kind.upper(),
                lambda _, selected=selected: (popup.dismiss(), self.show_catalog(edges=selected)),
                size_hint_y=None, height=dp(64),
            ))
        self._track_route_popup(popup)
        popup.open()

    def show_connections(self, node=None):
        popup, choices = self._choices_popup("Advanced routing")
        add = button("Wire individual ports", lambda _: (popup.dismiss(), self._new_connection(node)),
                     size_hint_y=None, height=dp(60))
        add.disabled = not self.state.ready
        choices.add_widget(add)
        if node is None:
            choices.add_widget(button(
                "Add unconnected pedal",
                lambda _: (popup.dismiss(), self.show_catalog(unconnected=True)),
                size_hint_y=None, height=dp(60),
            ))
        for edge in self.state.connections:
            if node is not None and node not in (port_owner(self.state, path) for path in edge):
                continue
            choices.add_widget(button(
                f"{self._port_name(edge[0])} > {self._port_name(edge[1])}",
                lambda _, edge=edge: (popup.dismiss(), self.show_connection(edge)),
                size_hint_y=None, height=dp(64),
            ))
        self._track_route_popup(popup)
        popup.open()

    def _new_connection(self, node=None):
        ports = self.state.all_ports
        bundle = self.state.bundle
        kinds = [kind for kind in ("audio", "midi", "cv")
                 if any(port.kind == kind for port in ports.values())]
        local = [port for port in ports.values() if node is not None
                 and port_owner(self.state, port.path) == node]
        default = next((kind for kind in kinds if any(port.kind == kind for port in local)),
                       kinds[0] if kinds else None)
        if (any(port.kind == "midi" and port.incoming for port in local)
                and not any(port.kind == "audio" and port.incoming for port in local)):
            default = "midi"
        content = BoxLayout(orientation="vertical", spacing=dp(10))
        scroll = ScrollView(do_scroll_x=False)
        fields = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        fields.bind(minimum_height=fields.setter("height"))
        scroll.add_widget(fields)
        content.add_widget(scroll)
        signal = Spinner(text=default.upper() if default else "Select signal type",
                         values=[kind.upper() for kind in kinds], font_size=dp(16),
                         size_hint_y=None, height=dp(52))
        output = Spinner(text="Select source", font_size=dp(16),
                         size_hint_y=None, height=dp(52))
        incoming = Spinner(text="Select destination", font_size=dp(16),
                           size_hint_y=None, height=dp(52))
        sources = {}
        targets = {}
        message = wrapped_label()

        def choices(candidates):
            result = {}
            for port in candidates:
                name = self._port_name(port.path)
                if sum(self._port_name(item.path) == name for item in candidates) > 1:
                    name += f" / {port.path}"
                result[name] = port
            return result

        def selected(_, text):
            targets.clear()
            if text in sources:
                source = sources[text]
                targets.update(choices([
                    port
                    for port in ports.values() if port.incoming and port.kind == source.kind
                    and (source.path, port.path) not in self.state.connections
                ]))
            incoming.values = list(targets)
            preferred = [name for name, port in targets.items()
                         if node is not None and port_owner(self.state, port.path) == node]
            incoming.text = preferred[0] if len(preferred) == 1 else "Select destination"
            if not sources:
                message.text = (
                    f"No {signal.text} source is reported by MODEP. Connect/configure a matching "
                    "device in MODEP, then reopen wiring."
                )
            elif text not in sources:
                message.text = f"Choose a {signal.text} source to see compatible destinations."
            elif not targets:
                message.text = f"No unconnected {signal.text} destinations are available for this source."
            else:
                message.text = (
                    "MIDI sources send notes/events into a synth's MIDI input. "
                    "Wire its audio output separately to hear it."
                    if signal.text == "MIDI" else
                    "Audio sources send sound into effect inputs or hardware outputs. Avoid feedback."
                    if signal.text == "AUDIO" else
                    "Choose a CV source and destination. Avoid feedback."
                )

        def select_kind(_, text):
            sources.clear()
            sources.update(choices([port for port in ports.values()
                                    if not port.incoming and port.kind == text.lower()]))
            output.values = list(sources)
            preferred = [name for name, port in sources.items()
                         if node is not None and port_owner(self.state, port.path) == node]
            hardware = [name for name, port in sources.items()
                        if port.path in self.state.hardware_ports]
            selected_sources = preferred or hardware
            output.text = selected_sources[0] if len(selected_sources) == 1 else "Select source"
            selected(output, output.text)

        signal.bind(text=select_kind)
        output.bind(text=selected)
        for title, widget in (("Signal type", signal), ("Source (sends signal)", output),
                              ("Destination (receives signal)", incoming)):
            fields.add_widget(wrapped_label(title, size=14))
            fields.add_widget(widget)
        fields.add_widget(message)
        popup = TouchPopup(title="Connect ports", content=content, size_hint=(0.94, 0.94))

        def problem(text):
            message.text = text
            Clock.schedule_once(lambda _: scroll.scroll_to(message, animate=False))

        def connect(_):
            if not self.state.ready or self.state.bundle != bundle:
                problem("Disconnected, busy, or pedalboard changed. Close and try again.")
                return
            if not sources:
                selected(output, output.text)
                problem(message.text)
                return
            if output.text not in sources or incoming.text not in targets:
                problem("Select a source and a matching destination before connecting.")
                return
            source, target = sources[output.text].path, targets[incoming.text].path
            try:
                connection_ports(self.state, source, target)
            except ValueError as error:
                problem(str(error))
                return
            popup.dismiss()
            self._confirm(
                "Connect ports",
                f"{self._port_name(source)} > {self._port_name(target)}?\n"
                "This changes live routing. Avoid feedback loops and excessive levels.",
                lambda: self.backend.connect_ports(source, target),
            )

        actions = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        actions.add_widget(button("Connect", connect))
        content.add_widget(actions)
        select_kind(signal, signal.text)
        self._track_route_popup(popup)
        popup.open()

    def show_save(self):
        content = BoxLayout(orientation="vertical", spacing=dp(12))
        name = TextInput(text=self.state.title, multiline=False, font_size=dp(20),
                         size_hint_y=None, height=dp(56))
        content.add_widget(name)
        message = label("Save stores the current pedalboard in MODEP.\n"
                        "Save as new keeps the original board.", size=17)
        content.add_widget(message)
        popup = TouchPopup(title="Save pedalboard", content=content, size_hint=(0.92, 0.85))

        def save(as_new):
            if not name.text.strip():
                message.text = "Enter a pedalboard name."
                return
            popup.dismiss()
            self.backend.save_board(name.text, as_new)

        actions = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        overwrite = button("Save", lambda _: save(False))
        overwrite.disabled = not bool(self.state.bundle)
        actions.add_widget(overwrite)
        actions.add_widget(button("Save as new", lambda _: save(True)))
        content.add_widget(actions)
        popup.open()

    def show_boards(self, _):
        content = BoxLayout(orientation="vertical", spacing=dp(10))
        scroll = ScrollView(do_scroll_x=False)
        choices = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        choices.bind(minimum_height=choices.setter("height"))
        scroll.add_widget(choices)
        content.add_widget(scroll)
        popup = TouchPopup(title="Load pedalboard", content=content, size_hint=(0.9, 0.9))
        self.board_popup = popup

        def load(bundle):
            popup.dismiss()
            if self.state.ready:
                if self.state.modified:
                    self._confirm(
                        "Discard unsaved changes?",
                        "Loading another board discards the current unsaved edits. "
                        "Close this dialog and use Save to keep them.",
                        lambda: self.backend.load_board(bundle),
                    )
                else:
                    self.backend.load_board(bundle)

        for board in self.state.boards:
            choice = button(
                board.title + (" / unavailable" if board.broken else ""),
                lambda _, bundle=board.bundle: load(bundle),
                size_hint_y=None, height=dp(64),
            )
            choice.disabled = board.broken
            choices.add_widget(choice)
        if not self.state.boards:
            choices.add_widget(label("No saved pedalboards", size_hint_y=None, height=dp(64)))
        popup.bind(on_dismiss=lambda _: setattr(self, "board_popup", None))
        popup.open()
