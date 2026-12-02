#include "led_format.h"
#include "config.h"

#include <SD_MMC.h>
#include <algorithm>

namespace {

uint16_t readU16LE(const uint8_t* p) {
    return static_cast<uint16_t>(p[0]) | (static_cast<uint16_t>(p[1]) << 8);
}

uint32_t readU32LE(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) |
           (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) |
           (static_cast<uint32_t>(p[3]) << 24);
}

bool endsWithLedExt(const String& name) {
    if (name.length() < 4) {
        return false;
    }
    String tail = name.substring(name.length() - 4);
    tail.toLowerCase();
    return tail == ".led";
}

String extractBaseName(const char* rawName) {
    String s(rawName);
    int slash = s.lastIndexOf('/');
    if (slash >= 0) {
        s = s.substring(slash + 1);
    }
    return s;
}

}  // namespace

bool mountSdCard(bool& active1BitOut) {
#if SD_MMC_1BIT_MODE
    SD_MMC.setPins(SD_PIN_CLK, SD_PIN_CMD, SD_PIN_D0);
    if (!SD_MMC.begin(SD_MOUNT_POINT, true)) {
        Serial.println("[ERROR] SD_MMC 1-bit mount failed (CLK=14, CMD=15, D0=2).");
        return false;
    }
    active1BitOut = true;
#else
    SD_MMC.setPins(SD_PIN_CLK, SD_PIN_CMD, SD_PIN_D0, SD_PIN_D1, SD_PIN_D2, SD_PIN_D3);
    if (SD_MMC.begin(SD_MOUNT_POINT, false)) {
        active1BitOut = false;
    } else {
        Serial.println("[WARN] SD_MMC 4-bit mount failed; falling back to 1-bit mode...");
        SD_MMC.end();
        SD_MMC.setPins(SD_PIN_CLK, SD_PIN_CMD, SD_PIN_D0);
        if (!SD_MMC.begin(SD_MOUNT_POINT, true)) {
            Serial.println("[ERROR] SD_MMC 1-bit fallback mount also failed.");
            return false;
        }
        active1BitOut = true;
    }
#endif

    uint8_t cardType = SD_MMC.cardType();
    if (cardType == CARD_NONE) {
        Serial.println("[ERROR] No SD card detected in SD_MMC slot.");
        SD_MMC.end();
        return false;
    }

    Serial.printf("[SD] Mounted SD_MMC (%s-bit), card size: %llu MB\n",
                  active1BitOut ? "1" : "4",
                  static_cast<unsigned long long>(SD_MMC.cardSize() / (1024ULL * 1024ULL)));
    return true;
}

bool isValidLedGpio(uint8_t gpio, bool sd1BitMode, String& errMsg) {
    if (gpio > 39) {
        errMsg = String("GPIO ") + gpio + " out of range (0-39)";
        return false;
    }
    if (gpio >= 6 && gpio <= 11) {
        errMsg = String("GPIO ") + gpio + " is reserved for ESP32 SPI flash (6-11)";
        return false;
    }
    if (gpio >= 34 && gpio <= 39) {
        errMsg = String("GPIO ") + gpio + " is input-only (34-39)";
        return false;
    }
    if (gpio == SD_PIN_CLK || gpio == SD_PIN_CMD || gpio == SD_PIN_D0) {
        errMsg = String("GPIO ") + gpio + " conflicts with SD_MMC 1-bit pins (2, 14, 15)";
        return false;
    }
    if (!sd1BitMode && (gpio == SD_PIN_D1 || gpio == SD_PIN_D2 || gpio == SD_PIN_D3)) {
        errMsg = String("GPIO ") + gpio + " conflicts with SD_MMC 4-bit pins (4, 12, 13)";
        return false;
    }
    return true;
}

