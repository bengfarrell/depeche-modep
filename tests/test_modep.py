import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import queue
import socket
import struct
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from urllib.error import URLError

from depeche_modep.backend import AddPlugin
from depeche_modep.modep import ModepBackend, server_urls
from depeche_modep.model import Pedalboard, Plugin, PluginWiring, Port
from depeche_modep.protocol import ProtocolError, apply_metadata
from depeche_modep.routing import output_mode_connections
from test_core import metadata


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.snapshots = []
        self.backend = ModepBackend("http://127.0.0.1:9999", self.snapshots.append)
        self.backend.state.connected = True
        plugin = Plugin("/graph/drive", "urn:drive", "Drive")
        apply_metadata(plugin, metadata())
        plugin.values["gain"] = 8
        self.backend.state.plugins[plugin.instance] = plugin
        self.backend._socket = Mock()

    def test_latest_value_is_sent_without_claiming_confirmation(self):
        for value in range(20):
            self.backend.set_parameter("/graph/drive", "gain", value)
        self.backend._commands()
        self.backend._socket.send.assert_called_once_with("param_set /graph/drive/gain 19")
        plugin = self.snapshots[-1].plugins["/graph/drive"]
        self.assertEqual(plugin.values["gain"], 8)
        self.assertEqual(plugin.sent["gain"], 19)
        self.assertEqual(plugin.displayed_value("gain"), 19)

    def test_load_discards_old_parameter_commands(self):
        self.backend.state.boards = [Pedalboard("/boards/new", "New")]
        self.backend._http = Mock(return_value={"ok": True})
        self.backend.set_parameter("/graph/drive", "gain", 12)
        self.backend.load_board("/boards/new")
        self.backend._commands()
        self.backend._socket.send.assert_not_called()
        self.assertTrue(self.snapshots[-1].loading)
        self.backend._http.assert_called_once_with(
            "pedalboard/load_bundle/", {"bundlepath": "/boards/new", "isDefault": "0"},
        )

    def test_loading_and_invalid_controls_are_explicitly_rejected(self):
        self.backend.state.loading = True
        self.backend.set_parameter("/graph/drive", "gain", 12)
        self.backend._commands()
        self.backend._socket.send.assert_not_called()
        self.assertTrue(self.snapshots[-1].error)
        self.backend.state.loading = False
        self.backend.set_parameter("/graph/drive", "gain", float("nan"))
        self.backend._commands()
        self.backend._socket.send.assert_not_called()
        self.assertIn("finite", self.snapshots[-1].error)

    def test_url_validation_and_proxy_prefix(self):
        self.assertEqual(server_urls("https://pi.local:8443/mod"), (
            "https://pi.local:8443/mod/", "wss://pi.local:8443/mod/websocket",
        ))
        for invalid in ("pi.local", "ftp://pi.local", "http://pi.local?x=1",
                        "http://user:password@pi.local", "http://pi.local:bad"):
            with self.assertRaises(ValueError):
                server_urls(invalid)

    def insertion(self, fail_disconnect=False, fail_restore=False, fail_second=False):
        edge = ("/graph/capture_1", "/graph/drive/in")
        self.backend.state.hardware_ports[edge[0]] = Port(edge[0], "Capture", "audio", False)
        self.backend.state.connections = [edge]
        connections = []

        def request(route, data=None):
            if route.startswith(("effect/get?", "effect/add/")):
                return metadata()
            if route.startswith("effect/connect/"):
                connections.append(route)
                if fail_second and len(connections) == 2:
                    return False
                if fail_restore and len(connections) == 3:
                    return False
                return True
            if route.startswith("effect/disconnect/") and fail_disconnect:
                raise URLError("Lost during disconnect")
            return True

        self.backend._http = Mock(side_effect=request)
        self.backend.add_plugin("urn:drive", edge)
        self.backend._commands()
        return edge

    def test_insertion_builds_new_path_before_removing_original(self):
        edge = self.insertion()
        self.assertNotIn(edge, self.backend.state.connections)
        instance, = set(self.backend.state.plugins) - {"/graph/drive"}
        self.assertIn((edge[0], instance + "/in"), self.backend.state.connections)
        routes = [call.args[0] for call in self.backend._http.call_args_list]
        writes = [route for route in routes if route.startswith(("effect/connect", "effect/disconnect"))]
        self.assertEqual([route.split("/")[1] for route in writes], ["connect", "connect", "disconnect"])
        self.assertFalse(self.backend.state.error)

    def test_rejected_new_connection_retains_old_path_and_cleans_up(self):
        edge = self.insertion(fail_second=True)
        self.assertEqual(self.backend.state.connections, [edge])
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.assertIn("retained/restored", self.backend.state.error)

    def test_network_loss_restores_original_or_leaves_new_path_for_inspection(self):
        edge = self.insertion(fail_disconnect=True)
        self.assertEqual(self.backend.state.connections, [edge])
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.assertTrue(self.backend._restart.is_set())
        self.backend._restart.clear()
        self.insertion(fail_disconnect=True, fail_restore=True)
        self.assertEqual(len(self.backend.state.plugins), 2)
        self.assertIn("left in place", self.backend.state.error)
        self.assertFalse(any(
            call.args[0].startswith("effect/remove/") for call in self.backend._http.call_args_list
        ))

    def test_edit_commands_do_not_run_during_loading(self):
        self.backend.state.loading = True
        self.backend._http = Mock()
        self.backend.remove_plugin("/graph/drive")
        self.backend._commands()
        self.backend._http.assert_not_called()
        self.assertIn("loading", self.backend.state.error)

    def test_pending_parameter_is_sent_before_save_not_discarded(self):
        self.backend._http = Mock(return_value={
            "ok": True, "bundlepath": "/boards/saved", "title": "Saved",
        })
        self.backend.set_parameter("/graph/drive", "gain", 12)
        self.backend.save_board("Saved", True)
        self.backend._commands()
        self.backend._socket.send.assert_called_once_with("param_set /graph/drive/gain 12")
        self.backend._http.assert_not_called()
        self.backend._commands()
        self.assertEqual(self.backend.state.bundle, "/boards/saved")
        self.assertFalse(self.backend.state.modified)

    def test_partial_edit_warning_blocks_more_edits_until_explicit_reconnect(self):
        self.insertion(fail_disconnect=True, fail_restore=True)
        self.assertTrue(self.backend.state.resync_required)
        warning = self.backend._edit_warning
        self.backend._http.reset_mock()
        self.backend.remove_plugin("/graph/drive")
        self.backend._commands()
        self.backend._http.assert_not_called()
        self.assertEqual(self.backend.state.error, warning)
        self.backend.reconnect()
        self.assertFalse(self.backend._edit_warning)

    def test_metadata_failure_requests_resync_without_claiming_disconnection(self):
        self.backend._http = Mock(side_effect=ValueError("Invalid metadata response"))
        self.backend._load_metadata("/graph/drive")
        self.assertTrue(self.backend.state.connected)
        self.assertTrue(self.backend.state.resync_required)
        self.assertIn("Tap Resync", self.backend.state.error)

    def test_inspection_is_correlated_read_only_and_reports_invalid_metadata(self):
        self.backend._http = Mock(return_value=metadata())
        request = self.backend.inspect_plugin("urn:drive")
        self.backend._commands()
        self.assertEqual(self.backend.state.plugin_info_request, request)
        self.assertTrue(self.backend.state.plugin_info.metadata_loaded)
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.backend._http.assert_called_once_with("effect/get?uri=urn%3Adrive")
        bad_ports = metadata()
        bad_ports["ports"]["audio"] = True
        bad_controls = metadata()
        bad_controls["ports"]["control"]["input"] = [False]
        bad_units = metadata()
        bad_units["ports"]["control"]["input"][0]["units"] = True
        for invalid in (False, bad_ports, bad_controls, bad_units):
            with self.subTest(metadata=invalid):
                self.backend._http = Mock(return_value=invalid)
                request = self.backend.inspect_plugin("urn:drive")
                self.backend._commands()
                self.assertEqual(self.backend.state.plugin_info_request, request)
                self.assertIsNone(self.backend.state.plugin_info)
                self.assertTrue(self.backend.state.plugin_info_error)
                self.assertFalse(self.backend.state.plugin_info_loading)
                self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})

    def endpoint_change(self, fail_disconnect=False, fail_restore=False, preexisting=False):
        old = ("/graph/capture_1", "/graph/drive/in")
        new = ("/graph/capture_2", "/graph/drive/in")
        for path in (old[0], new[0]):
            self.backend.state.hardware_ports[path] = Port(path, "Audio In", "audio", False)
        self.backend.state.connections = [old] + ([new] if preexisting else [])

        def request(route, data=None):
            if route == "effect/disconnect/" + ",".join(old) and fail_disconnect:
                raise URLError("Lost during endpoint change")
            if route == "effect/connect/" + ",".join(old) and fail_restore:
                return False
            return True

        self.backend._http = Mock(side_effect=request)
        self.backend.rewire_ports((old,), (new,))
        self.backend._commands()
        return old, new

    def test_endpoint_replacement_connects_first_and_restores_on_failure(self):
        old, new = self.endpoint_change()
        self.assertEqual(self.backend.state.connections, [new])
        self.assertEqual([call.args[0] for call in self.backend._http.call_args_list], [
            "effect/connect/" + ",".join(new), "effect/disconnect/" + ",".join(old),
        ])
        self.endpoint_change(fail_disconnect=True)
        self.assertEqual(self.backend.state.connections, [old])
        self.assertIn("retained/restored", self.backend.state.error)
        self.assertFalse(self.backend.state.resync_required)

    def test_uncertain_endpoint_rollback_retains_new_path_and_requires_resync(self):
        old, new = self.endpoint_change(fail_disconnect=True, fail_restore=True)
        self.assertIn(new, self.backend.state.connections)
        self.assertTrue(self.backend.state.resync_required)
        self.assertTrue(self.backend._restart.is_set())
        self.assertFalse(any(call.args[0] == "effect/disconnect/" + ",".join(new)
                             for call in self.backend._http.call_args_list))

    def test_endpoint_rollback_never_disconnects_a_preexisting_replacement(self):
        old, new = self.endpoint_change(fail_disconnect=True, preexisting=True)
        self.assertEqual(self.backend.state.connections, [old, new])
        self.assertFalse(any(call.args[0] == "effect/disconnect/" + ",".join(new)
                             for call in self.backend._http.call_args_list))

    def test_scoped_stereo_fanout_keeps_original_channel_and_connects_only_the_other(self):
        pair = ("/graph/playback_1", "/graph/playback_2")
        for path in pair:
            self.backend.state.hardware_ports[path] = Port(path, "Audio Out", "audio", True)
        old = ("/graph/drive/out", pair[0])
        new = (old[0], pair[1])
        self.backend.state.connections = [old]
        self.backend._http = Mock(return_value=True)
        self.backend.rewire_ports((old,), (old, new), outputs=pair)
        self.backend._commands()
        self.assertEqual(self.backend.state.connections, [old, new])
        self.backend._http.assert_called_once_with("effect/connect/" + ",".join(new))

    def test_stale_scoped_output_edit_is_rejected_before_any_http_write(self):
        pair = ("/graph/playback_1", "/graph/playback_2")
        for path in pair:
            self.backend.state.hardware_ports[path] = Port(path, "Audio Out", "audio", True)
        old = ("/graph/drive/out", pair[0])
        new = (old[0], pair[1])
        self.backend.state.connections = [old]
        self.backend._http = Mock()
        self.backend.rewire_ports((old,), (old, new), outputs=pair)
        self.backend.state.connections.append(new)
        self.backend._commands()
        self.backend._http.assert_not_called()
        self.assertEqual(self.backend.state.connections, [old, new])
        self.assertIn("Output routing changed", self.backend.state.error)

    def test_stereo_insertion_failure_restores_every_original_channel(self):
        channels = (("/graph/capture_1", "/graph/drive/in"),
                    ("/graph/capture_2", "/graph/drive/in_r"))
        self.backend.state.plugins["/graph/drive"].ports += (
            Port("/graph/drive/in_r", "Right In", "audio", True),
        )
        for source, _ in channels:
            self.backend.state.hardware_ports[source] = Port(source, "Audio In", "audio", False)
        self.backend.state.connections = list(channels)
        info = metadata()
        info["ports"]["audio"]["input"].append({"symbol": "in_r", "name": "Right In"})
        info["ports"]["audio"]["output"].append({"symbol": "out_r", "name": "Right Out"})

        def request(route, data=None):
            if route.startswith(("effect/get?", "effect/add/")):
                return info
            if route == "effect/disconnect/" + ",".join(channels[1]):
                raise URLError("Lost during second channel removal")
            return True

        self.backend._http = Mock(side_effect=request)
        self.backend.add_plugin("urn:stereo", wiring=(
            PluginWiring(channels[0][0], "in", "out", channels[0][1], channels[0]),
            PluginWiring(channels[1][0], "in_r", "out_r", channels[1][1], channels[1]),
        ))
        self.backend._commands()
        self.assertEqual(set(self.backend.state.connections), set(channels))
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.assertIn("retained/restored", self.backend.state.error)
        writes = [call.args[0] for call in self.backend._http.call_args_list
                  if call.args[0].startswith(("effect/connect/", "effect/disconnect/"))]
        self.assertEqual([route.split("/")[1] for route in writes[:6]],
                         ["connect"] * 4 + ["disconnect"] * 2)

    def grouped_insertion(self, failure=None, fail_restore=False, mix=False):
        pair = ("/graph/playback_1", "/graph/playback_2")
        for path in pair:
            self.backend.state.hardware_ports[path] = Port(path, "Audio Out", "audio", True)
        self.backend.state.plugins["/graph/drive"].ports += (
            Port("/graph/drive/out_r", "Right Out", "audio", False),
        )
        edges = (("/graph/drive/out", pair[0]), ("/graph/drive/out_r", pair[1]))
        self.backend.state.connections = list(edges)
        adds = []

        def request(route, data=None):
            if route.startswith("effect/get?"):
                return metadata()
            if route.startswith("effect/add/"):
                adds.append(route)
                if len(adds) == 2:
                    if failure == "reject":
                        return False
                    if failure == "lost-add":
                        raise URLError("Lost second pedal add response")
                    if failure == "metadata":
                        info = metadata()
                        info["ports"]["audio"]["output"] = []
                        return info
                return metadata()
            if failure == "disconnect" and route == "effect/disconnect/" + ",".join(edges[1]):
                raise URLError("Lost second original disconnection")
            if fail_restore and route == "effect/connect/" + ",".join(edges[0]):
                return False
            return True

        self.backend._http = Mock(side_effect=request)
        if mix:
            pedals = (AddPlugin("urn:drive", wiring=tuple(
                PluginWiring(source, "in", "out", target, (source, target))
                for source, target in edges
            ), mix_audio=True),)
        else:
            pedals = tuple(AddPlugin("urn:drive", edge=edge) for edge in edges)
        self.backend.add_plugins(pedals, outputs=pair, expected=edges)
        return edges

    def test_grouped_dual_insertion_adds_both_before_disconnecting_either_channel(self):
        edges = self.grouped_insertion()
        self.backend._commands()
        instances = set(self.backend.state.plugins) - {"/graph/drive"}
        self.assertEqual(len(instances), 2)
        expected = set()
        for source, target in edges:
            instance, = (instance for instance in instances
                         if (source, instance + "/in") in self.backend.state.connections)
            expected.update(((source, instance + "/in"), (instance + "/out", target)))
        self.assertEqual(set(self.backend.state.connections), expected)
        writes = [call.args[0].split("/")[1] for call in self.backend._http.call_args_list
                  if call.args[0].startswith(("effect/add/", "effect/connect/", "effect/disconnect/"))]
        self.assertEqual(writes, ["add", "connect", "connect"] * 2 + ["disconnect"] * 2)
        self.assertFalse(self.backend.state.error)

    def test_grouped_add_failure_cleans_all_attempted_instances_and_retains_originals(self):
        for failure, cleanup_count in (("reject", 1), ("lost-add", 2),
                                       ("metadata", 2), ("disconnect", 2)):
            with self.subTest(failure=failure):
                self.setUp()
                edges = self.grouped_insertion(failure)
                self.backend._commands()
                self.assertEqual(set(self.backend.state.connections), set(edges))
                self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
                removes = [call for call in self.backend._http.call_args_list
                           if call.args[0].startswith("effect/remove/")]
                self.assertEqual(len(removes), cleanup_count)
                self.assertIn("retained/restored", self.backend.state.error)

    def test_grouped_failed_restoration_retains_both_new_pedals_and_blocks_further_edits(self):
        self.grouped_insertion("disconnect", fail_restore=True)
        self.backend._commands()
        self.assertEqual(len(self.backend.state.plugins), 3)
        self.assertTrue(self.backend.state.resync_required)
        self.assertIn("left in place", self.backend.state.error)
        self.assertFalse(any(call.args[0].startswith("effect/remove/")
                             for call in self.backend._http.call_args_list))
        self.backend._http.reset_mock()
        self.backend.remove_plugin("/graph/drive")
        self.backend._commands()
        self.backend._http.assert_not_called()

    def test_explicit_mono_sum_connects_both_sources_to_one_input_and_both_outputs(self):
        edges = self.grouped_insertion(mix=True)
        self.backend._commands()
        instance, = set(self.backend.state.plugins) - {"/graph/drive"}
        self.assertEqual(set(self.backend.state.connections), {
            (source, instance + "/in") for source, _ in edges
        } | {(instance + "/out", target) for _, target in edges})
        self.assertFalse(self.backend.state.error)

    def test_grouped_stale_output_scope_is_rejected_before_metadata_or_writes(self):
        self.grouped_insertion()
        self.backend.state.connections.append(("/graph/drive/out", "/graph/playback_2"))
        before = list(self.backend.state.connections)
        self.backend._commands()
        self.backend._http.assert_not_called()
        self.assertEqual(self.backend.state.connections, before)
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.assertIn("Output routing changed", self.backend.state.error)

    def test_grouped_invalid_second_mapping_never_adds_the_first_pedal(self):
        edges = self.grouped_insertion()
        self.backend._discard_commands()
        self.backend.add_plugins((
            AddPlugin("urn:drive", edge=edges[0]),
            AddPlugin("urn:drive", wiring=(
                PluginWiring(edges[1][0], "missing", "out", edges[1][1], edges[1]),
            )),
        ), outputs=tuple(target for _, target in edges), expected=edges)
        self.backend._commands()
        self.assertEqual(self.backend.state.connections, list(edges))
        self.assertEqual(set(self.backend.state.plugins), {"/graph/drive"})
        self.assertTrue(all(call.args[0].startswith("effect/get?")
                            for call in self.backend._http.call_args_list))
        self.assertTrue(self.backend.state.error)


