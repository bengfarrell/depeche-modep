import unittest
from unittest.mock import Mock

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Line
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from depeche_modep.model import Port
from depeche_modep.ui import PedalboardApp


class PedalboardTests(unittest.TestCase):
    def setUp(self):
        self.app = PedalboardApp()
        self.app.root = self.app.build()
        self.app.root.size = (dp(800), dp(480))
        self.app.on_start()
        self.pump()

    def tearDown(self):
        for widget in Window.children[:]:
            if isinstance(widget, Popup):
                widget.dismiss(animation=False)
        self.app.on_stop()
        self.app._refresh_trigger.cancel()
        self.app.root.clear_widgets()
        self.pump()

    def pump(self):
        for _ in range(4):
            Clock.tick()

    def confirm(self):
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        confirm = next(widget for widget in popup.content.walk()
                       if isinstance(widget, Button) and widget.text == "Confirm")
        confirm.dispatch("on_release")
        self.pump()

    def choose_pedal(self, query):
        self.pump()
        self.app.catalog_search.text = query
        self.assertEqual(len(self.app.catalog_choices.children), 1)
        self.app.catalog_choices.children[0].dispatch("on_release")
        self.pump()

    def press(self, text):
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        action = next(widget for widget in popup.content.walk()
                      if isinstance(widget, Button) and widget.text == text)
        action.dispatch("on_release")
        self.pump()

    def stereo_edges(self):
        state = self.app.backend.state
        state.plugins["/graph/drive"].ports += (
            Port("/graph/drive/out_r", "Right Out", "audio", False),
        )
        state.plugins["/graph/chorus"].ports += (
            Port("/graph/chorus/in_r", "Right In", "audio", True),
        )
        edges = (("/graph/drive/out", "/graph/chorus/in"),
                 ("/graph/drive/out_r", "/graph/chorus/in_r"))
        state.connections.append(edges[1])
        self.app.backend.publish()
        self.pump()
        return edges

    def test_stereo_insertion_requires_channel_choices_and_preserves_both_paths_until_confirmed(self):
        edges = self.stereo_edges()
        template = self.app.backend._templates["urn:mock:delay"]
        template.ports += (
            Port(template.instance + "/in_r", "Right In", "audio", True),
            Port(template.instance + "/out_r", "Right Out", "audio", False),
        )
        before = set(self.app.state.plugins)
        self.app.show_link_group(edges)
        self.choose_pedal("delay")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertEqual(popup.title, "Connect Tape Echo")
        self.press("Continue")
        self.assertEqual(set(self.app.state.plugins), before)
        for name, first, second in (("Audio In", "Audio In", "Right In"),
                                    ("Audio Out", "Audio Out", "Right Out")):
            fields = sorted((widget for widget in popup.content.walk()
                             if isinstance(widget, Spinner) and name in widget.values),
                            key=lambda widget: -widget.y)
            self.assertEqual(len(fields), 2)
            fields[0].text, fields[1].text = first, second
        self.press("Continue")
        self.assertTrue(all(edge in self.app.state.connections for edge in edges))
        self.confirm()
        instance, = set(self.app.state.plugins) - before
        self.assertIn((edges[0][0], instance + "/in"), self.app.state.connections)
        self.assertIn((edges[1][0], instance + "/in_r"), self.app.state.connections)
        self.assertFalse(any(edge in self.app.state.connections for edge in edges))

    def test_mono_pedal_on_parallel_channels_changes_only_the_selected_channel(self):
        edges = self.stereo_edges()
        self.app.show_link_group(edges)
        self.choose_pedal("drive")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        channel = next(widget for widget in popup.content.walk()
                       if isinstance(widget, Button) and "Right Out" in widget.text)
        channel.dispatch("on_release")
        self.pump()
        self.confirm()
        self.assertIn(edges[0], self.app.state.connections)
        self.assertNotIn(edges[1], self.app.state.connections)
        self.assertFalse(self.app.state.error)

    def test_add_pedal_guides_a_midi_instrument_without_replacing_the_audio_chain(self):
        state = self.app.backend.state
        state.hardware_ports["/graph/midi_in"] = Port("/graph/midi_in", "MIDI In", "midi", False)
        self.app.backend.publish()
        self.pump()
        before = list(self.app.state.connections)
        instances = set(self.app.state.plugins)
        self.app.show_add_choices()
        self.press("Stereo (L+R)")
        self.choose_pedal("neon")
        self.press("Continue")
        self.assertEqual(set(self.app.state.plugins), instances)
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertTrue(any("both paths will play together" in getattr(widget, "text", "")
                            for widget in popup.content.walk()))
        self.confirm()
        instance, = set(self.app.state.plugins) - instances
        self.assertIn(("/graph/midi_in", instance + "/midi"), self.app.state.connections)
        self.assertIn((instance + "/out", "/graph/playback_1"), self.app.state.connections)
        self.assertIn((instance + "/out", "/graph/playback_2"), self.app.state.connections)
        self.assertTrue(all(edge in self.app.state.connections for edge in before))

    def unconnected_synth(self, with_midi=True):
        self.app.backend.refresh_catalog()
        if with_midi:
            path = "/graph/midi_merger_out"
            self.app.backend.state.hardware_ports[path] = Port(path, "All MIDI In", "midi", False)
        instances = set(self.app.backend.state.plugins)
        self.app.backend.add_plugin("urn:mock:synth")
        self.pump()
        instance, = set(self.app.state.plugins) - instances
        return instance

    def wiring_fields(self):
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        return sorted((widget for widget in popup.content.walk() if isinstance(widget, Spinner)),
                      key=lambda widget: -widget.y)

    def test_unconnected_synth_wiring_defaults_to_its_midi_input(self):
        instance = self.unconnected_synth()
        before = list(self.app.state.connections)
        self.app.show_connections(instance)
        self.press("Wire individual ports")
        signal, source, target = self.wiring_fields()
        self.assertEqual(signal.text, "MIDI")
        self.assertEqual(source.text, "All MIDI In")
        self.assertEqual(target.text, "Neon Oscillator / MIDI In")
        self.assertEqual(target.values, ["Neon Oscillator / MIDI In"])
        self.press("Connect")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        self.assertEqual(set(self.app.state.connections), set(before) | {
            ("/graph/midi_merger_out", instance + "/midi"),
        })
        self.assertFalse(self.app.state.error)

    def test_synth_wiring_can_switch_from_midi_to_audio_without_stale_destinations(self):
        instance = self.unconnected_synth()
        self.app._new_connection(instance)
        self.pump()
        signal, source, target = self.wiring_fields()
        signal.text = "AUDIO"
        self.pump()
        self.assertEqual(source.text, "Neon Oscillator / Audio Out")
        self.assertEqual(target.text, "Select destination")
        self.assertNotIn("Neon Oscillator / MIDI In", target.values)
        self.assertIn("Output 1", target.values)
        before = list(self.app.state.connections)
        self.press("Connect")
        self.assertEqual(self.app.state.connections, before)
        self.assertEqual(next(widget for widget in Window.children if isinstance(widget, Popup)).title,
                         "Connect ports")
        target.text = "Output 1"
        self.press("Connect")
        self.confirm()
        self.assertEqual(set(self.app.state.connections), set(before) | {
            (instance + "/out", "/graph/playback_1"),
        })
        self.assertFalse(self.app.state.error)

    def test_synth_without_reported_midi_source_shows_an_actionable_explanation(self):
        self.app._new_connection(self.unconnected_synth(with_midi=False))
        self.pump()
        signal, source, target = self.wiring_fields()
        self.assertEqual(signal.text, "MIDI")
        self.assertFalse(source.values)
        self.assertFalse(target.values)
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertTrue(any("No MIDI source is reported by MODEP" in getattr(widget, "text", "")
                            for widget in popup.content.walk()))
        before = list(self.app.state.connections)
        self.press("Connect")
        self.assertEqual(self.app.state.connections, before)

    def test_generic_wiring_exposes_midi_and_keeps_audio_effect_default(self):
        instance = self.unconnected_synth()
        self.app._new_connection("/graph/drive")
        self.pump()
        signal, source, target = self.wiring_fields()
        self.assertEqual(signal.text, "AUDIO")
        self.assertEqual(source.text, "Amber Drive / Audio Out")
        signal.text = "MIDI"
        self.pump()
        self.assertEqual(source.text, "All MIDI In")
        self.assertIn("Neon Oscillator / MIDI In", target.values)
        target.text = "Neon Oscillator / MIDI In"
        self.press("Connect")
        self.confirm()
        self.assertIn(("/graph/midi_merger_out", instance + "/midi"), self.app.state.connections)
        self.assertFalse(self.app.state.error)

    def test_add_pedal_selects_left_right_or_both_without_changing_other_outputs(self):
        state = self.app.backend.state
        source = state.connections[-1][0]
        state.connections.append((source, "/graph/playback_2"))
        state.hardware_ports["/graph/playback_3"] = Port(
            "/graph/playback_3", "Audio Out", "audio", True,
        )
        state.connections.append(("/graph/drive/out", "/graph/playback_3"))
        before = list(state.connections)
        plugins = dict(state.plugins)
        for name, targets in (("Stereo (L+R)", ("/graph/playback_1", "/graph/playback_2")),
                              ("Mono left", ("/graph/playback_1",)),
                              ("Mono right", ("/graph/playback_2",))):
            with self.subTest(destination=name):
                state.plugins = dict(plugins)
                state.connections = list(before)
                self.app.backend.publish()
                self.pump()
                self.app.show_add_choices()
                self.press(name)
                self.choose_pedal("drive")
                self.assertEqual(self.app.state.connections, before)
                self.assertEqual(set(self.app.state.plugins), set(plugins))
                self.confirm()
                instance, = set(self.app.state.plugins) - set(plugins)
                expected = {edge for edge in before if edge[1] not in targets}
                expected.add((source, instance + "/in"))
                expected.update((instance + "/out", target) for target in targets)
                self.assertEqual(set(self.app.state.connections), expected)

    def test_add_mono_pedal_to_both_outputs_creates_the_missing_right_path(self):
        before = list(self.app.state.connections)
        plugins = set(self.app.state.plugins)
        self.app.show_add_choices()
        self.press("Stereo (L+R)")
        self.choose_pedal("drive")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertTrue(popup.title.endswith("Amber Drive > Stereo (L+R)"))
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        self.assertEqual(set(self.app.state.connections), set(before[:-1]) | {
            (before[-1][0], instance + "/in"),
            (instance + "/out", "/graph/playback_1"),
            (instance + "/out", "/graph/playback_2"),
        })

    def test_add_pedal_to_unused_right_output_keeps_the_left_path(self):
        before = list(self.app.state.connections)
        plugins = set(self.app.state.plugins)
        self.app.show_add_choices()
        self.press("Mono right")
        self.choose_pedal("drive")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertTrue(any(isinstance(widget, Spinner)
                            and widget.text == "Mono right (Output 2)"
                            for widget in popup.content.walk()))
        self.press("Continue")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        self.assertEqual(set(self.app.state.connections), set(before) | {
            (before[-1][0], instance + "/in"),
            (instance + "/out", "/graph/playback_2"),
        })

    def test_add_stereo_pedal_preserves_separate_channels_with_explicit_mapping(self):
        state = self.app.backend.state
        source = state.connections[-1][0]
        state.plugins["/graph/reverb"].ports += (
            Port("/graph/reverb/out_r", "Right Out", "audio", False),
        )
        state.connections.append(("/graph/reverb/out_r", "/graph/playback_2"))
        template = self.app.backend._templates["urn:mock:delay"]
        template.ports += (
            Port(template.instance + "/in_r", "Right In", "audio", True),
            Port(template.instance + "/out_r", "Right Out", "audio", False),
        )
        self.app.backend.publish()
        self.pump()
        before = list(self.app.state.connections)
        plugins = set(self.app.state.plugins)
        self.app.show_add_choices()
        self.press("Stereo (L+R)")
        self.choose_pedal("delay")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.press("Continue")
        self.assertEqual(set(self.app.state.plugins), plugins)
        for name, first, second in (("Audio In", "Audio In", "Right In"),
                                    ("Audio Out", "Audio Out", "Right Out")):
            fields = sorted((widget for widget in popup.content.walk()
                             if isinstance(widget, Spinner) and name in widget.values),
                            key=lambda widget: -widget.y)
            self.assertEqual(len(fields), 2)
            fields[0].text, fields[1].text = first, second
        self.press("Continue")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        self.assertEqual(set(self.app.state.connections), set(before[:-2]) | {
            (source, instance + "/in"),
            ("/graph/reverb/out_r", instance + "/in_r"),
            (instance + "/out", "/graph/playback_1"),
            (instance + "/out_r", "/graph/playback_2"),
        })

    def test_add_mono_pedal_does_not_silently_mix_separate_stereo_inputs(self):
        before, plugins = self.open_mono_stereo_choices()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        actions = {widget.text for widget in popup.content.walk() if isinstance(widget, Button)}
        self.assertTrue({"Insert before Night Hall", "Use two pedals (keep stereo)",
                         "Mix to mono (both outputs)"}.issubset(actions))
        self.assertEqual(self.app.state.connections, before)
        self.assertEqual(set(self.app.state.plugins), plugins)
        popup.close_button.dispatch("on_release")
        self.pump()
        self.assertEqual(self.app.state.connections, before)

    def open_mono_stereo_choices(self, second_input=False):
        state = self.app.backend.state
        state.plugins["/graph/reverb"].ports += (
            Port("/graph/reverb/out_r", "Right Out", "audio", False),
        )
        state.connections.append(("/graph/reverb/out_r", "/graph/playback_2"))
        if second_input:
            state.plugins["/graph/reverb"].ports += (
                Port("/graph/reverb/in_r", "Right In", "audio", True),
            )
            state.connections.append(("/graph/capture_1", "/graph/reverb/in_r"))
        self.app.backend.publish()
        self.pump()
        before = list(self.app.state.connections)
        plugins = set(self.app.state.plugins)
        self.app.show_add_choices()
        self.press("Stereo (L+R)")
        self.choose_pedal("drive")
        return before, plugins

    def test_mono_stereo_before_option_preserves_existing_stereo_outputs(self):
        before, plugins = self.open_mono_stereo_choices()
        self.press("Insert before Night Hall")
        self.assertEqual(self.app.state.connections, before)
        self.assertEqual(set(self.app.state.plugins), plugins)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        edge = next(edge for edge in before if edge[1] == "/graph/reverb/in")
        self.assertEqual(set(self.app.state.connections), (set(before) - {edge}) | {
            (edge[0], instance + "/in"), (instance + "/out", edge[1]),
        })
        self.assertFalse(self.app.state.error)

    def test_mono_stereo_dual_option_keeps_separate_channels(self):
        before, plugins = self.open_mono_stereo_choices()
        self.press("Use two pedals (keep stereo)")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        self.assertIn("independent controls", scroll.children[0].text)
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        instances = set(self.app.state.plugins) - plugins
        self.assertEqual(len(instances), 2)
        expected = set(before[:-2])
        for source, target in before[-2:]:
            instance, = (instance for instance in instances
                         if (source, instance + "/in") in self.app.state.connections)
            expected.update(((source, instance + "/in"), (instance + "/out", target)))
        self.assertEqual(set(self.app.state.connections), expected)
        self.assertFalse(self.app.state.error)

    def test_mono_stereo_sum_requires_confirmation_and_fans_mono_to_both(self):
        before, plugins = self.open_mono_stereo_choices()
        self.press("Mix to mono (both outputs)")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        self.assertIn("unattenuated sum", scroll.children[0].text)
        self.assertIn("6 dB", scroll.children[0].text)
        self.assertIn("Stereo separation is lost", scroll.children[0].text)
        self.assertEqual(self.app.state.connections, before)
        self.assertEqual(set(self.app.state.plugins), plugins)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        self.assertEqual(set(self.app.state.connections), set(before[:-2]) | {
            ("/graph/reverb/out", instance + "/in"),
            ("/graph/reverb/out_r", instance + "/in"),
            (instance + "/out", "/graph/playback_1"),
            (instance + "/out", "/graph/playback_2"),
        })
        self.assertFalse(self.app.state.error)

    def test_mono_stereo_stale_confirmation_does_not_add_any_pedal(self):
        _, plugins = self.open_mono_stereo_choices()
        self.press("Use two pedals (keep stereo)")
        self.app.backend.connect_ports("/graph/drive/out", "/graph/playback_2")
        self.pump()
        before = list(self.app.state.connections)
        self.confirm()
        self.assertEqual(set(self.app.state.plugins), plugins)
        self.assertEqual(self.app.state.connections, before)
        self.assertIn("Output routing changed", self.app.state.error)

    def test_mono_stereo_before_option_asks_which_upstream_input_to_change(self):
        before, plugins = self.open_mono_stereo_choices(second_input=True)
        self.press("Insert before Night Hall")
        self.press("Input 1 > Night Hall / Right In")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        instance, = set(self.app.state.plugins) - plugins
        edge = ("/graph/capture_1", "/graph/reverb/in_r")
        self.assertEqual(set(self.app.state.connections), (set(before) - {edge}) | {
            (edge[0], instance + "/in"), (instance + "/out", edge[1]),
        })

    def test_physical_io_selection_replaces_only_its_connections(self):
        state = self.app.backend.state
        state.hardware_ports["/graph/playback_2"] = Port("/graph/playback_2", "Audio Out", "audio", True)
        state.hardware_ports["/graph/capture_2"] = Port("/graph/capture_2", "Audio In", "audio", False)
        self.app.backend.publish()
        self.pump()
        for old, new, name in (("/graph/playback_1", "/graph/playback_2", "Mono right"),
                               ("/graph/capture_1", "/graph/capture_2", "Input 2")):
            with self.subTest(endpoint=name):
                before = list(self.app.state.connections)
                edge, = (edge for edge in before if old in edge)
                self.app.graph.nodes[old].dispatch("on_release")
                role = "destination" if state.hardware_ports[old].incoming else "source"
                popup = next(widget for widget in Window.children if isinstance(widget, Popup))
                self.assertEqual(popup.title, f"Choose hardware {role}")
                self.press(name)
                self.assertEqual(self.app.state.connections, before)
                popup = next(widget for widget in Window.children if isinstance(widget, Popup))
                self.assertTrue(popup.title.startswith(f"Change hardware {role}: "))
                scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
                message = scroll.children[0].text
                if role == "destination":
                    self.assertIn(f"Use {name}:", message)
                else:
                    self.assertIn(f"Use {name} as the hardware {role} for 1 signal path:", message)
                replacement = tuple(new if path == old else path for path in edge)
                self.assertIn(" > ".join(self.app._port_name(path) for path in replacement), message)
                self.confirm()
                self.assertNotIn(edge, self.app.state.connections)
                self.assertIn(tuple(new if path == old else path for path in edge),
                              self.app.state.connections)
                self.assertTrue(all(link in self.app.state.connections for link in before if link != edge))

    def test_hardware_destination_choices_include_all_reported_audio_outputs_not_pedal_ports(self):
        state = self.app.backend.state
        for number in (2, 3):
            path = f"/graph/playback_{number}"
            state.hardware_ports[path] = Port(path, "Audio Out", "audio", True)
        state.hardware_ports["/graph/midi_out"] = Port("/graph/midi_out", "MIDI Out", "midi", True)
        self.app.backend.publish()
        self.pump()
        self.app.show_endpoint("/graph/playback_1")
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        choices = {widget.text for widget in scroll.children[0].children if isinstance(widget, Button)}
        self.assertEqual(choices, {"Stereo (L+R)", "Mono left", "Mono right",
                                   "Output 3 (selected channel only)"})

    def test_empty_board_input_starts_a_connected_path(self):
        state = self.app.backend.state
        state.plugins.clear()
        state.connections.clear()
        self.app.backend.publish()
        self.pump()
        self.assertEqual(len(self.app.graph.nodes), 3)
        self.assertFalse(self.app.graph.links)
        self.app.graph.nodes["/graph/capture_1"].dispatch("on_release")
        self.choose_pedal("drive")
        self.press("Continue")
        self.assertFalse(self.app.state.plugins)
        self.confirm()
        instance, = self.app.state.plugins
        self.assertEqual(self.app.state.connections, [
            ("/graph/capture_1", instance + "/in"),
            (instance + "/out", "/graph/playback_1"),
            (instance + "/out", "/graph/playback_2"),
        ])

    def test_stereo_output_mode_duplicates_mono_only_after_confirmation(self):
        before = list(self.app.state.connections)
        self.app.show_endpoint("/graph/playback_1")
        self.press("Stereo (L+R)")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        self.assertIn((before[-1][0], "/graph/playback_1"), self.app.state.connections)
        self.assertIn((before[-1][0], "/graph/playback_2"), self.app.state.connections)
        self.app.show_endpoint("/graph/playback_2")
        self.press("Mono left")
        self.confirm()
        self.assertEqual(self.app.state.connections, before)

    def test_stereo_output_mode_guides_the_missing_pedal_channel(self):
        state = self.app.backend.state
        state.plugins["/graph/reverb"].ports += (
            Port("/graph/reverb/out_r", "Right Out", "audio", False),
        )
        self.app.backend.publish()
        self.pump()
        before = list(self.app.state.connections)
        self.app.show_endpoint("/graph/playback_1")
        self.press("Stereo (L+R)")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertEqual(popup.title, "Choose stereo channels")
        self.press("Continue")
        self.assertEqual(self.app.state.connections, before)
        selector = next(widget for widget in popup.content.walk() if isinstance(widget, Spinner))
        selector.text = "Right Out"
        self.press("Continue")
        self.assertEqual(self.app.state.connections, before)
        self.confirm()
        self.assertIn(("/graph/reverb/out", "/graph/playback_1"), self.app.state.connections)
        self.assertIn(("/graph/reverb/out_r", "/graph/playback_2"), self.app.state.connections)

    def test_stale_output_mode_confirmation_does_not_mix_a_new_partner_feed(self):
        self.app.show_endpoint("/graph/playback_1")
        self.press("Stereo (L+R)")
        self.app.backend.connect_ports("/graph/drive/out", "/graph/playback_2")
        self.pump()
        before = list(self.app.state.connections)
        self.confirm()
        self.assertEqual(self.app.state.connections, before)
        self.assertIn("Output routing changed", self.app.state.error)

    def test_new_stereo_pedal_requires_explicit_left_and_right_output_choices(self):
        state = self.app.backend.state
        state.plugins.clear()
        state.connections.clear()
        template = self.app.backend._templates["urn:mock:drive"]
        template.ports += (Port(template.instance + "/out_r", "Right Out", "audio", False),)
        self.app.backend.publish()
        self.pump()
        self.app.show_catalog(source="/graph/capture_1")
        self.choose_pedal("drive")
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.press("Continue")
        self.assertFalse(self.app.state.plugins)
        fields = sorted((widget for widget in popup.content.walk()
                         if isinstance(widget, Spinner) and "Right Out" in widget.values),
                        key=lambda widget: -widget.y)
        self.assertEqual(len(fields), 2)
        fields[0].text, fields[1].text = "Audio Out", "Right Out"
        self.press("Continue")
        self.assertFalse(self.app.state.plugins)
        self.confirm()
        instance, = self.app.state.plugins
        self.assertEqual(self.app.state.connections, [
            ("/graph/capture_1", instance + "/in"),
            (instance + "/out", "/graph/playback_1"),
            (instance + "/out_r", "/graph/playback_2"),
        ])

    def test_cancelled_inspection_and_stale_results_do_not_add_a_pedal(self):
        self.app.backend.inspect_plugin = Mock(return_value="current-request")
        before = set(self.app.state.plugins)
        self.app.show_catalog(self.app.state.connections[0])
        self.choose_pedal("drive")
        state = self.app.backend.state
        state.plugin_info = state.plugins["/graph/drive"]
        state.plugin_info_request = "previous-request"
        state.plugin_info_loading = False
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app._pending_request, "current-request")
        popup = self.app._pending_popup
        popup.close_button.dispatch("on_release")
        self.assertIsNone(self.app._pending_request)
        popup.dismiss(animation=False)
        state.plugin_info_request = "current-request"
        self.app.backend.publish()
        self.pump()
        self.assertIsNone(self.app._pending_request)
        self.assertEqual(set(self.app.state.plugins), before)
        self.assertFalse(any(isinstance(widget, Popup) for widget in Window.children))

    def test_modal_header_close_is_aligned_and_does_not_confirm_changes(self):
        old_size = tuple(Window.system_size)
        try:
            for width, height in ((800, 480), (480, 320)):
                with self.subTest(size=(width, height)):
                    Window.system_size = (width, height)
                    action = Mock()
                    route = "Input 1 > " + "Long pedal name / " * 15 + "Output 1"
                    self.app._confirm("Connection", "Connection", action, route=route)
                    self.pump()
                    popup = next(widget for widget in Window.children if isinstance(widget, Popup))
                    self.assertEqual(popup.title, "Connection: " + route)
                    self.assertTrue(popup.title_label.markup)
                    self.assertEqual(popup.title_label.max_lines, 1)
                    self.assertLessEqual(popup.title_label.texture_size[0], popup.title_label.width + 1)
                    self.assertGreaterEqual(popup.close_button.width, dp(44))
                    self.assertGreaterEqual(popup.close_button.height, dp(44))
                    self.assertAlmostEqual(popup.title_label.height, popup.header.height)
                    self.assertAlmostEqual(popup.close_button.height, popup.header.height)
                    self.assertAlmostEqual(popup.close_button.center_y, popup.title_label.center_y)
                    self.assertAlmostEqual(popup.close_button.center_y, popup.header.center_y)
                    line = next(instruction for instruction in popup.close_button.canvas.after.children
                                if isinstance(instruction, Line))
                    self.assertAlmostEqual((line.points[0] + line.points[2]) / 2,
                                           popup.close_button.x + popup.close_button.width / 2)
                    self.assertAlmostEqual((line.points[1] + line.points[3]) / 2,
                                           popup.close_button.y + popup.close_button.height / 2)
                    self.assertLessEqual(popup.title_label.right + dp(8), popup.close_button.x + 1)
                    self.assertGreaterEqual(popup.close_button.y, popup.content.top + dp(4) - 1)
                    confirm = next(widget for widget in popup.content.walk()
                                   if isinstance(widget, Button) and widget.text == "Confirm")
                    self.assertAlmostEqual(confirm.width, confirm.parent.width)
                    self.assertLessEqual(confirm.top, popup.content.top)
                    scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
                    self.assertEqual(scroll.children[0].text, "Connection")
                    popup.close_button.dispatch("on_release")
                    self.assertNotIn(popup, self.app._route_popups)
                    action.assert_not_called()
                    popup.dismiss(animation=False)
                    self.pump()
        finally:
            Window.system_size = old_size

    def test_all_modal_types_use_header_close_instead_of_footer_cancel(self):
        for name, show in (("destinations", self.app.show_add_choices),
                           ("catalog", self.app.show_catalog),
                           ("ports", self.app._new_connection),
                           ("save", self.app.show_save),
                           ("boards", lambda: self.app.show_boards(None)),
                           ("status", self.app.show_connection_status)):
            with self.subTest(modal=name):
                before = list(self.app.state.connections)
                title = self.app.state.title
                show()
                self.pump()
                popup = next(widget for widget in Window.children if isinstance(widget, Popup))
                self.assertIs(popup.close_button.parent, popup.title_label.parent)
                self.assertEqual(popup.close_button.variant, "close")
                self.assertFalse(any(isinstance(widget, Button) and widget.text in ("Cancel", "Close")
                                     for widget in popup.content.walk()))
                popup.close_button.dispatch("on_release")
                self.assertIsNone(self.app.catalog_popup)
                self.assertIsNone(self.app.board_popup)
                self.assertNotIn(popup, self.app._route_popups)
                popup.dismiss(animation=False)
                self.pump()
                self.assertEqual(self.app.state.connections, before)
                self.assertEqual(self.app.state.title, title)

    def test_interrupted_inspection_can_retry_after_reconnection(self):
        self.app.backend.inspect_plugin = Mock(side_effect=("request-one", "request-two"))
        before = set(self.app.state.plugins)
        self.app.show_catalog(self.app.state.connections[0])
        self.choose_pedal("drive")
        self.app.backend.simulate_disconnect()
        self.pump()
        self.assertIn("Disconnected", self.app._inspect_message.text)
        self.assertTrue(self.app._inspect_retry.disabled)
        self.app.backend.reconnect()
        self.pump()
        self.assertFalse(self.app._inspect_retry.disabled)
        self.press("Retry")
        self.assertEqual(self.app._pending_request, "request-two")
        self.assertEqual(set(self.app.state.plugins), before)
        self.app.backend.inspect_plugin.assert_called_with("urn:mock:drive")

    def test_board_is_main_view_and_pedal_settings_return_to_it(self):
        self.assertEqual(self.app.view, "board")
        self.assertEqual(len(self.app.graph.nodes), 6)
        self.assertEqual(len(self.app.graph.links), 5)
        self.assertTrue(self.app.scroll.do_scroll_x)
        self.app.graph.nodes["/graph/drive"].dispatch("on_release")
        self.assertEqual(self.app.view, "plugin")
        self.app.effects_button.dispatch("on_release")
        self.assertEqual(self.app.view, "board")
        self.app.show_effects()
        self.app.show_plugin("/graph/delay")
        self.app.effects_button.dispatch("on_release")
        self.assertEqual(self.app.view, "effects")

    def test_graph_labels_only_the_recognized_stereo_outputs_left_and_right(self):
        state = self.app.backend.state
        state.plugins.clear()
        state.connections.clear()
        state.hardware_ports["/graph/playback_3"] = Port(
            "/graph/playback_3", "Audio Out", "audio", True,
        )
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.graph.nodes["/graph/playback_1"].text, "Output 1 (Left)\nAUDIO")
        self.assertEqual(self.app.graph.nodes["/graph/playback_2"].text, "Output 2 (Right)\nAUDIO")
        self.assertEqual(self.app.graph.nodes["/graph/playback_3"].text, "Output 3\nAUDIO")
        self.assertEqual(self.app.graph.nodes["/graph/capture_1"].text, "Input 1\nAUDIO")
        del state.hardware_ports["/graph/playback_2"]
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.graph.nodes["/graph/playback_1"].text, "Output 1\nAUDIO")

    def test_graph_positions_and_lines_move_together_and_updates_keep_pan(self):
        graph = self.app.graph
        graph.pos = (dp(20), dp(30))
        local = graph._coordinates["/graph/drive"]
        self.assertEqual(tuple(graph.nodes["/graph/drive"].pos),
                         (graph.x + local[0], graph.y + local[1]))
        line, points = graph._lines[0]
        self.assertAlmostEqual(line.points[0], graph.x + points[0])
        self.app.scroll.scroll_x = 0.6
        self.app.backend.set_parameter("/graph/drive", "gain", 12)
        self.pump()
        self.assertIs(self.app.graph, graph)
        self.assertEqual(self.app.scroll.scroll_x, 0.6)

    def test_plus_selects_actual_edge_and_catalog_insertion_is_confirmed(self):
        edge = self.app.state.connections[0]
        self.app.graph.links[0].dispatch("on_release")
        self.assertEqual(self.app.catalog_popup.title, "Choose a pedal")
        self.assertEqual(self.app._catalog_edges, (edge,))
        self.pump()
        self.app.catalog_search.text = "delay"
        self.assertEqual(len(self.app.catalog_choices.children), 1)
        self.app.catalog_choices.children[0].dispatch("on_release")
        self.pump()
        self.assertEqual(len(self.app.state.plugins), 4)
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertEqual(popup.title, "Insert pedal: Input 1 > Tape Echo > Amber Drive / Audio In")
        title = next(widget for widget in popup.walk() if isinstance(widget, Label) and widget.markup)
        self.assertEqual(title.text, "Insert pedal: [b]Input 1 > Tape Echo > Amber Drive / Audio In[/b]")
        self.assertTrue(title.shorten)
        self.assertEqual(title.max_lines, 1)
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        self.assertEqual(scroll.children[0].text,
                         "Only this connection changes. Live audio may briefly overlap or stop.")
        self.confirm()
        self.assertEqual(len(self.app.state.plugins), 5)
        self.assertNotIn(edge, self.app.state.connections)
        self.assertEqual(len(self.app.graph.links), 6)

    def test_confirmation_does_not_submit_when_connection_is_lost(self):
        action = Mock()
        self.app._confirm("Live edit", "Change this connection?", action)
        self.app.backend.simulate_disconnect()
        self.pump()
        self.confirm()
        action.assert_not_called()

    def test_connection_endpoints_are_in_the_header_not_a_separate_body_row(self):
        edge = ("/graph/capture_1", "/graph/playback_1")
        self.app.backend.connect_ports(*edge)
        self.pump()
        self.app.show_connection(edge)
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        self.assertEqual(popup.title, "Connection: Input 1 > Output 1")
        title = next(widget for widget in popup.walk() if isinstance(widget, Label) and widget.markup)
        self.assertEqual(title.text, "Connection: [b]Input 1 > Output 1[/b]")
        self.assertFalse(title.bold)
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        choices = scroll.children[0]
        self.assertEqual({widget.text for widget in choices.children},
                         {"Insert pedal", "Disconnect"})
        self.assertTrue(all(not widget.disabled for widget in choices.children))

    def test_connection_heading_escapes_endpoint_names_before_bold_styling(self):
        self.app.backend.state.plugins["/graph/drive"].name = "[b]Drive[/b] & Co"
        self.app.backend.publish()
        self.pump()
        self.app.show_connection(("/graph/drive/out", "/graph/chorus/in"))
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        title = next(widget for widget in popup.walk() if isinstance(widget, Label) and widget.markup)
        self.assertEqual(title.text, "Connection: [b]&bl;b&br;Drive&bl;/b&br; &amp; Co / Audio Out"
                         " > Glass Chorus / Audio In[/b]")

    def test_save_as_new_preserves_mock_edit_and_removal_returns_to_board(self):
        self.app.backend.add_plugin("urn:mock:drive")
        self.pump()
        self.app.show_save()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        name = next(widget for widget in popup.content.walk() if isinstance(widget, TextInput))
        name.text = "Touchscreen edit"
        save = next(widget for widget in popup.content.walk()
                    if isinstance(widget, Button) and widget.text == "Save as new")
        save.dispatch("on_release")
        self.pump()
        self.assertEqual(self.app.state.title, "Touchscreen edit")
        self.assertFalse(self.app.state.modified)
        self.app.show_plugin("/graph/drive")
        self.app.backend.remove_plugin("/graph/drive")
        self.pump()
        self.assertEqual(self.app.view, "board")
        self.assertNotIn("/graph/drive", self.app.graph.nodes)

    def test_parallel_channels_have_one_picker_not_overlapping_add_buttons(self):
        state = self.app.backend.state
        state.plugins["/graph/drive"].ports += (
            Port("/graph/drive/out_r", "Right Out", "audio", False),
        )
        state.plugins["/graph/chorus"].ports += (
            Port("/graph/chorus/in_r", "Right In", "audio", True),
        )
        state.connections.append(("/graph/drive/out_r", "/graph/chorus/in_r"))
        self.app.backend.publish()
        self.pump()
        self.assertEqual(len(self.app.graph.links), 5)
        self.app.show_link_group = Mock()
        self.app.graph.links[1].dispatch("on_release")
        self.app.show_link_group.assert_called_once_with((
            ("/graph/drive/out", "/graph/chorus/in"),
            ("/graph/drive/out_r", "/graph/chorus/in_r"),
        ))

    def test_connection_indicator_and_jack_stats_replace_status_text_and_toolbar_retry(self):
        self.assertEqual(self.app.connection_indicator.variant, "demo")
        self.assertEqual(self.app.notice.text, "Demo / no audio")
        self.assertIsNone(self.app.jack_load_label.parent)
        state = self.app.backend.state
        state.backend = "MODEP"
        state.cpu, state.xruns = 4.2, 0
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.connection_indicator.variant, "online")
        self.assertEqual(self.app.jack_load_label.text, "4%")
        self.assertEqual(self.app.xruns_label.text, "0")
        self.assertIs(self.app.jack_load_label.parent, self.app.status_row)
        self.assertEqual(self.app.notice.text, "")
        self.assertIsNone(self.app.reconnect_button.parent)
        self.assertEqual(self.app.connect_button.text, "Advanced")
        state.xruns = 12
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.xruns_label.text, "12")
        self.app.backend.simulate_disconnect()
        self.pump()
        self.assertEqual(self.app.connection_indicator.variant, "offline")
        self.assertEqual(self.app.recovery_action, "Retry")
        self.assertEqual(self.app.reconnect_button.text, "")
        self.assertIs(self.app.reconnect_button.parent, self.app.status_row)
        self.assertNotIn(self.app.reconnect_button, self.app.footer.children)
        self.assertIsNone(self.app.jack_load_label.parent)
        self.assertEqual(self.app.jack_load_label.text, "--")
        self.assertEqual(self.app.xruns_label.text, "--")
        self.app.reconnect_button.dispatch("on_release")
        self.pump()
        self.assertIsNone(self.app.reconnect_button.parent)

    def test_retry_is_hidden_during_automatic_connect_and_resync_is_contextual(self):
        state = self.app.backend.state
        state.backend = "MODEP"
        state.connected, state.loading, state.status = False, True, "Connecting"
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.connection_indicator.variant, "pending")
        self.assertIsNone(self.app.reconnect_button.parent)
        state.connected, state.loading = True, False
        state.resync_required = True
        state.error = "Cannot read plugin controls. Tap Resync."
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.connection_indicator.variant, "resync")
        self.assertEqual(self.app.recovery_action, "Resync")
        self.assertIs(self.app.reconnect_button.parent, self.app.status_row)
        self.assertEqual(self.app.notice.text, state.error)
        self.app.reconnect_button.dispatch("on_release")
        self.pump()
        self.assertFalse(self.app.state.resync_required)
        self.assertEqual(self.app.connection_indicator.variant, "online")
        self.assertIsNone(self.app.reconnect_button.parent)

    def test_save_icon_stays_with_board_name_including_the_pedal_editor(self):
        self.assertEqual(self.app.save_button.variant, "saved")
        self.app.backend.set_parameter("/graph/drive", "gain", 12)
        self.pump()
        self.assertEqual(self.app.save_button.variant, "unsaved")
        self.assertNotIn("UNSAVED", self.app.notice.text)
        title = self.app.state.title
        self.app.show_plugin("/graph/drive")
        self.pump()
        self.assertEqual(self.app.heading.text, title)
        self.assertEqual(self.app.editor_heading.text, "Amber Drive")
        self.assertIs(self.app.save_button.parent, self.app.header)
        self.assertLessEqual(self.app.content.height, self.app.scroll.height)
        self.app.backend.save_board("Edited board", True)
        self.pump()
        self.assertEqual(self.app.heading.text, "Edited board")
        self.assertEqual(self.app.save_button.variant, "saved")
        self.app.backend.state.bundle = ""
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.save_button.variant, "unsaved")

    def test_header_contains_status_and_save_without_a_body_status_row(self):
        state = self.app.backend.state
        state.backend, state.cpu, state.xruns = "MODEP", 99.8, 123456
        self.app.backend.publish()
        self.pump()
        self.assertEqual(list(reversed(self.app.root.children)),
                         [self.app.header, self.app.scroll, self.app.footer])
        self.assertIs(self.app.status_row.parent, self.app.header)
        self.assertIs(self.app.notice.parent, None)
        self.assertNotIn(self.app.save_button, self.app.footer.children)
        graph = self.app.graph
        self.app.scroll.scroll_x = 0.6
        state.xruns = 1234567
        self.app.backend.publish()
        self.pump()
        self.assertIs(self.app.graph, graph)
        self.assertEqual(self.app.scroll.scroll_x, 0.6)
        for width, height in ((800, 480), (480, 320), (1024, 600)):
            with self.subTest(size=(width, height)):
                self.app.root.size = (dp(width), dp(height))
                self.pump()
                self.assertGreater(self.app.title_area.width, dp(80))
                for child in self.app.header.children:
                    self.assertGreaterEqual(child.x, self.app.header.x)
                    self.assertLessEqual(child.right, self.app.header.right + 0.01)
                for metric in (self.app.jack_load_label, self.app.xruns_label):
                    self.assertGreaterEqual(metric.width, dp(44))
                    self.assertEqual(metric.text_size, metric.size)
                    self.assertEqual(tuple(metric.badge_background.size), (metric.width, dp(44)))
                    self.assertAlmostEqual(metric.badge_background.pos[1] + dp(22), metric.center_y)
        self.assertEqual(self.app.jack_load_label.text, "100%")
        self.assertEqual(self.app.xruns_label.text, "1234567")
        for metric in (self.app.jack_load_label, self.app.xruns_label):
            self.assertFalse(metric.on_touch_down(Mock(pos=metric.center, is_mouse_scrolling=False)))
            self.assertEqual(metric.state, "normal")
            metric.dispatch("on_release")
        self.pump()
        self.assertFalse(any(isinstance(widget, Popup) for widget in Window.children))
        self.app.connection_indicator.dispatch("on_release")
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        self.assertIn("JACK load: 100%", scroll.children[0].text)
        self.assertIn("xruns: 1234567", scroll.children[0].text)

    def test_header_save_icon_opens_existing_save_dialog_and_tracks_saved_state(self):
        self.app.backend.set_parameter("/graph/drive", "gain", 12)
        self.pump()
        self.app.save_button.dispatch("on_release")
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        name = next(widget for widget in popup.content.walk() if isinstance(widget, TextInput))
        name.text = "Header save"
        save = next(widget for widget in popup.content.walk()
                    if isinstance(widget, Button) and widget.text == "Save as new")
        save.dispatch("on_release")
        self.pump()
        self.assertEqual(self.app.heading.text, "Header save")
        self.assertEqual(self.app.save_button.variant, "saved")
        self.assertIs(self.app.save_button.parent, self.app.header)
        self.app.backend.simulate_disconnect()
        self.pump()
        self.assertTrue(self.app.save_button.disabled)

    def test_all_icon_strokes_are_halved_with_fractional_width_rendering(self):
        original_widths = {
            "online": [1.8] * 4,
            "offline": [1.8] * 4 + [2],
            "saved": [1.6, 1.5, 1.8],
            "unsaved": [1.6, 1.5, 1.5],
            "demo": [1.8] * 3,
            "resync": [1.8] * 2,
            "xruns": [1.8] * 2,
            "pending": [1.8] * 4,
            "retry": [1.8] * 4,
            "load": [1.5] * 9,
            "boards": [1.6] * 4,
            "options": [1.5] * 6,
            "close": [1.8] * 2,
        }
        for variant, widths in original_widths.items():
            with self.subTest(icon=variant):
                self.app.save_button.set_status(variant, self.app.save_button.tint)
                lines = [instruction for instruction in self.app.save_button.canvas.after.children
                         if isinstance(instruction, Line)]
                self.assertEqual(len(lines), len(widths))
                for line, original in zip(lines, widths):
                    self.assertAlmostEqual(line.width, dp(original / 2))
                    self.assertTrue(line.force_custom_drawing_method)

    def test_pending_values_do_not_add_a_retry_and_full_errors_are_scrollable(self):
        state = self.app.backend.state
        state.backend = "MODEP"
        state.plugins["/graph/drive"].sent["gain"] = 12
        self.app.backend.publish()
        self.pump()
        self.app.show_plugin("/graph/delay")
        self.pump()
        self.assertEqual(self.app.notice.text, "")
        self.app.show_plugin("/graph/drive")
        self.pump()
        self.assertNotIn("SENT", self.app.plugin_bypass.text)
        self.assertEqual(self.app.state.plugins["/graph/drive"].sent["gain"], 12)
        self.app.show_plugin("/graph/delay")
        self.pump()
        self.assertIsNone(self.app.reconnect_button.parent)
        self.assertEqual(len(self.app.controls), 4)
        self.assertLessEqual(self.app.content.height, self.app.scroll.height)
        state.error = "Full diagnostic details. " * 800
        state.resync_required = True
        self.app.backend.publish()
        self.pump()
        self.app.connection_indicator.dispatch("on_release")
        self.pump()
        popup = next(widget for widget in Window.children if isinstance(widget, Popup))
        scroll = next(widget for widget in popup.content.walk() if isinstance(widget, ScrollView))
        self.assertIn(state.error, scroll.children[0].text)
        self.assertGreater(scroll.children[0].height, scroll.height)
