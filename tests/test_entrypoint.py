import configparser
import io
import os
import sys
from types import ModuleType
import unittest
from unittest import mock

from depeche_modep.__main__ import main


class InputConfigurationTests(unittest.TestCase):
    def run_app(self, arguments):
        config = configparser.ConfigParser(interpolation=None)
        config.read_dict({
            "input": {
                "mouse": "mouse",
                "%(name)s": "probesysfs,provider=hidinput",
                "touchscreen": "mtdev,/dev/input/event1",
                "custom": "hidinput,/dev/input/event2",
            },
            "graphics": {"resizable": "0"},
            "kivy": {},
            "postproc": {"retain_time": "0"},
        })
        kivy = ModuleType("kivy")
        kivy_config = ModuleType("kivy.config")
        kivy_config.Config = config
        ui = ModuleType("depeche_modep.ui")
        ui.PedalboardApp = mock.Mock()
        observed_input = []
        ui.PedalboardApp.side_effect = lambda **kwargs: (
            observed_input.append(dict(config.items("input"))) or mock.Mock()
        )
        with (
            mock.patch.dict(sys.modules, {"kivy": kivy, "kivy.config": kivy_config,
                                         "depeche_modep.ui": ui}),
            mock.patch.object(sys, "argv", ["depeche-modep", *arguments]),
            mock.patch.dict(os.environ),
            mock.patch.object(config, "write") as write,
        ):
            main()
            write.assert_not_called()
        self.assertEqual(config.get("graphics", "resizable"), "0")
        self.assertEqual(config.get("postproc", "retain_time"), "0")
        return observed_input[0]

    def test_x11_uses_only_pointer_provider_before_constructing_app(self):
        providers = self.run_app(["--fullscreen", "--input-mode", "x11"])
        self.assertEqual(providers, {"mouse": "mouse,disable_multitouch"})

    def test_default_and_explicit_auto_preserve_native_providers(self):
        for arguments in ([], ["--input-mode", "auto"]):
            with self.subTest(arguments=arguments):
                providers = self.run_app(arguments)
                self.assertEqual(providers, {
                    "mouse": "mouse,disable_multitouch",
                    "%(name)s": "probesysfs,provider=hidinput",
                    "touchscreen": "mtdev,/dev/input/event1",
                    "custom": "hidinput,/dev/input/event2",
                })

    def test_invalid_input_mode_reports_usage_error(self):
        with (
            mock.patch.object(sys, "argv", ["depeche-modep", "--input-mode", "invalid"]),
            mock.patch("sys.stderr", new=io.StringIO()) as stderr,
            self.assertRaises(SystemExit) as error,
        ):
            main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn("invalid choice", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
