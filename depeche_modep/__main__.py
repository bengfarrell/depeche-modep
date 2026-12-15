import argparse
import os


def main() -> None:
    parser = argparse.ArgumentParser(description="Native MODEP touchscreen controller")
    parser.add_argument("--backend", choices=("mock", "modep"), default="mock")
    parser.add_argument("--server", help="Actual MOD-UI base URL, e.g. http://modep.local")
    parser.add_argument("--size", default="800x480", help="Window size WIDTHxHEIGHT")
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument(
        "--input-mode", choices=("auto", "x11"), default="auto",
        help="Use only X11 pointer input in kiosk mode; auto preserves native input providers",
    )
    args = parser.parse_args()
    if args.backend == "modep" and not args.server:
        parser.error("--server is required with --backend modep")
    if args.backend == "mock" and args.server:
        parser.error("--server only applies to --backend modep")
    try:
        width, height = (int(value) for value in args.size.lower().split("x"))
        if width < 480 or height < 320:
            raise ValueError
    except ValueError:
        parser.error("--size must be WIDTHxHEIGHT, at least 480x320")
    if args.server:
        from .modep import server_urls
        try:
            server_urls(args.server)
        except ValueError as error:
            parser.error(str(error))

    os.environ.setdefault("KIVY_NO_ARGS", "1")
    from kivy.config import Config
    Config.set("graphics", "width", str(width))
    Config.set("graphics", "height", str(height))
    Config.set("graphics", "fullscreen", "auto" if args.fullscreen else "0")
    Config.set("kivy", "keyboard_mode", "systemanddock" if args.fullscreen else "system")
    if args.input_mode == "x11":
        # X11 already delivers touch as pointer events; native providers duplicate it.
        for provider in Config.options("input"):
            Config.remove_option("input", provider)
    Config.set("input", "mouse", "mouse,disable_multitouch")

    from .ui import PedalboardApp
    PedalboardApp(backend_name=args.backend, server=args.server).run()


if __name__ == "__main__":
    main()
