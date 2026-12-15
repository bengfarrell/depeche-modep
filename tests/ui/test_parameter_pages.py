"""Graphical-session tests; intentionally separate from headless core tests."""

import unittest

from kivy.clock import Clock
from kivy.metrics import dp

from depeche_modep.model import Parameter
from depeche_modep.ui import PedalboardApp


class ParameterPageTests(unittest.TestCase):
    def setUp(self):
        self.app = PedalboardApp()
        self.app.root = self.app.build()
        self.app.root.size = (dp(800), dp(480))
        self.app.on_start()
        self.pump()
        self.app.show_plugin("/graph/delay")
        self.pump()

    def tearDown(self):
        self.app.on_stop()
        self.app._refresh_trigger.cancel()
        self.app.root.clear_widgets()
        self.pump()

    def pump(self):
        for _ in range(4):
            Clock.tick()

    def test_four_controls_fit_without_scroll_and_page_boundaries_are_disabled(self):
        self.assertEqual(list(self.app.controls), ["time", "feedback", "mix", "mode"])
        self.assertEqual(self.app.page_label.text, "1 of 2")
        self.assertFalse(self.app.scroll.do_scroll_y)
        self.assertLessEqual(self.app.content.height, self.app.scroll.height)
        self.assertTrue(self.app.previous_button.disabled)
        self.assertFalse(self.app.next_button.disabled)
        self.app.next_button.dispatch("on_release")
        self.pump()
        self.assertEqual(list(self.app.controls), ["tone", "wow"])
        self.assertEqual(self.app.page_label.text, "2 of 2")
        self.assertFalse(self.app.previous_button.disabled)
        self.assertTrue(self.app.next_button.disabled)
        self.app.change_parameter_page(1)
        self.assertEqual(self.app.parameter_page, 1)
        self.app.previous_button.dispatch("on_release")
        self.assertEqual(self.app.parameter_page, 0)

    def test_edits_and_off_page_updates_survive_navigation(self):
        self.app.controls["time"].control.value = 0.8
        self.pump()
        edited = self.app.state.plugins["/graph/delay"].values["time"]
        self.app.change_parameter_page(1)
        self.pump()
        self.app.backend.set_parameter("/graph/delay", "feedback", 77)
        self.pump()
        self.assertEqual(self.app.parameter_page, 1)
        self.app.controls["wow"].control.value = 0.75
        self.pump()
        self.app.change_parameter_page(-1)
        self.pump()
        plugin = self.app.state.plugins["/graph/delay"]
        self.assertEqual(plugin.values["time"], edited)
        self.assertEqual(plugin.values["feedback"], 77)
        self.assertEqual(plugin.values["wow"], 75)
        self.assertEqual(self.app.controls["feedback"].value_label.text, "77 %")

    def test_single_page_empty_editor_and_new_plugin_reset(self):
        self.app.change_parameter_page(1)
        self.app.show_plugin("/graph/drive")
        self.pump()
        self.assertEqual(self.app.parameter_page, 0)
        self.assertEqual(self.app.page_label.text, "1 of 1")
        self.assertTrue(self.app.previous_button.disabled)
        self.assertTrue(self.app.next_button.disabled)
        self.app.backend.state.plugins["/graph/drive"].parameters.clear()
        self.app.backend.publish()
        self.pump()
        self.assertFalse(self.app.controls)
        self.assertEqual(self.app.page_label.text, "1 of 1")
        self.assertFalse(self.app.scroll.do_scroll_y)

    def test_resize_preserves_visible_controls_and_avoids_clipping(self):
        self.app.change_parameter_page(1)
        self.app.root.size = (dp(480), dp(320))
        self.pump()
        self.assertEqual(self.app.page_size, 1)
        self.assertEqual(self.app.parameter_page, 4)
        self.assertEqual(list(self.app.controls), ["tone"])
        self.assertLessEqual(self.app.content.height, self.app.scroll.height)
        self.app.root.size = (dp(1024), dp(600))
        self.pump()
        self.assertEqual(self.app.page_size, 4)
        self.assertEqual(self.app.parameter_page, 1)
        self.assertEqual(list(self.app.controls), ["tone", "wow"])
        self.assertLessEqual(self.app.content.height, self.app.scroll.height)

    def test_metadata_change_clamps_last_page_and_board_change_resets(self):
        plugin = self.app.backend.state.plugins["/graph/delay"]
        for index in range(3):
            parameter = Parameter(f"extra{index}", f"Extra {index}", 0, 1, 0.5)
            plugin.parameters[parameter.symbol] = parameter
        self.app.backend.publish()
        self.pump()
        self.app.change_parameter_page(2)
        self.pump()
        self.assertEqual(self.app.page_label.text, "3 of 3")
        self.assertEqual(list(self.app.controls), ["extra2"])
        for index in range(3):
            plugin.parameters.pop(f"extra{index}")
        self.app.backend.publish()
        self.pump()
        self.assertEqual(self.app.page_label.text, "2 of 2")
        self.app.backend.load_board("mock:synth")
        self.pump()
        self.assertEqual(self.app.parameter_page, 0)
        self.assertEqual(self.app.page_label.text, "1 of 1")

    def test_bypass_and_back_remain_available_and_lists_still_scroll(self):
        self.app.change_parameter_page(1)
        self.app.routes_button.dispatch("on_release")
        self.pump()
        self.assertTrue(self.app.state.plugins["/graph/delay"].bypassed)
        self.app.backend.simulate_disconnect()
        self.pump()
        self.assertTrue(self.app.routes_button.disabled)
        self.assertTrue(all(control.control.disabled for control in self.app.controls.values()))
        self.assertFalse(self.app.reconnect_button.disabled)
        self.app.effects_button.dispatch("on_release")
        self.pump()
        self.assertEqual(self.app.view, "board")
        self.assertTrue(self.app.scroll.do_scroll_y)
        self.app.show_board()
        self.assertTrue(self.app.scroll.do_scroll_y)


if __name__ == "__main__":
    unittest.main()
