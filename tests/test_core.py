import math
import unittest

from depeche_modep.mock import MockBackend
from depeche_modep.model import Parameter, State, parameters_from_metadata
from depeche_modep.protocol import ProtocolError, apply_message, apply_metadata


def metadata():
    return {
        "name": "Drive", "label": "Amber Drive", "category": ["Distortion"],
        "ports": {
            "audio": {
                "input": [{"symbol": "in", "name": "Audio In"}],
                "output": [{"symbol": "out", "name": "Audio Out"}],
            },
            "control": {"input": [
            {"symbol": "gain", "name": "Gain", "ranges": {
                "minimum": 0, "maximum": 24, "default": 8,
            }, "units": {"symbol": "dB"}, "properties": []},
        ]}},
    }


class ParameterTests(unittest.TestCase):
    def test_logarithmic_mapping_round_trip_and_bounds(self):
        parameter = Parameter("freq", "Frequency", 20, 20000, 1000, logarithmic=True)
        self.assertAlmostEqual(parameter.from_normalized(0.5), math.sqrt(20 * 20000))
        self.assertAlmostEqual(parameter.to_normalized(parameter.from_normalized(0.3)), 0.3)
        self.assertEqual(parameter.clamp(0), 20)
        self.assertEqual(parameter.clamp(30000), 20000)
        with self.assertRaises(ValueError):
            parameter.clamp(float("nan"))

    def test_discrete_and_zero_based_log_controls(self):
        integer = Parameter("time", "Time", 20, 2000, 400, integer=True)
        self.assertEqual(integer.clamp(420.6), 421)
        choice = Parameter("mode", "Mode", 0, 5, 0, choices=((0, "Clean"), (5, "Tape")))
        self.assertEqual(choice.clamp(4), 5)
        self.assertEqual(choice.format(5), "Tape")
        toggle = Parameter("on", "On", 0, 1, 0, toggled=True)
        self.assertEqual(toggle.clamp(0.4), 0)
        self.assertEqual(toggle.clamp(0.8), 1)
        zero_log = Parameter("depth", "Depth", 0, 100, 50, logarithmic=True)
        self.assertEqual(zero_log.from_normalized(0.5), 50)

    def test_metadata_filters_host_managed_and_unsupported_ports(self):
        raw = metadata()
        ports = raw["ports"]["control"]["input"]
        ports.extend([
            dict(ports[0], symbol="enabled", designation="http://lv2plug.in/ns/lv2core#enabled"),
            dict(ports[0], symbol="hidden", properties=["http://lv2plug.in/ns/lv2core#notOnGUI"]),
            dict(ports[0], symbol="trigger", properties=["trigger"]),
        ])
        self.assertEqual(list(parameters_from_metadata(raw)), ["gain"])
        ports[0]["ranges"]["minimum"] = 25
        with self.assertRaises(ValueError):
            parameters_from_metadata(raw)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.state = State("MODEP", connected=True)
        self.messages = []

    def event(self, text):
        return apply_message(self.state, text, self.messages.append)

    def test_state_replay_bypass_routing_and_flow_control(self):
        self.event("loading_start 0 0")
        instance = self.event("add /graph/drive urn:drive 10.0 20.0 0 1 0")
        apply_metadata(self.state.plugins[instance], metadata())
        self.event("param_set /graph/drive gain 12")
        self.event("param_set /graph/drive :bypass 1")
        self.event("connect /graph/capture_1 /graph/drive/in")
        self.event("connect /graph/capture_1 /graph/drive/in")
        self.event("data_ready 17")
        self.event("ping")
        self.event("stats 12.5 2")
        self.event("loading_end -1")
        self.assertTrue(self.state.ready)
        plugin = self.state.plugins[instance]
        self.assertEqual(plugin.name, "Amber Drive")
        self.assertEqual(plugin.values["gain"], 12)
        self.assertTrue(plugin.bypassed)
        self.assertEqual(len(self.state.connections), 1)
        self.assertEqual(self.messages, ["data_ready 17", "pong"])
        self.assertEqual(self.state.cpu, 12.5)
        self.event("remove /graph/drive")
        self.assertFalse(self.state.plugins)
        self.assertFalse(self.state.connections)

    def test_replay_clears_previous_board_and_sent_state(self):
        self.event("add /graph/drive urn:drive 0 0 0 1 0")
        plugin = self.state.plugins["/graph/drive"]
        plugin.sent["gain"] = 14
        self.event("param_set /graph/drive gain 9")
        self.assertFalse(plugin.sent)
        self.event("connect /graph/drive/out /graph/playback_1")
        self.event("loading_start 1 0")
        self.assertFalse(self.state.plugins)
        self.assertFalse(self.state.connections)
        self.assertFalse(self.state.ready)

    def test_malformed_known_messages_fail_but_extensions_are_ignored(self):
        self.event("future_extension something")
        with self.assertRaises(ProtocolError):
            self.event("add incomplete")
        with self.assertRaises(ProtocolError):
            self.event("param_set /graph/missing gain 5")
        self.event("add /graph/drive urn:drive 0 0 0 1 0")
        with self.assertRaises(ProtocolError):
            self.event("param_set /graph/drive gain nan")


class MockTests(unittest.TestCase):
    def test_controls_loading_and_disconnect_share_snapshot_contract(self):
        snapshots = []
        backend = MockBackend(snapshots.append)
        backend.start()
        backend.set_parameter("/graph/drive", "gain", 100)
        self.assertEqual(snapshots[-1].plugins["/graph/drive"].values["gain"], 24)
        self.assertEqual(snapshots[1].plugins["/graph/drive"].values["gain"], 8)
        backend.set_parameter("/graph/drive", ":bypass", 1)
        self.assertTrue(snapshots[-1].plugins["/graph/drive"].bypassed)
        backend.simulate_disconnect()
        backend.set_parameter("/graph/drive", "gain", 2)
        self.assertEqual(snapshots[-1].plugins["/graph/drive"].values["gain"], 24)
        self.assertTrue(snapshots[-1].error)
        backend.reconnect()
        self.assertTrue(snapshots[-1].ready)
        backend.load_board("mock:synth")
        self.assertIn("/graph/synth", snapshots[-1].plugins)
        self.assertNotIn("/graph/drive", snapshots[-1].plugins)
        self.assertTrue(any(snapshot.loading for snapshot in snapshots))

    def test_invalid_board_is_visible_without_destroying_current_state(self):
        snapshots = []
        backend = MockBackend(snapshots.append)
        backend.start()
        backend.load_board("missing")
        self.assertTrue(snapshots[-1].error)
        self.assertEqual(snapshots[-1].bundle, "mock:guitar")
