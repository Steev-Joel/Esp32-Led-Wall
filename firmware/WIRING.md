# ESP32 LED Wall Wiring & Verification

## 1. System Wiring Diagram (Text / ASCII)

```text
  +--------------------+
  |   5V / 12V PSU     |  (Sized for total LEDs; 5V for WS2812B, 5V/12V for WS2811)
  |  +V            GND |
  +---+-------------+--+
      |             |
      |   +---------+-----------------------------------------------+
      |   |         |                                               |
      |   |    +----+----+ 1000 uF (6.3V+ / 16V+ electrolytic)      |
      |   |    |  +   -  | across LED +V and GND near strip start   |
      |   |    +----+----+                                          |
      |   |         |                                               |
      v   v         |                                               v
  +---+-------------+--+                                     +------+-----------+
  | LED Matrix / Strip |                                     | ESP32 Dev Module |
  |                    |                                     |                  |
  | +V   GND      DIN  |                                     | GND   5V/VIN     |
  +--+----+--------+---+                                     +--+-----+---------+
     |    |        ^                                            |     |
     |    |        |   330 ohm resistor (close to DIN)          |     | (optional 5V buck
     |    |        +---/\/\/\/---+                              |     |  or USB power)
     |    |                      |                              |     |
     |    |              +-------+--------+                     |     |
     |    |              | 74AHCT125 /    |                     |     |
     |    |              | 74HCT245       |                     |     |
     |    |              | Level Shifter  |                     |     |
     |    |              | (3.3V -> 5.0V) |                     |     |
     |    |              | VCC=5V  OE=GND |                     |     |
     |    |              |  1Y       1A   |<--------------------+ GPIO 18 (default)
     |    |              +-------+--------+   (header `gpio`,   | (Never 6-11, 34-39)
     |    |                      |             default 18)      |
     |    +----------------------+------------------------------+ Common Ground (GND)
     |
     +=====> Power Injection (+V & GND) every ~256 LEDs (thick wire directly to PSU)
```

### Signal & Power Rules
- **Data Path**: `ESP32 GPIO (default 18)` -> `3.3V-to-5V Level Shifter (74AHCT125 / 74HCT245, not slow I2C MOSFET shifters)` -> `330 Ω series resistor` -> `LED DIN`.
  - Keep the level shifter and `330 Ω` resistor close to the first LED input.
  - Never use ESP32 **GPIO 6–11** (SPI flash) or **GPIO 34–39** (input-only).
- **Bulk Capacitor**: Place a **1000 µF** electrolytic capacitor (rated >= 6.3 V for 5 V strips, >= 16 V for 12 V strips) across `+V` and `GND` right at the LED power feed.
- **Common Ground**: Tie **PSU GND**, **ESP32 GND**, **level shifter GND**, and **LED strip GND** together at a solid common ground reference.
- **Power Injection**: Inject `+V` and `GND` directly from the PSU every **~256 LEDs** (and at both ends of long runs) to prevent voltage drop and color shift (red/pink tinting at white). Never power the LED wall through the ESP32 `5V`/`VIN` trace.

---

## 2. SD_MMC Pin Table (FAT32 MicroSD)

Format the MicroSD card as **FAT32** and place `.led` files inside `/videos/` (played in lexicographical name order).

### 1-Bit Mode (Default, Recommended)
| SD Card Pin | ESP32 GPIO | Notes |
|-------------|------------|-------|
| `CLK` (SCK) | `GPIO 14`  | Clock |
| `CMD` (MOSI/DI) | `GPIO 15` | Command |
| `D0` (MISO/DO)  | `GPIO 2`  | Data 0 (add 10 kΩ pull-up to 3.3V if card fails to mount; disconnect if flashing fails on some dev boards) |
| `VCC`       | `3.3V`     | Do not feed 5V directly to a bare 3.3V SD socket |
| `GND`       | `GND`      | Common ground |

### 4-Bit Mode (Optional: set `SD_MMC_1BIT_MODE=0` in `config.h`)
Adds the following three lines to the 1-bit pins above:

| SD Card Pin | ESP32 GPIO | Notes |
|-------------|------------|-------|
| `D1`        | `GPIO 4`   | Data 1 |
| `D2`        | `GPIO 12`  | **Strapping pin (MTDI)**: if a pull-up pulls GPIO 12 high on reset, boot will fail. Use 1-bit mode if boot fails. |
| `D3`        | `GPIO 13`  | Data 3 / CS |

> Note: Unused SD lines in 1-bit mode still benefit from 10 kΩ pull-ups to 3.3V on `CMD` and `D0` on bare breakouts.

---

## 3. Multi-Pin Parallel Output (Optional, Off by Default)

Disabled by default (`ENABLE_MULTI_PIN_PARALLEL=0`). When enabled in `platformio.ini` or `src/config.h`:
- Physical LED indices are partitioned evenly across `MULTI_PIN_COUNT` (default 4) strips starting with the `.led` header's `gpio` and `MULTI_PIN_LIST` (`18, 19, 21, 22`).
- Each output pin requires its own level shifter channel and `330 Ω` series resistor.

---

## 4. Test Checklist (`tests/test_8x8.led`)

Copy `tests/test_8x8.led` onto a FAT32 SD card as `/videos/test_8x8.led`.
Expected header parameters: `8x8` (64 LEDs), `10 fps`, `30 frames`, `GRB`, `WS2812B`, `GPIO 18`, `loop=1`, `progressive`.

- [ ] **Boot & Serial Log**: Open Serial Monitor at `115200` baud. Confirm `SD_MMC` mounts, `/videos/test_8x8.led` is listed, and header logs `8x8 @ 10 fps | frames=30 | color=GRB | type=WS2812B | gpio=18 | loop=1 | layout=progressive`.
- [ ] **Orientation**: On **frame 0** (the start of each 3.0 s loop), verify **physical pixel 0** (first LED on the data line) flashes **bright pure red** (`255, 0, 0`), and the moving sine-wave gradient flows smoothly across rows/columns without mirrored or scrambled pixels. (Note: `test_8x8.led` uses `progressive` layout; if your physical panel is wired `serpentine`, every odd row will appear horizontally flipped until you re-export with `serpentine` in the converter.)
- [ ] **Color Order**: Confirm pixel 0 on frame 0 is **Red** (not Green or Blue), and the background gradient cycles cleanly through red, green, and blue regions. If pixel 0 flashes Green or Blue, the strip's hardware color order does not match `GRB` in the header.
- [ ] **FPS & Loop Timing**: Time 10 loop cycles with a stopwatch. With 30 frames at `10 fps`, each loop takes **3.0 seconds** (10 loops = **30.0 seconds**), with pixel 0 flashing red cleanly once every 3.0 s and **0 dropped frames** reported on Serial.
- [ ] **Error State Check**: Boot with the SD card removed (or `/videos/` empty, or a corrupt `.led` header). Confirm **pixel 0 blinks red** every ~500 ms and Serial prints the `[ERROR]` diagnostic message.
