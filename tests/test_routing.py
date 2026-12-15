from copy import deepcopy
import unittest

from depeche_modep.backend import AddPlugin
from depeche_modep.mock import MockBackend
from depeche_modep.model import PluginWiring, Port
from depeche_modep.routing import connection_ports, graph_positions, output_mode_connections, stereo_output_pair


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.snapshots = []
        self.backend = MockBackend(self.snapshots.append)
        self.backend.start()
        self.state = self.backend.state

    def test_insert_preserves_other_connections_and_has_two_new_links(self):
        before = list(self.state.connections)
        edge = before[1]
        old_instances = set(self.state.plugins)
        self.backend.add_plugin("urn:mock:delay", edge)
        instance, = set(self.state.plugins) - old_instances
        self.assertNotIn(edge, self.state.connections)
        self.assertIn((edge[0], instance + "/in"), self.state.connections)
        self.assertIn((instance + "/out", edge[1]), self.state.connections)
        self.assertTrue(all(link in self.state.connections for link in before if link != edge))
        self.assertTrue(self.state.modified)
        self.assertFalse(self.state.error)
        self.assertEqual(self.snapshots[1].connections, before)

    def test_ambiguous_plugin_and_stale_link_do_not_change_board(self):
        template = self.backend._templates["urn:mock:delay"]
        template.ports += (Port(template.instance + "/in2", "Right In", "audio", True),)
        before = deepcopy(self.state)
        self.backend.add_plugin(template.uri, before.connections[0])
        self.assertEqual(self.state.connections, before.connections)
        self.assertEqual(set(self.state.plugins), set(before.plugins))
        self.assertIn("exactly one", self.state.error)
        self.backend.add_plugin("urn:mock:drive", ("/graph/missing/out", "/graph/missing/in"))
        self.assertEqual(self.state.connections, before.connections)
        self.assertIn("changed", self.state.error)

    def test_typed_connections_and_removal_preserve_unrelated_paths(self):
        self.state.hardware_ports["/graph/midi"] = Port("/graph/midi", "MIDI", "midi", False)
        before = list(self.state.connections)
        self.backend.connect_ports("/graph/midi", "/graph/drive/in")
        self.assertEqual(self.state.connections, before)
        self.assertIn("matching", self.state.error)
        with self.assertRaisesRegex(ValueError, "output"):
            connection_ports(self.state, "/graph/drive/in", "/graph/delay/out")
        self.backend.connect_ports("/graph/drive/out", "/graph/reverb/in")
        self.assertIn(("/graph/drive/out", "/graph/reverb/in"), self.state.connections)
        self.backend.remove_plugin("/graph/delay")
        self.assertFalse(any("/graph/delay/" in path for edge in self.state.connections for path in edge))
        self.assertIn(("/graph/drive/out", "/graph/reverb/in"), self.state.connections)

    def test_graph_retains_branches_and_cycles_without_inventing_a_chain(self):
        self.backend.connect_ports("/graph/drive/out", "/graph/reverb/in")
        positions = graph_positions(self.state)
        self.assertLess(positions["/graph/drive"][0], positions["/graph/reverb"][0])
        self.assertIn("/graph/capture_1", positions)
        self.backend.connect_ports("/graph/reverb/out", "/graph/drive/in")
        positions = graph_positions(self.state)
        self.assertEqual(positions["/graph/drive"][0], positions["/graph/reverb"][0])
        self.assertNotIn("/graph/playback_2", positions)

    def test_saved_mock_board_restores_edits_and_disconnect_blocks_writes(self):
        self.backend.add_plugin("urn:mock:drive")
        instances = set(self.state.plugins)
        self.backend.save_board("Edited board", True)
        bundle = self.state.bundle
        self.assertFalse(self.state.modified)
        self.backend.load_board("mock:voice")
        self.backend.load_board(bundle)
        self.assertEqual(set(self.state.plugins), instances)
        self.assertEqual(self.state.title, "Edited board")
        self.backend.simulate_disconnect()
        self.backend.add_plugin("urn:mock:drive")
        self.assertEqual(set(self.state.plugins), instances)
        self.assertIn("disconnected", self.state.error)

    def test_explicit_stereo_insertion_preserves_other_paths(self):
        template = self.backend._templates["urn:mock:delay"]
        template.ports += (
            Port(template.instance + "/in_r", "Right In", "audio", True),
            Port(template.instance + "/out_r", "Right Out", "audio", False),
        )
        self.state.plugins["/graph/drive"].ports += (
            Port("/graph/drive/out_r", "Right Out", "audio", False),
        )
        self.state.plugins["/graph/chorus"].ports += (
            Port("/graph/chorus/in_r", "Right In", "audio", True),
        )
        left = ("/graph/drive/out", "/graph/chorus/in")
        right = ("/graph/drive/out_r", "/graph/chorus/in_r")
        self.state.connections.append(right)
        before = list(self.state.connections)
        instances = set(self.state.plugins)
        self.backend.add_plugin(template.uri, wiring=(
            PluginWiring(left[0], "in", "out", left[1], left),
            PluginWiring(right[0], "in_r", "out_r", right[1], right),
        ))
        instance, = set(self.state.plugins) - instances
        for edge, incoming, outgoing in ((left, "in", "out"), (right, "in_r", "out_r")):
            self.assertNotIn(edge, self.state.connections)
            self.assertIn((edge[0], instance + "/" + incoming), self.state.connections)
            self.assertIn((instance + "/" + outgoing, edge[1]), self.state.connections)
        self.assertTrue(all(edge in self.state.connections for edge in before if edge not in (left, right)))

    def test_invalid_mapping_never_adds_a_pedal_or_changes_connections(self):
        before = deepcopy(self.state)
        edge = before.connections[1]
        mappings = (
            (),
            (PluginWiring(edge[0], "missing", "out", edge[1], edge),),
            (PluginWiring(edge[0], "in", "out", edge[1], (edge[0], "/graph/reverb/in")),),
            (PluginWiring(edge[0], "in", "out", edge[1], edge),
             PluginWiring("/graph/capture_1", "in", "out", "/graph/reverb/in")),
        )
        for wiring in mappings:
            with self.subTest(wiring=wiring):
                self.backend.add_plugin("urn:mock:delay", wiring=wiring)
                self.assertEqual(self.state.connections, before.connections)
                self.assertEqual(set(self.state.plugins), set(before.plugins))
                self.assertTrue(self.state.error)

    def test_grouped_mock_add_validates_all_pedals_before_mutating(self):
        pair = ("/graph/playback_1", "/graph/playback_2")
        edge = self.state.connections[-1]
        before = deepcopy(self.state)
        self.backend.add_plugins((
            AddPlugin("urn:mock:drive", edge=edge),
            AddPlugin("urn:mock:delay", wiring=(
                PluginWiring(edge[0], "missing", "out", pair[1]),
            )),
        ), outputs=pair, expected=(edge,))
        self.assertEqual(self.state.connections, before.connections)
        self.assertEqual(set(self.state.plugins), set(before.plugins))
        self.assertEqual(self.state.modified, before.modified)
        self.assertIn("unavailable or incompatible", self.state.error)

    def test_catalog_inspection_and_midi_instrument_path_leave_existing_audio_alone(self):
        before = deepcopy(self.state)
        self.backend.refresh_catalog()
        request = self.backend.inspect_plugin("urn:mock:synth")
        self.assertEqual(self.state.plugin_info_request, request)
        self.assertTrue(self.state.plugin_info.metadata_loaded)
        self.assertEqual(self.state.bundle, before.bundle)
        self.assertEqual(self.state.connections, before.connections)
        self.assertEqual(set(self.state.plugins), set(before.plugins))
        self.state.hardware_ports["/graph/midi_in"] = Port("/graph/midi_in", "MIDI In", "midi", False)
        self.backend.add_plugin("urn:mock:synth", wiring=(
            PluginWiring("/graph/midi_in", "midi", "out", "/graph/playback_1"),
        ))
        instance, = set(self.state.plugins) - set(before.plugins)
        self.assertIn(("/graph/midi_in", instance + "/midi"), self.state.connections)
        self.assertIn((instance + "/out", "/graph/playback_1"), self.state.connections)
        self.assertTrue(all(edge in self.state.connections for edge in before.connections))
        self.assertFalse(self.state.error)

    def test_endpoint_change_preserves_existing_replacement_and_rejects_stale_paths(self):
        self.state.hardware_ports["/graph/playback_2"] = Port(
            "/graph/playback_2", "Audio Out", "audio", True,
        )
        old = self.state.connections[-1]
        replacement = (old[0], "/graph/playback_2")
        self.state.connections.append(replacement)
        before = list(self.state.connections)
        self.backend.rewire_ports((old,), (replacement,))
        self.assertEqual(self.state.connections, [edge for edge in before if edge != old])
        self.assertEqual(self.state.connections.count(replacement), 1)
        self.backend.rewire_ports((old,), (replacement,))
        self.assertEqual(self.state.connections, [edge for edge in before if edge != old])
        self.assertIn("changed", self.state.error)

    def test_empty_board_has_physical_io_without_invented_connections(self):
        self.state.plugins.clear()
        self.state.connections.clear()
        positions = graph_positions(self.state)
        self.assertLess(positions["/graph/capture_1"][0], positions["/graph/playback_1"][0])
        self.assertFalse(self.state.connections)

    def test_mock_catalog_is_complete_even_when_synth_is_loaded_before_browsing(self):
        self.backend.load_board("mock:synth")
        before = deepcopy(self.state)
        self.backend.refresh_catalog()
        self.assertIn("urn:mock:eq", {plugin.uri for plugin in self.state.catalog})
        self.assertEqual(self.state.bundle, before.bundle)
        self.assertEqual(self.state.connections, before.connections)
        self.assertEqual(set(self.state.plugins), set(before.plugins))

    def test_stereo_duplicates_a_mono_feed_without_changing_other_destinations(self):
        third = "/graph/playback_3"
        self.state.hardware_ports[third] = Port(third, "Output 3", "audio", True)
        unrelated = ("/graph/drive/out", third)
        self.state.connections.append(unrelated)
        before = list(self.state.connections)
        original, added = output_mode_connections(self.state, "/graph/playback_1", "stereo")
        self.backend.rewire_ports(original, added, outputs=stereo_output_pair(self.state))
        self.assertIn(("/graph/reverb/out", "/graph/playback_1"), self.state.connections)
        self.assertIn(("/graph/reverb/out", "/graph/playback_2"), self.state.connections)
        self.assertTrue(all(edge in self.state.connections for edge in before))
        self.assertFalse(self.state.error)

    def test_existing_stereo_mapping_is_preserved_and_mono_does_not_sum_channels(self):
        self.state.plugins["/graph/reverb"].ports += (
            Port("/graph/reverb/out_r", "Right Out", "audio", False),
        )
        right = ("/graph/reverb/out_r", "/graph/playback_2")
        self.state.connections.append(right)
        original, added = output_mode_connections(self.state, right[1], "stereo")
        self.assertEqual(original, added)
        self.backend.rewire_ports(original, added, outputs=stereo_output_pair(self.state))
        self.assertFalse(self.state.modified)
        for mode, expected in (("left", ("/graph/reverb/out", "/graph/playback_1")), ("right", right)):
            with self.subTest(mode=mode):
                _, added = output_mode_connections(self.state, right[1], mode)
                self.assertEqual(added, (expected,))

    def test_unconnected_stereo_pedal_channel_requires_explicit_mapping(self):
        self.state.plugins["/graph/reverb"].ports += (
            Port("/graph/reverb/out_r", "Right Out", "audio", False),
        )
        with self.assertRaisesRegex(ValueError, "missing stereo channel"):
            output_mode_connections(self.state, "/graph/playback_1", "stereo")
        original, added = output_mode_connections(self.state, "/graph/playback_1", "stereo", (
            ("/graph/reverb/out", "/graph/reverb/out_r"),
        ))
        self.assertEqual(added, (("/graph/reverb/out", "/graph/playback_1"),
                                 ("/graph/reverb/out_r", "/graph/playback_2")))
        with self.assertRaisesRegex(ValueError, "compatible opposite"):
            output_mode_connections(self.state, "/graph/playback_1", "stereo", (
                ("/graph/reverb/out", "/graph/drive/out"),
            ))
        self.assertTrue(all(edge in self.state.connections for edge in original))

    def test_scoped_stereo_edit_rejects_an_added_partner_channel_feed(self):
        original, added = output_mode_connections(self.state, "/graph/playback_1", "stereo")
        self.state.connections.append(("/graph/drive/out", "/graph/playback_2"))
        before = list(self.state.connections)
        self.backend.rewire_ports(original, added, outputs=stereo_output_pair(self.state))
        self.assertEqual(self.state.connections, before)
        self.assertFalse(self.state.modified)
        self.assertIn("Output routing changed", self.state.error)
