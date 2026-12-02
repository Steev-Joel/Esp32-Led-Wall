#include "led_driver.h"

#include <cstring>

neoPixelType LedDriver::toNeoPixelType(ColorOrder order, LedType type) {
    neoPixelType orderFlag = NEO_GRB;
    switch (order) {
        case ColorOrder::GRB: orderFlag = NEO_GRB; break;
        case ColorOrder::RGB: orderFlag = NEO_RGB; break;
        case ColorOrder::BRG: orderFlag = NEO_BRG; break;
    }

    neoPixelType freqFlag = NEO_KHZ800;
#if WS2811_USE_400KHZ
    if (type == LedType::WS2811) {
        freqFlag = NEO_KHZ400;
    }
#else
    (void)type;
#endif

    return orderFlag + freqFlag;
}

void LedDriver::deinit() {
    for (size_t i = 0; i < kMaxStrips; ++i) {
        if (strips_[i]) {
            delete strips_[i];
            strips_[i] = nullptr;
        }
        stripCounts_[i]  = 0;
        stripOffsets_[i] = 0;
    }
    activeStrips_ = 0;
    totalPixels_  = 0;
    configured_   = false;
}

bool LedDriver::configureFromHeader(const LedHeader& header, bool sd1BitMode, String& errMsg) {
    deinit();

    const uint32_t pixels = header.pixelCount();
    if (pixels == 0 || pixels > MAX_SUPPORTED_PIXELS) {
        errMsg = "Invalid pixel count for LED driver";
        return false;
    }

    const neoPixelType pixelType = toNeoPixelType(header.colorOrder, header.ledType);

#if ENABLE_MULTI_PIN_PARALLEL
    uint8_t pins[kMaxStrips];
    pins[0] = header.gpio;
    size_t pinCount = 1;

    for (size_t i = 0; i < MULTI_PIN_COUNT && pinCount < kMaxStrips; ++i) {
        const uint8_t candidate = MULTI_PIN_LIST[i];
        bool duplicate = false;
        for (size_t j = 0; j < pinCount; ++j) {
            if (pins[j] == candidate) {
                duplicate = true;
                break;
            }
        }
        if (duplicate) {
            continue;
        }
        String pinErr;
        if (!isValidLedGpio(candidate, sd1BitMode, pinErr)) {
            errMsg = String("Multi-pin config error: ") + pinErr;
            deinit();
            return false;
        }
        pins[pinCount++] = candidate;
    }

    const uint32_t base = pixels / pinCount;
    const uint32_t rem  = pixels % pinCount;
    uint32_t offset     = 0;

    for (size_t i = 0; i < pinCount; ++i) {
        const uint32_t count = base + (i < rem ? 1U : 0U);
        if (count == 0) {
            continue;
        }
        Adafruit_NeoPixel* strip = new Adafruit_NeoPixel(count, pins[i], pixelType);
        if (!strip || !strip->getPixels()) {
            delete strip;
            errMsg = "Out of memory allocating Adafruit_NeoPixel buffer";
            deinit();
            return false;
        }
        strip->begin();
        strip->clear();
        strip->show();

        strips_[activeStrips_]       = strip;
        stripCounts_[activeStrips_]  = count;
        stripOffsets_[activeStrips_] = offset;
        activeStrips_++;
        offset += count;
    }
#else
    (void)sd1BitMode;
    Adafruit_NeoPixel* strip = new Adafruit_NeoPixel(pixels, header.gpio, pixelType);
    if (!strip || !strip->getPixels()) {
        delete strip;
        errMsg = "Out of memory allocating Adafruit_NeoPixel buffer";
        deinit();
        return false;
    }
    strip->begin();
    strip->clear();
    strip->show();

    strips_[0]       = strip;
    stripCounts_[0]  = pixels;
    stripOffsets_[0] = 0;
    activeStrips_    = 1;
#endif

    totalPixels_ = pixels;
    configured_  = true;

    Serial.printf("[LED] Configured %lu px (%ux%u), GPIO=%u, color=%s, type=%s, strips=%u\n",
                  static_cast<unsigned long>(totalPixels_),
                  header.width,
                  header.height,
                  header.gpio,
                  colorOrderName(header.colorOrder),
                  ledTypeName(header.ledType),
                  static_cast<unsigned>(activeStrips_));
    return true;
}

void LedDriver::ensureErrorStrip() {
    if (configured_ && activeStrips_ > 0 && strips_[0]) {
        return;
    }
    deinit();

    Adafruit_NeoPixel* strip =
        new Adafruit_NeoPixel(1, DEFAULT_LED_GPIO, NEO_GRB + NEO_KHZ800);
    if (!strip || !strip->getPixels()) {
        delete strip;
        return;
    }
    strip->begin();
    strip->clear();
    strip->show();

    strips_[0]       = strip;
    stripCounts_[0]  = 1;
    stripOffsets_[0] = 0;
    activeStrips_    = 1;
    totalPixels_     = 1;
    configured_      = true;
}

void LedDriver::showRawFrame(const uint8_t* frameData, size_t frameBytes) {
    if (!configured_ || !frameData) {
        return;
    }
    const size_t expectedTotalBytes = static_cast<size_t>(totalPixels_) * 3U;
    if (frameBytes < expectedTotalBytes) {
        return;
    }

    for (size_t i = 0; i < activeStrips_; ++i) {
        Adafruit_NeoPixel* strip = strips_[i];
        uint8_t* dst             = strip ? strip->getPixels() : nullptr;
        if (!dst) {
            continue;
        }
        const size_t chunkBytes = static_cast<size_t>(stripCounts_[i]) * 3U;
        const size_t srcOffset  = static_cast<size_t>(stripOffsets_[i]) * 3U;
        std::memcpy(dst, frameData + srcOffset, chunkBytes);
        strip->show();
    }
}

void LedDriver::clearAll() {
    if (!configured_) {
        return;
    }
    for (size_t i = 0; i < activeStrips_; ++i) {
        if (strips_[i]) {
            strips_[i]->clear();
            strips_[i]->show();
        }
    }
}

void LedDriver::setErrorPixelRed(bool on) {
    ensureErrorStrip();
    if (!configured_ || activeStrips_ == 0 || !strips_[0]) {
        return;
    }
    for (size_t i = 0; i < activeStrips_; ++i) {
        if (!strips_[i]) {
            continue;
        }
        strips_[i]->clear();
        if (i == 0 && on) {
            strips_[i]->setPixelColor(0, strips_[i]->Color(255, 0, 0));
        }
        strips_[i]->show();
    }
}
