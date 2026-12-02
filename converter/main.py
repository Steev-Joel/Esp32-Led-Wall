import argparse
from pathlib import Path
import sys

from led_converter.test_gen import generate_test_8x8

DEFAULT_TEST_OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "test_8x8.led"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ESP32 LED Wall desktop video converter (.led format)."
    )
    parser.add_argument(
        "--generate-test",
        action="store_true",
        help="Generate tests/test_8x8.led per spec/SPEC.md and exit.",
    )
    parser.add_argument(
        "--test-output",
        type=Path,
        default=DEFAULT_TEST_OUTPUT,
        help="Output path for --generate-test (default: tests/test_8x8.led).",
    )
    parser.add_argument(
        "--preview",
        type=Path,
        default=None,
        help="Open an existing .led file directly in the LED matrix previewer.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if args.generate_test:
        out = generate_test_8x8(args.test_output)
        print(f"Generated {out} ({out.stat().st_size} bytes)")
        return 0

    from PyQt5.QtWidgets import QApplication
    from led_converter.gui import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow(preview_file=args.preview)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
