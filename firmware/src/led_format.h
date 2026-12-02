#pragma once

#include <Arduino.h>
#include <FS.h>
#include <vector>

constexpr size_t LED_HEADER_SIZE = 32;

enum class ColorOrder : uint8_t {
    GRB = 0,
    RGB = 1,
    BRG = 2,
};

enum class LedType : uint8_t {
    WS2812B = 0,
    WS2811  = 1,
};

enum class LayoutMode : uint8_t {
    PROGRESSIVE = 0,
    SERPENTINE  = 1,
};

struct LedHeader {
    uint16_t   width;
    uint16_t   height;
    uint8_t    fps;
    uint32_t   frameCount;
    ColorOrder colorOrder;
    LedType    ledType;
    uint8_t    gpio;
    bool       loop;
    uint8_t    brightness;  // Informational only; already baked into frames
    LayoutMode layout;      // Informational only; mapping already applied

    uint32_t pixelCount() const {
        return static_cast<uint32_t>(width) * static_cast<uint32_t>(height);
    }

    size_t frameBytes() const {
        return static_cast<size_t>(pixelCount()) * 3U;
    }
};

// Mount SD_MMC using the spec pin table (sets active1BitOut to true if mounted in 1-bit mode).
bool mountSdCard(bool& active1BitOut);

// Validate LED data GPIO per spec (never 6-11, 34-39, >39, or active SD_MMC pins).
bool isValidLedGpio(uint8_t gpio, bool sd1BitMode, String& errMsg);

// Parse and validate a 32-byte .led header buffer against fileSize.
bool parseLedHeader(const uint8_t raw[LED_HEADER_SIZE],
                    uint64_t fileSize,
                    bool sd1BitMode,
                    LedHeader& outHeader,
                    String& errMsg);

// Read and validate header from an already-open SD file (rewinds/positions at byte 32 on success).
bool readAndValidateLedHeader(fs::File& file,
                              bool sd1BitMode,
                              LedHeader& outHeader,
                              String& errMsg);

// Scan /videos/*.led on SD_MMC and return full paths sorted lexicographically by name.
bool scanVideoPlaylist(std::vector<String>& outPaths, String& errMsg);

const char* colorOrderName(ColorOrder order);
const char* ledTypeName(LedType type);
const char* layoutModeName(LayoutMode layout);
