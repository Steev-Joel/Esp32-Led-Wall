#pragma once

#include <Arduino.h>

// ============================================================================
// Feature Flags (OFF by default; can also be overridden via platformio.ini)
// ============================================================================
#ifndef ENABLE_MULTI_PIN_PARALLEL
#define ENABLE_MULTI_PIN_PARALLEL 0
#endif

#ifndef ENABLE_WIFI_UPLOAD
#define ENABLE_WIFI_UPLOAD 0
#endif

// ============================================================================
// SD_MMC Configuration (per spec/SPEC.md)
//   1-bit: CLK=14, CMD=15, D0=2
//   4-bit: adds D1=4, D2=12, D3=13 (GPIO 12 is a strapping pin; use 1-bit if boot fails)
// ============================================================================
#ifndef SD_MMC_1BIT_MODE
#define SD_MMC_1BIT_MODE 1
#endif

constexpr int SD_PIN_CLK = 14;
constexpr int SD_PIN_CMD = 15;
constexpr int SD_PIN_D0  = 2;
constexpr int SD_PIN_D1  = 4;
constexpr int SD_PIN_D2  = 12;
constexpr int SD_PIN_D3  = 13;

constexpr const char* SD_MOUNT_POINT = "/sdcard";
constexpr const char* VIDEO_DIR      = "/videos";

// ============================================================================
// LED Driver & Timing Configuration
// ============================================================================
constexpr uint8_t DEFAULT_LED_GPIO = 18;

// Set to 1 only if using legacy 400 kHz WS2811 ICs; standard WS2812B/WS2811 = 800 kHz
#ifndef WS2811_USE_400KHZ
#define WS2811_USE_400KHZ 0
#endif

// Ring buffer depth (spec requires at least 4 frames)
#ifndef RING_BUFFER_FRAMES
#define RING_BUFFER_FRAMES 6
#endif
static_assert(RING_BUFFER_FRAMES >= 4, "Ring buffer must hold at least 4 frames");

// Maximum pixels sanity bound (prevents integer overflow or absurd headers)
constexpr uint32_t MAX_SUPPORTED_PIXELS = 16384;

// Error blink interval (pixel 0 red)
constexpr uint32_t ERROR_BLINK_INTERVAL_MS = 500;

// Drop-frame Serial log throttling interval
constexpr uint32_t DROP_LOG_INTERVAL_MS = 1000;

// ============================================================================
// FreeRTOS Task Configuration
// ============================================================================
constexpr BaseType_t READER_TASK_CORE     = 0;
constexpr BaseType_t OUTPUT_TASK_CORE     = 1;
constexpr UBaseType_t READER_TASK_PRIO    = 2;
constexpr UBaseType_t OUTPUT_TASK_PRIO    = 4;
constexpr uint32_t READER_TASK_STACK      = 8192;
constexpr uint32_t OUTPUT_TASK_STACK      = 4096;

// ============================================================================
// Optional: Multi-Pin Parallel Output (ENABLE_MULTI_PIN_PARALLEL == 1)
// Splits physical LED indices evenly across MULTI_PIN_COUNT GPIOs.
// Pin 0 uses the header's gpio (or MULTI_PIN_LIST[0] if header gpio is invalid).
// Avoid 6-11 (flash), 34-39 (input-only), and active SD_MMC pins.
// ============================================================================
#if ENABLE_MULTI_PIN_PARALLEL
constexpr uint8_t MULTI_PIN_COUNT = 4;
constexpr uint8_t MULTI_PIN_LIST[MULTI_PIN_COUNT] = {18, 19, 21, 22};
#endif

// ============================================================================
// Optional: Wi-Fi Upload Server (ENABLE_WIFI_UPLOAD == 1)
// Leave WIFI_STA_SSID empty to start a SoftAP directly.
// ============================================================================
#if ENABLE_WIFI_UPLOAD
#ifndef WIFI_STA_SSID
#define WIFI_STA_SSID ""
#endif
#ifndef WIFI_STA_PASS
#define WIFI_STA_PASS ""
#endif
#ifndef WIFI_AP_SSID
#define WIFI_AP_SSID "ESP32-LED-Wall"
#endif
#ifndef WIFI_AP_PASS
#define WIFI_AP_PASS "ledwall123"
#endif
constexpr uint32_t WIFI_STA_CONNECT_TIMEOUT_MS = 8000;
constexpr uint16_t WIFI_HTTP_PORT = 80;
constexpr UBaseType_t WIFI_TASK_PRIO = 1;
constexpr uint32_t WIFI_TASK_STACK = 8192;
#endif