bool parseLedHeader(const uint8_t raw[LED_HEADER_SIZE],
                    uint64_t fileSize,
                    bool sd1BitMode,
                    LedHeader& outHeader,
                    String& errMsg) {
    if (raw[0] != 'L' || raw[1] != 'E' || raw[2] != 'D' || raw[3] != 'V') {
        errMsg = "Invalid magic bytes (expected 'LEDV')";
        return false;
    }

    const uint8_t version = raw[4];
    if (version != 1) {
        errMsg = String("Unsupported version ") + version + " (expected 1)";
        return false;
    }

    const uint16_t width      = readU16LE(&raw[5]);
    const uint16_t height     = readU16LE(&raw[7]);
    const uint8_t  fps        = raw[9];
    const uint32_t frameCount = readU32LE(&raw[10]);
    const uint8_t  colorOrder = raw[14];
    const uint8_t  ledType    = raw[15];
    const uint8_t  gpio       = raw[16];
    const uint8_t  loop       = raw[17];
    const uint8_t  brightness = raw[18];
    const uint8_t  layout     = raw[19];

    if (width == 0 || height == 0) {
        errMsg = "Invalid dimensions (width or height is 0)";
        return false;
    }

    const uint32_t pixels = static_cast<uint32_t>(width) * static_cast<uint32_t>(height);
    if (pixels > MAX_SUPPORTED_PIXELS) {
        errMsg = String("Pixel count ") + pixels + " exceeds MAX_SUPPORTED_PIXELS (" + MAX_SUPPORTED_PIXELS + ")";
        return false;
    }

    if (fps == 0) {
        errMsg = "Invalid FPS (0)";
        return false;
    }

    if (frameCount == 0) {
        errMsg = "Invalid frame_count (0)";
        return false;
    }

    if (colorOrder > static_cast<uint8_t>(ColorOrder::BRG)) {
        errMsg = String("Invalid color_order ") + colorOrder + " (expected 0=GRB, 1=RGB, 2=BRG)";
        return false;
    }

    if (ledType > static_cast<uint8_t>(LedType::WS2811)) {
        errMsg = String("Invalid led_type ") + ledType + " (expected 0=WS2812B, 1=WS2811)";
        return false;
    }

    if (!isValidLedGpio(gpio, sd1BitMode, errMsg)) {
        return false;
    }

    if (loop > 1) {
        errMsg = String("Invalid loop flag ") + loop + " (expected 0 or 1)";
        return false;
    }

    if (layout > static_cast<uint8_t>(LayoutMode::SERPENTINE)) {
        errMsg = String("Invalid layout ") + layout + " (expected 0=progressive, 1=serpentine)";
        return false;
    }

    const uint64_t expectedBodyBytes =
        static_cast<uint64_t>(frameCount) * static_cast<uint64_t>(pixels) * 3ULL;
    const uint64_t expectedMinSize = static_cast<uint64_t>(LED_HEADER_SIZE) + expectedBodyBytes;
    if (fileSize < expectedMinSize) {
        errMsg = String("Truncated .led file: size=") + static_cast<unsigned long>(fileSize) +
                 ", expected at least " + static_cast<unsigned long>(expectedMinSize);
        return false;
    }

    outHeader.width      = width;
    outHeader.height     = height;
    outHeader.fps        = fps;
    outHeader.frameCount = frameCount;
    outHeader.colorOrder = static_cast<ColorOrder>(colorOrder);
    outHeader.ledType    = static_cast<LedType>(ledType);
    outHeader.gpio       = gpio;
    outHeader.loop       = (loop != 0);
    outHeader.brightness = brightness;
    outHeader.layout     = static_cast<LayoutMode>(layout);
    return true;
}

bool readAndValidateLedHeader(fs::File& file,
                              bool sd1BitMode,
                              LedHeader& outHeader,
                              String& errMsg) {
    if (!file || file.isDirectory()) {
        errMsg = "File handle invalid or is a directory";
        return false;
    }

    const uint64_t fileSize = file.size();
    if (fileSize < LED_HEADER_SIZE) {
        errMsg = "File smaller than 32-byte LEDV header";
        return false;
    }

    if (!file.seek(0)) {
        errMsg = "Failed to seek to header offset 0";
        return false;
    }

    uint8_t raw[LED_HEADER_SIZE];
    if (file.read(raw, LED_HEADER_SIZE) != LED_HEADER_SIZE) {
        errMsg = "Failed to read 32-byte header";
        return false;
    }

    return parseLedHeader(raw, fileSize, sd1BitMode, outHeader, errMsg);
}

bool scanVideoPlaylist(std::vector<String>& outPaths, String& errMsg) {
    outPaths.clear();

    File dir = SD_MMC.open(VIDEO_DIR);
    if (!dir) {
        errMsg = String("Missing ") + VIDEO_DIR + " directory on SD card";
        return false;
    }
    if (!dir.isDirectory()) {
        dir.close();
        errMsg = String(VIDEO_DIR) + " is not a directory";
        return false;
    }

    while (true) {
        File entry = dir.openNextFile();
        if (!entry) {
            break;
        }
        if (!entry.isDirectory()) {
            String base = extractBaseName(entry.name());
            if (!base.startsWith(".") && endsWithLedExt(base)) {
                outPaths.push_back(String(VIDEO_DIR) + "/" + base);
            }
        }
        entry.close();
    }
    dir.close();

    if (outPaths.empty()) {
        errMsg = String("No .led files found in ") + VIDEO_DIR;
        return false;
    }

    std::sort(outPaths.begin(), outPaths.end(), [](const String& a, const String& b) {
        return strcmp(a.c_str(), b.c_str()) < 0;
    });

    return true;
}

const char* colorOrderName(ColorOrder order) {
    switch (order) {
        case ColorOrder::GRB: return "GRB";
        case ColorOrder::RGB: return "RGB";
        case ColorOrder::BRG: return "BRG";
        default:              return "UNKNOWN";
    }
}

const char* ledTypeName(LedType type) {
    switch (type) {
        case LedType::WS2812B: return "WS2812B";
        case LedType::WS2811:  return "WS2811";
        default:               return "UNKNOWN";
    }
}

const char* layoutModeName(LayoutMode layout) {
    switch (layout) {
        case LayoutMode::PROGRESSIVE: return "progressive";
        case LayoutMode::SERPENTINE:  return "serpentine";
        default:                      return "unknown";
    }
}
