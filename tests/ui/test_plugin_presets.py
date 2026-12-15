from copy import deepcopy
import unittest
from unittest.mock import Mock

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.popup import Popup

from depeche_modep.model import Parameter, PluginPreset
from depeche_modep.ui import PedalboardApp


class PluginPresetTests(unittest.TestCase):
    def setUp(self):
        self.app = PedalboardApp()
        self.app.root = self.app.build()
        self.app.root.size = (dp(800), dp(480))
        self.app.on_start()
        self.app.backend.load_board("mock:synth")
        self.pump()
        self.app.show_plugin("/graph/synth")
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
        popup = self.app._route_popups[-1]
        self.assertEqual(popup.title, "Load preset")
        action = next(widget for widget in popup.content.walk()
                      if isinstance(widget, Button) and widget.text == "Confirm")
        action.dispatch("on_release")
        self.pump()

    def test_browsing_and_closing_are_read_only(self):
        before = deepcopy(self.app.backend.state)
        self.app.presets_button.dispatch("on_release")
        self.pump()
        self.assertEqual(len(self.app.preset_choices.children), 3)
        self.app.preset_search.text = "gLaSs"
        self.assertEqual(len(self.app.preset_choices.children), 1)
        self.assertEqual(self.app.preset_choices.children[0].text, "Glass Pad")
        self.app.preset_popup.close_button.dispatch("on_release")
        self.pump()
        self.assertIsNone(self.app.preset_popup)
        self.assertEqual(self.app.backend.state, before)

    def test_load_requires_confirmation_updates_controls_and_keeps_parameter_page(self):
        plugin = self.app.backend.state.plugins["/graph/synth"]
        for index in range(4):
            parameter = Parameter(f"extra{index}", f"Extra {index}", 0, 1, 0)
            plugin.parameters[parameter.symbol] = parameter
        self.app.backend.publish()
        self.pump()
        self.app.change_parameter_page(1)
        self.app.show_presets()
        self.app.preset_search.text = "Glass"
        self.app.preset_choices.children[0].dispatch("on_release")
        self.pump()
        self.assertEqual(plugin.values["attack"], 0.02)
        self.confirm()
        self.assertEqual(self.app.state.plugins["/graph/synth"].values["attack"], 0.8)
        self.assertTrue(self.app.state.modified)
        self.assertEqual(self.app.parameter_page, 1)
        self.app.change_parameter_page(-1)
        self.pump()
        self.assertEqual(self.app.controls["attack"].value_label.text, "0.8 s")
        self.app.show_presets()
        self.assertIn("Last selected: Glass Pad", self.app.preset_message.text)

    def test_empty_and_no_matching_presets_are_explicit(self):
        self.app.show_presets()
        self.app.preset_search.text = "no matching voice"
        self.assertIn("No matching presets", self.app.preset_choices.children[0].text)
        self.app.preset_popup.dismiss()
        self.app.show_plugin("/graph/delay")
        self.app.show_presets()
        self.assertIn("No presets exposed by MODEP", self.app.preset_choices.children[0].text)

    def test_disconnect_disables_choices_and_board_change_closes_popup(self):
        self.app.show_presets()
        choices = self.app.preset_choices.children[:]
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.preset_choices.children, choices)
        self.app.backend.simulate_disconnect()
        self.pump()
        self.assertIn("Disconnected", self.app.preset_message.text)
        self.assertTrue(all(choice.disabled for choice in self.app.preset_choices.children))
        self.assertTrue(self.app.presets_button.disabled)
        self.app.backend.reconnect()
        self.pump()
        self.assertTrue(all(not choice.disabled for choice in self.app.preset_choices.children))
        self.app.backend.load_board("mock:guitar")
        self.pump()
        self.assertIsNone(self.app.preset_popup)

    def test_stale_confirmation_does_not_apply_to_another_board(self):
        self.app.show_presets()
        self.app.preset_choices.children[0].dispatch("on_release")
        self.pump()
        popup = self.app._route_popups[-1]
        action = next(widget for widget in popup.content.walk()
                      if isinstance(widget, Button) and widget.text == "Confirm")
        self.app.backend.load_board("mock:guitar")
        self.pump()
        action.dispatch("on_release")
        self.assertNotIn("/graph/synth", self.app.backend.state.plugins)
        self.assertFalse(self.app.backend.state.modified)

    def test_presets_keep_four_controls_and_footer_accessible_at_small_sizes(self):
        self.assertEqual(self.app.page_size, 4)
        self.assertEqual(len(self.app.controls), 4)
        for width, height in ((800, 480), (480, 320)):
            self.app.root.size = (dp(width), dp(height))
            self.pump()
            for widget in self.app.footer.children:
                with self.subTest(width=width, widget=getattr(widget, "text", "")):
                    self.assertGreaterEqual(widget.width, dp(44))
                    self.assertGreaterEqual(widget.x, self.app.footer.x)
                    self.assertLessEqual(widget.right, self.app.footer.right + dp(1))
                    self.assertLessEqual(widget.texture_size[1], widget.height)

    def test_large_lists_are_paged_searchable_and_load_by_uri(self):
        self.app.backend.state.plugins["/graph/synth"].presets = tuple(
            PluginPreset(f"urn:voice:{index}", f"Voice {index:02d}") for index in range(45)
        )
        self.app.backend.publish()
        self.pump()
        self.app.show_presets()
        self.assertEqual(len(self.app.preset_choices.children), 20)
        self.assertEqual(self.app.preset_page_label.text, "1 of 3")
        self.app.preset_next.dispatch("on_release")
        self.assertEqual(len(self.app.preset_choices.children), 20)
        self.app.preset_next.dispatch("on_release")
        self.assertEqual(len(self.app.preset_choices.children), 5)
        self.assertTrue(self.app.preset_next.disabled)
        self.app.preset_search.text = "Voice 44"
        self.assertEqual(self.app.preset_page, 0)
        self.assertEqual(len(self.app.preset_choices.children), 1)
        self.app.backend.load_preset = Mock()
        self.app.preset_choices.children[0].dispatch("on_release")
        self.pump()
        self.confirm()
        self.app.backend.load_preset.assert_called_once_with("/graph/synth", "urn:voice:44")


if __name__ == "__main__":
    unittest.main()
