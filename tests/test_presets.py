from copy import deepcopy
import unittest
from unittest.mock import Mock
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from depeche_modep.mock import MockBackend
from depeche_modep.modep import ModepBackend
from depeche_modep.model import Pedalboard, Plugin, PluginPreset, State
from depeche_modep.protocol import ProtocolError, apply_message, apply_metadata
from test_core import metadata


PRESET_URI = "file:///home/patch/.lv2/drive.presets/Soft%20Voice.ttl#preset"


def preset_metadata():
    raw = metadata()
    raw["presets"] = [
        {"uri": PRESET_URI, "label": "Soft Voice"},
        {"uri": "urn:drive:bright", "label": "Bright Voice"},
    ]
    return raw


class PresetMetadataTests(unittest.TestCase):
    def test_metadata_and_replay_preserve_preset_identity(self):
        plugin = Plugin("/graph/drive", "urn:drive", "Drive")
        apply_metadata(plugin, preset_metadata())
        self.assertEqual(plugin.presets[0], PluginPreset(PRESET_URI, "Soft Voice"))
        state = State("MODEP", loading=True, plugins={plugin.instance: plugin})
        apply_message(state, f"preset {plugin.instance} {PRESET_URI}", lambda _: None)
        self.assertEqual(plugin.preset, PRESET_URI)
        self.assertFalse(state.modified)
        state.loading = False
        apply_message(state, f"preset {plugin.instance} urn:drive:bright", lambda _: None)
        self.assertTrue(state.modified)
        apply_message(state, f"preset {plugin.instance} null", lambda _: None)
        self.assertEqual(plugin.preset, "")
        apply_message(state, f"preset {plugin.instance} {PRESET_URI}", lambda _: None)
        apply_message(state, f"preset {plugin.instance} ", lambda _: None)
        self.assertEqual(plugin.preset, "")
        apply_metadata(plugin, metadata())
        self.assertEqual(plugin.presets, ())

    def test_invalid_metadata_and_preset_events_are_explicit_errors(self):
        for presets in (
            None, {}, [False], [{}], [{"uri": "urn:test", "label": ""}],
            [{"uri": "urn:test\nbad", "label": "Bad"}],
            [{"uri": "urn:test", "label": 3}],
            [{"uri": "urn:test", "label": "One"}, {"uri": "urn:test", "label": "Two"}],
        ):
            with self.subTest(presets=presets):
                raw = metadata()
                raw["presets"] = presets
                with self.assertRaises(ValueError):
                    apply_metadata(Plugin("/graph/drive", "urn:drive", "Drive"), raw)
        for message in ("preset /graph/drive", "preset /graph/missing urn:test",
                        "preset /graph/drive urn:with spaces"):
            with self.assertRaises(ProtocolError):
                apply_message(State("MODEP"), message, lambda _: None)


