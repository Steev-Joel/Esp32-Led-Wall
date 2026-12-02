# LED video format (read-only for all agents)

File: video.led (little-endian). Playlist: /videos/*.led on SD (FAT32), played in name order.

Header, 32 bytes:
 0  4  magic "LEDV"
 4  1  version = 1
 5  2  width u16
 7  2  height u16
 9  1  fps u8
10  4  frame_count u32
14  1  color_order u8   0=GRB 1=RGB 2=BRG
15  1  led_type u8      0=WS2812B 1=WS2811
16  1  gpio u8
17  1  loop u8          0/1
18  1  brightness u8    0-255, informational only (already baked into frames)
19  1  layout u8        0=progressive 1=serpentine (informational; mapping already applied)
20 12  zero padding

Body: frame_count * (width*height*3) bytes.
Each frame is in physical LED order (pixel 0 = first LED on the data line), bytes already in color_order. Firmware does no remapping, gamma or scaling.

ESP32 pins:
 LED data: header gpio (default 18). Never 6-11, 34-39.
 SD_MMC 1-bit: CLK 14, CMD 15, D0 2. 4-bit adds D1 4, D2 12, D3 13 (GPIO 12 is a strapping pin; use 1-bit if boot fails).

Test file: converter must be able to emit tests/test_8x8.led (8x8, 10 fps, 30 frames, moving gradient with a red pixel at index 0 on frame 0) for firmware verification.