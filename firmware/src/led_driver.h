#pragma once

#include <Arduino.h>
#include <Adafruit_NeoPixel.h>

#include "config.h"
#include "led_format.h"

class LedDriver {
public:
    LedDriver() = default;
    ~LedDriver() { deinit(); }

    LedDriver(const LedDriver&) = delete;
    LedDriver& operator=(const LedDriver&) = delete;

    // Configure RMT NeoPixel output from a validated .led header.
    bool configureFromHeader(const LedHeader& header, bool sd1BitMode, String& errMsg);

    // Ensure at least a 1-pixel strip is initialized on DEFAULT_LED_GPIO for error indication.
    void ensureErrorStrip();

    // Send a pre-encoded physical-order frame (no remapping, gamma, or scaling).
    void showRawFrame(const uint8_t* frameData, size_t frameBytes);

    // Blank all configured pixels.
    void clearAll();

    // Blink/set pixel 0 red for error states (clears all other pixels).
    void setErrorPixelRed(bool on);

    void deinit();

    bool isConfigured() const { return configured_; }
    uint32_t pixelCount() const { return totalPixels_; }

private:
    static neoPixelType toNeoPixelType(ColorOrder order, LedType type);

#if ENABLE_MULTI_PIN_PARALLEL
    static constexpr size_t kMaxStrips = MULTI_PIN_COUNT;
#else
    static constexpr size_t kMaxStrips = 1;
#endif

    Adafruit_NeoPixel* strips_[kMaxStrips] = {nullptr};
    uint32_t stripCounts_[kMaxStrips]      = {0};
    uint32_t stripOffsets_[kMaxStrips]     = {0};
    size_t   activeStrips_                 = 0;
    uint32_t totalPixels_                  = 0;
    bool     configured_                   = false;
};