class HttpResponseTests(unittest.TestCase):
    def setUp(self):
        self.backend = ModepBackend("http://pi.local:8080", lambda _: None)

    def response(self, payload, content_type="text/html; charset=UTF-8"):
        response = io.BytesIO(payload)
        response.status = 200
        response.headers = {"Content-Type": content_type}
        return patch("depeche_modep.modep.urlopen", return_value=response)

    def test_current_board_accepts_actual_plain_path_json_string_and_empty(self):
        for payload, expected in (
            (b"/data/pedalboards/My Board.lv2", "/data/pedalboards/My Board.lv2"),
            (b'"/data/pedalboards/My Board.lv2"', "/data/pedalboards/My Board.lv2"),
            (b"", ""),
            (b'""', ""),
        ):
            with self.subTest(payload=payload), self.response(payload):
                self.backend._read_current()
                self.assertEqual(self.backend.state.bundle, expected)

    def test_current_board_does_not_accept_html_or_arbitrary_response_bodies(self):
        for payload in (b"<!DOCTYPE html><html>MODEP</html>", b"null", b"{}",
                        b'"unterminated', b'"/data/board\\nother"'):
            with self.subTest(payload=payload), self.response(payload):
                with self.assertRaisesRegex(ProtocolError, "pedalboard/current"):
                    self.backend._read_current()

    def test_json_errors_name_route_status_and_response_type(self):
        for payload, explanation in (
            (b"", "an empty response"),
            (b"<html>Login</html>", "non-JSON data"),
        ):
            with self.subTest(payload=payload), self.response(payload):
                with self.assertRaises(ProtocolError) as raised:
                    self.backend._read_boards()
                message = str(raised.exception)
                self.assertIn("GET http://pi.local:8080/pedalboard/list", message)
                self.assertIn("HTTP 200", message)
                self.assertIn("Content-Type text/html", message)
                self.assertIn(explanation, message)

    def test_json_routes_accept_json_even_with_legacy_content_type(self):
        with self.response(b'[{"bundle": "/boards/one", "title": "One"}]'):
            self.backend._read_boards()
        self.assertEqual(self.backend.state.boards, [Pedalboard("/boards/one", "One")])


