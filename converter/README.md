# ESP32 LED Wall Converter

Cross-platform PyQt5 desktop tool to convert short videos (`< 60 s`) into the `LEDV` v1 binary `.led` format defined in `spec/SPEC.md`.

## Setup

```bash
pip install -r converter/requirements.txt
```

## Usage

Launch the GUI:

```bash
python converter/main.py
```

Generate the `tests/test_8x8.led` verification file (`8x8`, `10 fps`, `30 frames`, moving gradient with red pixel at index `0` on frame `0`):

```bash
python converter/main.py --generate-test
```

Preview an existing `.led` file directly:

```bash
python converter/main.py --preview tests/test_8x8.led
```