class PresetCommandTests(unittest.TestCase):
    def setUp(self):
        self.backend = ModepBackend("http://127.0.0.1:9999", lambda _: None)
        self.backend.state.connected = True
        self.plugin = Plugin("/graph/drive", "urn:drive", "Drive")
        apply_metadata(self.plugin, preset_metadata())
        self.plugin.values["gain"] = 8
        self.backend.state.plugins[self.plugin.instance] = self.plugin
        self.backend._socket = Mock()
        self.backend._http = Mock(return_value=True)

    def test_load_uses_encoded_http_uri_and_waits_for_observed_parameters(self):
        self.backend.load_preset(self.plugin.instance, PRESET_URI)
        self.backend._commands()
        route, = self.backend._http.call_args.args
        self.assertEqual(urlsplit(route).path, "effect/preset/load//graph/drive")
        self.assertEqual(parse_qs(urlsplit(route).query), {"uri": [PRESET_URI]})
        self.assertEqual(self.plugin.preset, PRESET_URI)
        self.assertEqual(self.plugin.values["gain"], 8)
        self.assertTrue(self.backend.state.modified)
        self.assertFalse(self.backend.state.editing)
        apply_message(self.backend.state, "param_set /graph/drive gain 20", lambda _: None)
        self.assertEqual(self.plugin.displayed_value("gain"), 20)

    def test_parameters_are_sent_before_preset_and_observed_updates_replace_them(self):
        self.backend.set_parameter(self.plugin.instance, "gain", 19)
        self.backend.load_preset(self.plugin.instance, PRESET_URI)
        self.backend._commands()
        self.backend._socket.send.assert_called_once_with("param_set /graph/drive/gain 19")
        self.backend._http.assert_not_called()
        self.backend._commands()
        self.assertEqual(self.plugin.displayed_value("gain"), 19)
        apply_message(self.backend.state, "param_set /graph/drive gain 20", lambda _: None)
        self.assertFalse(self.plugin.sent)
        self.assertEqual(self.plugin.displayed_value("gain"), 20)

    def test_invalid_and_stale_requests_never_touch_the_server(self):
        for instance, uri in (("/graph/missing", PRESET_URI), (self.plugin.instance, "urn:unknown")):
            with self.subTest(instance=instance, uri=uri):
                self.backend.load_preset(instance, uri)
                self.backend._commands()
                self.backend._http.assert_not_called()
                self.assertTrue(self.backend.state.error)
        self.assertEqual(self.plugin.preset, "")
        self.assertFalse(self.backend.state.modified)

    def test_disconnected_loading_and_resync_requests_are_rejected(self):
        for attribute, value in (("connected", False), ("loading", True), ("resync_required", True)):
            with self.subTest(attribute=attribute):
                old = getattr(self.backend.state, attribute)
                setattr(self.backend.state, attribute, value)
                self.backend.load_preset(self.plugin.instance, PRESET_URI)
                self.backend._commands()
                self.backend._http.assert_not_called()
                self.assertTrue(self.backend.state.error)
                setattr(self.backend.state, attribute, old)

    def test_rejected_or_uncertain_load_requires_explicit_resync(self):
        for response in (False, {"ok": True}, URLError("connection lost")):
            with self.subTest(response=response):
                self.setUp()
                if isinstance(response, Exception):
                    self.backend._http.side_effect = response
                else:
                    self.backend._http.return_value = response
                self.backend.load_preset(self.plugin.instance, PRESET_URI)
                self.backend._commands()
                self.assertEqual(self.plugin.preset, "")
                self.assertTrue(self.backend.state.resync_required)
                self.assertIn("Resync", self.backend.state.error)
                self.assertFalse(self.backend.state.editing)
                self.backend._http.reset_mock()
                self.backend.load_preset(self.plugin.instance, PRESET_URI)
                self.backend._commands()
                self.backend._http.assert_not_called()
                self.backend.reconnect()
                self.assertFalse(self.backend._edit_warning)

    def test_board_loading_and_reconnect_discard_queued_presets(self):
        self.backend.load_preset(self.plugin.instance, PRESET_URI)
        self.backend._discard_commands()
        self.backend._commands()
        self.backend._http.assert_not_called()
        self.backend.state.boards = [Pedalboard("/boards/new", "New")]
        self.backend._http.return_value = {"ok": True}
        self.backend.load_preset(self.plugin.instance, PRESET_URI)
        self.backend.load_board("/boards/new")
        self.backend._commands()
        self.backend._http.assert_called_once_with(
            "pedalboard/load_bundle/", {"bundlepath": "/boards/new", "isDefault": "0"},
        )


class MockPresetTests(unittest.TestCase):
    def test_load_changes_only_selected_pedal_and_survives_save_reload(self):
        backend = MockBackend(lambda _: None)
        backend.load_board("mock:synth")
        plugin = backend.state.plugins["/graph/synth"]
        before = deepcopy(backend.state)
        selected = next(preset for preset in plugin.presets if preset.name == "Glass Pad")
        backend.load_preset(plugin.instance, selected.uri)
        self.assertEqual(plugin.preset, selected.uri)
        self.assertEqual(plugin.values["attack"], 0.8)
        self.assertEqual(backend.state.connections, before.connections)
        self.assertEqual(backend.state.plugins["/graph/delay"], before.plugins["/graph/delay"])
        self.assertTrue(backend.state.modified)
        backend.save_board("Preset test", True)
        saved = backend.state.bundle
        backend.load_board("mock:guitar")
        backend.load_board(saved)
        self.assertEqual(backend.state.plugins["/graph/synth"].preset, selected.uri)
        self.assertEqual(backend.state.plugins["/graph/synth"].values["attack"], 0.8)

    def test_unknown_and_disconnected_presets_leave_controls_unchanged(self):
        backend = MockBackend(lambda _: None)
        backend.load_board("mock:synth")
        plugin = backend.state.plugins["/graph/synth"]
        before = deepcopy(plugin)
        backend.load_preset(plugin.instance, "urn:unknown")
        self.assertEqual(plugin, before)
        self.assertTrue(backend.state.error)
        backend.simulate_disconnect()
        backend.load_preset(plugin.instance, plugin.presets[0].uri)
        self.assertEqual(plugin, before)
        self.assertIn("disconnected", backend.state.error)


if __name__ == "__main__":
    unittest.main()