class ModepFixture(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    rbufsize = 0

    def log_message(self, *_):
        pass

    def respond(self, data):
        payload = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/pedalboard/list":
            self.respond(self.server.boards)
        elif path.path == "/pedalboard/current":
            payload = self.server.bundle.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=UTF-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        elif path.path == "/effect/get":
            self.respond(self.server.metadata_response)
        elif path.path == "/effect/list":
            self.respond([{"uri": "urn:drive", "name": "Drive", "category": ["Distortion"]}])
        elif path.path.startswith("/effect/preset/load/"):
            instance = path.path[len("/effect/preset/load/"):]
            uri = parse_qs(path.query)["uri"][0]
            self.server.presets[instance] = (uri, 22)
            self.respond(True)
            self.server.outgoing.put([
                f"preset {instance} {uri}", f"param_set {instance} gain 22",
            ])
        elif path.path.startswith("/effect/add/"):
            instance = path.path[len("/effect/add/"):]
            uri = parse_qs(path.query)["uri"][0]
            self.server.plugins[instance] = uri
            self.respond(metadata())
            self.server.outgoing.put([
                f"add {instance} {uri} 0 0 0 1 0", f"param_set {instance} gain 8",
            ])
        elif path.path.startswith("/effect/remove/"):
            instance = path.path[len("/effect/remove/"):]
            self.server.plugins.pop(instance, None)
            self.server.connections = [
                edge for edge in self.server.connections
                if not any(port.startswith(instance + "/") for port in edge)
            ]
            self.respond(True)
            self.server.outgoing.put([f"remove {instance}"])
        elif path.path.startswith(("/effect/connect/", "/effect/disconnect/")):
            action = path.path.split("/")[2]
            source, target = path.path[len("/effect/" + action + "/"):].split(",")
            edge = (source, target)
            if action == "connect" and edge not in self.server.connections:
                self.server.connections.append(edge)
            elif action == "disconnect" and edge in self.server.connections:
                self.server.connections.remove(edge)
            self.respond(True)
            self.server.outgoing.put([f"{action} {source} {target}"])
        elif path.path == "/websocket":
            self.upgrade()
        else:
            self.send_error(404)

    def do_POST(self):
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/pedalboard/save":
            if data["asNew"][0] == "1":
                self.server.bundle = "/boards/saved"
            self.server.saved[self.server.bundle] = (
                dict(self.server.plugins), list(self.server.connections), dict(self.server.presets),
            )
            title = data["title"][0]
            self.server.boards = [
                item for item in self.server.boards if item["bundle"] != self.server.bundle
            ] + [{"bundle": self.server.bundle, "title": title}]
            self.respond({"ok": True, "bundlepath": self.server.bundle, "title": title})
            return
        if self.path != "/pedalboard/load_bundle/":
            self.send_error(404)
            return
        self.server.bundle = data["bundlepath"][0]
        if self.server.bundle in self.server.saved:
            plugins, connections, presets = self.server.saved[self.server.bundle]
            self.server.plugins = dict(plugins)
            self.server.connections = list(connections)
            self.server.presets = dict(presets)
        else:
            self.server.plugins = {"/graph/drive": "urn:drive"}
            self.server.presets = {}
            self.server.connections = [
                ("/graph/capture_1", "/graph/drive/in"),
                ("/graph/drive/out", "/graph/playback_1"),
            ]
        self.respond({"ok": True, "name": "Two"})
        self.server.outgoing.put(self.replay())

    def replay(self):
        messages = [
            "loading_start 0 0",
            "add_hw_port /graph/capture_1 audio 0 Capture_1 1",
            "add_hw_port /graph/playback_1 audio 1 Playback_1 1",
        ]
        for instance, uri in self.server.plugins.items():
            messages.append(f"add {instance} {uri} 0 0 0 1 0")
            preset, value = self.server.presets.get(instance, ("", 8))
            if preset:
                messages.append(f"preset {instance} {preset}")
            messages.append(f"param_set {instance} gain {value}")
        messages.extend(f"connect {source} {target}" for source, target in self.server.connections)
        return messages + ["data_ready 1", "ping", "loading_end -1"]

    def write_frame(self, message, opcode=1):
        payload = message.encode()
        header = bytes([0x80 | opcode])
        header += bytes([len(payload)]) if len(payload) < 126 else b"\x7e" + struct.pack(
            "!H", len(payload),
        )
        self.wfile.write(header + payload)
        self.wfile.flush()

    def read_exact(self, size):
        data = b""
        while len(data) < size:
            chunk = self.rfile.read(size - len(data))
            if not chunk:
                raise ConnectionError("Fixture client closed")
            data += chunk
        return data

    def upgrade(self):
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        accept = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.connection.settimeout(0.1)
        for message in self.replay():
            self.write_frame(message)
        try:
            while not self.server.finished.is_set():
                while not self.server.outgoing.empty():
                    for message in self.server.outgoing.get_nowait():
                        self.write_frame(message)
                # select avoids timing out the buffered rfile, which becomes
                # unusable after a socket timeout.
                import select
                if not select.select([self.connection], [], [], 0.05)[0]:
                    continue
                opcode, length = self.read_exact(2)
                opcode &= 0x0f
                masked, length = bool(length & 0x80), length & 0x7f
                if length == 126:
                    length = struct.unpack("!H", self.read_exact(2))[0]
                mask = self.read_exact(4) if masked else b""
                payload = self.read_exact(length)
                if masked:
                    payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
                if opcode == 8:
                    self.write_frame("", 8)
                    return
                if opcode == 9:
                    self.write_frame(payload.decode(), 10)
                elif opcode == 1:
                    self.server.received.put(payload.decode())
        except (OSError, ConnectionError):
            return
        finally:
            self.close_connection = True


class ModepIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ModepFixture)
        self.server.bundle = "/boards/one"
        self.server.plugins = {"/graph/drive": "urn:drive"}
        self.server.connections = [
            ("/graph/capture_1", "/graph/drive/in"), ("/graph/drive/out", "/graph/playback_1"),
        ]
        self.server.boards = [
            {"bundle": "/boards/one", "title": "One"}, {"bundle": "/boards/two", "title": "Two"},
        ]
        self.server.saved = {}
        self.server.presets = {}
        self.server.metadata_response = metadata()
        self.server.outgoing = queue.Queue()
        self.server.received = queue.Queue()
        self.server.finished = threading.Event()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.condition = threading.Condition()
        self.snapshots = []
        self.backend = ModepBackend(
            f"http://127.0.0.1:{self.server.server_port}", self.receive,
        )
        self.backend.start()

    def tearDown(self):
        self.backend.stop()
        self.server.finished.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)
        self.backend._thread.join(timeout=2)

    def receive(self, state):
        with self.condition:
            self.snapshots.append(state)
            self.condition.notify_all()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        with self.condition:
            while not self.snapshots or not predicate(self.snapshots[-1]):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.fail(f"Timed out; latest snapshot: {self.snapshots[-1:]}")
                self.condition.wait(remaining)
            return self.snapshots[-1]

    def test_http_websocket_replay_commands_and_reconnection(self):
        state = self.wait_for(lambda state: state.ready and state.bundle == "/boards/one")
        self.assertEqual(state.title, "One")
        self.assertEqual(len(state.connections), 2)
        received = {self.server.received.get(timeout=2), self.server.received.get(timeout=2)}
        self.assertEqual(received, {"data_ready 1", "pong"})
        self.server.outgoing.put(["stats 4.2 0"])
        state = self.wait_for(lambda state: state.cpu == 4.2)
        self.assertEqual(state.xruns, 0)
        self.backend.set_parameter("/graph/drive", "gain", 12)
        self.assertEqual(self.server.received.get(timeout=2), "param_set /graph/drive/gain 12")
        state = self.wait_for(lambda state: bool(state.plugins["/graph/drive"].sent))
        self.assertEqual(state.plugins["/graph/drive"].values["gain"], 8)
        self.server.outgoing.put(["param_set /graph/drive gain 10"])
        state = self.wait_for(lambda state: state.plugins["/graph/drive"].values["gain"] == 10)
        self.assertFalse(state.plugins["/graph/drive"].sent)
        self.backend.load_board("/boards/two")
        self.wait_for(lambda state: state.ready and state.bundle == "/boards/two")
        with self.condition:
            self.snapshots.clear()
        self.backend.reconnect()
        state = self.wait_for(lambda state: state.ready and state.bundle == "/boards/two"
                              and state.plugins["/graph/drive"].values["gain"] == 8)
        self.assertFalse(state.plugins["/graph/drive"].sent)
        self.assertIsNone(state.cpu)
        self.assertIsNone(state.xruns)

    def test_metadata_warning_clears_after_explicit_resync(self):
        self.wait_for(lambda state: state.ready)
        self.server.metadata_response = False
        self.backend.reconnect()
        state = self.wait_for(lambda state: state.ready and state.resync_required)
        self.assertTrue(state.connected)
        self.assertFalse(state.plugins["/graph/drive"].metadata_loaded)
        self.server.metadata_response = metadata()
        self.backend.reconnect()
        state = self.wait_for(lambda state: state.ready and not state.resync_required
                              and state.plugins["/graph/drive"].metadata_loaded)
        self.assertFalse(state.error)

    def test_plugin_preset_http_websocket_save_and_replay(self):
        from test_presets import PRESET_URI, preset_metadata

        self.wait_for(lambda state: state.ready)
        self.server.metadata_response = preset_metadata()
        self.backend.reconnect()
        self.wait_for(lambda state: state.ready and bool(state.plugins["/graph/drive"].presets))
        self.backend.load_preset("/graph/drive", PRESET_URI)
        state = self.wait_for(lambda state: state.ready
                              and state.plugins["/graph/drive"].values.get("gain") == 22)
        self.assertEqual(state.plugins["/graph/drive"].preset, PRESET_URI)
        self.assertTrue(state.modified)
        self.backend.save_board("Preset board", True)
        self.wait_for(lambda state: state.ready and state.bundle == "/boards/saved")
        self.backend.load_board("/boards/one")
        self.wait_for(lambda state: state.ready and state.bundle == "/boards/one")
        self.backend.load_board("/boards/saved")
        state = self.wait_for(lambda state: state.ready and state.bundle == "/boards/saved")
        self.assertEqual(state.plugins["/graph/drive"].preset, PRESET_URI)
        self.assertEqual(state.plugins["/graph/drive"].values["gain"], 22)
        self.assertFalse(state.modified)

    def test_add_insert_save_reload_and_explicit_routing_edits(self):
        self.wait_for(lambda state: state.ready)
        self.backend.refresh_catalog()
        self.wait_for(lambda state: bool(state.catalog))
        edge = ("/graph/capture_1", "/graph/drive/in")
        self.backend.add_plugin("urn:drive", edge)
        state = self.wait_for(lambda state: state.ready and len(state.plugins) == 2)
        self.assertFalse(state.error)
        instance, = set(state.plugins) - {"/graph/drive"}
        self.assertNotIn(edge, state.connections)
        self.assertEqual(len(state.connections), 3)
        self.backend.save_board("Edited", True)
        state = self.wait_for(lambda state: state.ready and state.bundle == "/boards/saved")
        self.assertFalse(state.modified)
        self.backend.load_board("/boards/one")
        self.wait_for(lambda state: state.ready and state.bundle == "/boards/one")
        self.backend.load_board("/boards/saved")
        state = self.wait_for(lambda state: state.ready and state.bundle == "/boards/saved")
        self.assertIn(instance, state.plugins)
        self.assertEqual(len(state.connections), 3)
        self.backend.remove_plugin(instance)
        self.wait_for(lambda state: state.ready and instance not in state.plugins)
        self.backend.connect_ports(*edge)
        self.wait_for(lambda state: state.ready and edge in state.connections)
        self.backend.connect_ports(*edge, disconnect=True)
        self.wait_for(lambda state: state.ready and edge not in state.connections)

    def test_read_only_inspection_mapped_insertion_and_physical_endpoint_change(self):
        before = self.wait_for(lambda state: state.ready)
        request = self.backend.inspect_plugin("urn:drive")
        state = self.wait_for(lambda state: state.plugin_info_request == request
                              and not state.plugin_info_loading)
        self.assertTrue(state.plugin_info.metadata_loaded)
        self.assertEqual(state.connections, before.connections)
        self.assertEqual(set(state.plugins), set(before.plugins))
        edge = before.connections[0]
        self.backend.add_plugin("urn:drive", wiring=(
            PluginWiring(edge[0], "in", "out", edge[1], edge),
        ))
        state = self.wait_for(lambda state: state.ready and len(state.plugins) == 2)
        self.assertFalse(state.error)
        self.assertNotIn(edge, state.connections)
        self.server.outgoing.put(["add_hw_port /graph/playback_2 audio 1 Playback_2 1"])
        self.wait_for(lambda state: "/graph/playback_2" in state.hardware_ports)
        old = ("/graph/drive/out", "/graph/playback_1")
        replacement = (old[0], "/graph/playback_2")
        self.backend.rewire_ports((old,), (replacement,))
        state = self.wait_for(lambda state: state.ready and old not in state.connections
                              and replacement in state.connections)
        self.assertFalse(state.error)
        self.assertEqual(set(state.connections), set(self.server.connections))

    def test_stereo_and_mono_output_modes_use_scoped_http_websocket_routing(self):
        self.wait_for(lambda state: state.ready)
        pair = ("/graph/playback_1", "/graph/playback_2")
        self.server.outgoing.put(["add_hw_port /graph/playback_2 audio 1 Playback_2 1"])
        state = self.wait_for(lambda state: pair[1] in state.hardware_ports)
        original, added = output_mode_connections(state, pair[0], "stereo")
        self.backend.rewire_ports(original, added, outputs=pair)
        state = self.wait_for(lambda state: state.ready
                              and ("/graph/drive/out", pair[1]) in state.connections)
        self.assertIn(("/graph/drive/out", pair[0]), state.connections)
        self.assertEqual(set(state.connections), set(self.server.connections))
        original, added = output_mode_connections(state, pair[1], "right")
        self.backend.rewire_ports(original, added, outputs=pair)
        state = self.wait_for(lambda state: state.ready
                              and ("/graph/drive/out", pair[0]) not in state.connections)
        self.assertIn(("/graph/drive/out", pair[1]), state.connections)
        self.assertIn(("/graph/capture_1", "/graph/drive/in"), state.connections)
        self.assertFalse(state.error)

    def test_grouped_dual_and_explicit_sum_roundtrip_through_http_websocket(self):
        state = self.wait_for(lambda state: state.ready)
        pair = ("/graph/playback_1", "/graph/playback_2")
        self.server.outgoing.put(["add_hw_port /graph/playback_2 audio 1 Playback_2 1"])
        self.wait_for(lambda state: pair[1] in state.hardware_ports)
        self.backend.connect_ports("/graph/drive/out", pair[1])
        state = self.wait_for(lambda state: ("/graph/drive/out", pair[1]) in state.connections)
        edges = tuple(edge for edge in state.connections if edge[1] in pair)
        instances = set(state.plugins)
        self.backend.add_plugins(tuple(AddPlugin("urn:drive", edge=edge) for edge in edges),
                                 outputs=pair, expected=edges)
        state = self.wait_for(lambda state: state.ready and len(state.plugins) == 3)
        self.assertEqual(set(state.connections), set(self.server.connections))
        self.assertFalse(any(edge in state.connections for edge in edges))
        new_instances = set(state.plugins) - instances
        self.assertEqual(len(new_instances), 2)
        for instance in new_instances:
            self.assertIn(("/graph/drive/out", instance + "/in"), state.connections)
        self.server.outgoing.put(["param_set /graph/drive gain 9"])
        state = self.wait_for(lambda state: state.plugins["/graph/drive"].values.get("gain") == 9)
        edges = tuple(edge for edge in state.connections if edge[1] in pair)
        self.backend.add_plugins((AddPlugin("urn:drive", wiring=tuple(
            PluginWiring(source, "in", "out", target, (source, target))
            for source, target in edges
        ), mix_audio=True),), outputs=pair, expected=edges)
        state = self.wait_for(lambda state: state.ready and len(state.plugins) == 4)
        instance, = set(state.plugins) - instances - new_instances
        self.assertTrue(all((source, instance + "/in") in state.connections for source, _ in edges))
        self.assertTrue(all((instance + "/out", target) in state.connections for target in pair))
        self.assertEqual(set(state.connections), set(self.server.connections))
        self.assertIn(("/graph/capture_1", "/graph/drive/in"), state.connections)
        self.assertFalse(state.error)
