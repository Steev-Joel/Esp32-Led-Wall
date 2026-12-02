#include <Arduino.h>
#include <SD_MMC.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <freertos/task.h>
#include <vector>

#include "config.h"
#include "led_driver.h"
#include "led_format.h"
#include "ring_buffer.h"
#include "wifi_upload.h"

namespace {

enum class PlayerMode : uint8_t {
    IDLE = 0,
    PLAYING,
    ERROR_BLINK,
};

// Shared player coordination state (Core 0 producer <-> Core 1 consumer)
volatile PlayerMode g_mode          = PlayerMode::IDLE;
volatile bool       g_producerDone  = false;
volatile bool       g_stopRequested = false;
volatile bool       g_reloadPlaylist = false;
volatile bool       g_uploadPaused  = false;

bool             g_sdMounted     = false;
bool             g_sd1BitMode    = (SD_MMC_1BIT_MODE != 0);
LedHeader        g_activeHeader{};
FrameRingBuffer  g_ringBuffer;
LedDriver        g_ledDriver;

SemaphoreHandle_t g_startPlaybackSem = nullptr;
SemaphoreHandle_t g_outputStoppedSem = nullptr;
SemaphoreHandle_t g_sdMutex          = nullptr;
TaskHandle_t      g_readerTaskHandle = nullptr;
TaskHandle_t      g_outputTaskHandle = nullptr;

// Telemetry (written by Core 1, read for status)
String            g_currentFilePath;
volatile uint32_t g_totalDroppedFrames = 0;
volatile uint32_t g_framesShown        = 0;

void IRAM_ATTR frameTimerCallback(void* arg) {
    (void)arg;
    if (g_outputTaskHandle) {
        xTaskNotifyGive(g_outputTaskHandle);
    }
}

void enterErrorState(const String& reason) {
    Serial.printf("[ERROR] %s\n", reason.c_str());
    g_mode = PlayerMode::ERROR_BLINK;
}

bool allocateRingBufferWithFallback(size_t frameBytes) {
    for (size_t slots = RING_BUFFER_FRAMES; slots >= 4; --slots) {
        if (g_ringBuffer.allocate(frameBytes, slots)) {
            if (slots < RING_BUFFER_FRAMES) {
                Serial.printf("[WARN] Ring buffer reduced to %u slots due to RAM limits\n",
                              static_cast<unsigned>(slots));
            }
            return true;
        }
    }
    return false;
}

bool readFrameFromSd(File& file, uint8_t* dst, size_t frameBytes) {
    if (g_sdMutex) {
        xSemaphoreTake(g_sdMutex, portMAX_DELAY);
    }
    const size_t bytesRead = file.read(dst, frameBytes);
    if (g_sdMutex) {
        xSemaphoreGive(g_sdMutex);
    }
    return bytesRead == frameBytes;
}

// ============================================================================
// Core 1 Task: Exact-FPS LED Output via esp_timer (NO SD reads in this task)
// ============================================================================
void outputTask(void* param) {
    (void)param;
    bool blinkOn = false;

    for (;;) {
        if (g_mode == PlayerMode::ERROR_BLINK) {
            g_ledDriver.setErrorPixelRed(blinkOn);
            blinkOn = !blinkOn;
            if (xSemaphoreTake(g_startPlaybackSem, pdMS_TO_TICKS(ERROR_BLINK_INTERVAL_MS)) == pdTRUE) {
                blinkOn = false;
                // Fall through to check PLAYING
            } else {
                continue;
            }
        } else {
            if (xSemaphoreTake(g_startPlaybackSem, pdMS_TO_TICKS(100)) != pdTRUE) {
                continue;
            }
        }

        if (g_mode != PlayerMode::PLAYING) {
            continue;
        }

        const LedHeader hdr        = g_activeHeader;
        const size_t    frameBytes = hdr.frameBytes();
        String          drvErr;

        if (!g_ledDriver.configureFromHeader(hdr, g_sd1BitMode, drvErr)) {
            enterErrorState(String("LED driver init failed: ") + drvErr);
            xSemaphoreGive(g_outputStoppedSem);
            continue;
        }

        const uint64_t periodUs = 1000000ULL / static_cast<uint64_t>(hdr.fps);
        esp_timer_handle_t frameTimer = nullptr;
        esp_timer_create_args_t timerArgs{};
        timerArgs.callback        = &frameTimerCallback;
        timerArgs.arg             = nullptr;
        timerArgs.dispatch_method = ESP_TIMER_TASK;
        timerArgs.name            = "led_fps";

        if (esp_timer_create(&timerArgs, &frameTimer) != ESP_OK ||
            esp_timer_start_periodic(frameTimer, periodUs) != ESP_OK) {
            if (frameTimer) {
                esp_timer_delete(frameTimer);
            }
            enterErrorState("Failed to start esp_timer for FPS pacing");
            xSemaphoreGive(g_outputStoppedSem);
            continue;
        }

        // Clear stale notifications before entering frame loop
        ulTaskNotifyTake(pdTRUE, 0);

        uint32_t videoDropped    = 0;
        uint32_t lastLoggedDrops = 0;
        uint32_t lastDropLogMs   = millis();
        uint32_t shown           = 0;

        for (;;) {
            if (g_stopRequested || g_mode != PlayerMode::PLAYING) {
                break;
            }

            const uint32_t ticks = ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(200));
            if (g_stopRequested || g_mode != PlayerMode::PLAYING) {
                break;
            }
            if (ticks == 0) {
                continue;
            }

            // If output fell behind by multiple frame periods, drop intermediate queued frames
            // instead of stuttering/stretching playback time.
            if (ticks > 1) {
                const uint32_t missed = ticks - 1;
                for (uint32_t m = 0; m < missed; ++m) {
                    if (g_ringBuffer.peekReadSlot() != nullptr) {
                        g_ringBuffer.releaseReadSlot();
                        if (g_readerTaskHandle) {
                            xTaskNotifyGive(g_readerTaskHandle);
                        }
                    }
                    videoDropped++;
                    g_totalDroppedFrames++;
                }
            }

            const uint8_t* framePtr = g_ringBuffer.peekReadSlot();
            if (framePtr != nullptr) {
                g_ledDriver.showRawFrame(framePtr, frameBytes);
                g_ringBuffer.releaseReadSlot();
                if (g_readerTaskHandle) {
                    xTaskNotifyGive(g_readerTaskHandle);
                }
                shown++;
                g_framesShown = shown;
            } else {
                if (g_producerDone) {
                    // All frames for this non-looping video have been output.
                    break;
                }
                // Ring buffer underrun: skip this frame slot rather than stalling.
                videoDropped++;
                g_totalDroppedFrames++;
            }

            if (videoDropped != lastLoggedDrops) {
                const uint32_t nowMs = millis();
                if (lastLoggedDrops == 0 || (nowMs - lastDropLogMs) >= DROP_LOG_INTERVAL_MS) {
                    Serial.printf("[WARN] Dropped %lu frame(s) (video total=%lu, session total=%lu)\n",
                                  static_cast<unsigned long>(videoDropped - lastLoggedDrops),
                                  static_cast<unsigned long>(videoDropped),
                                  static_cast<unsigned long>(g_totalDroppedFrames));
                    lastLoggedDrops = videoDropped;
                    lastDropLogMs   = nowMs;
                }
            }
        }

        esp_timer_stop(frameTimer);
        esp_timer_delete(frameTimer);
        ulTaskNotifyTake(pdTRUE, 0);

        if (videoDropped != lastLoggedDrops) {
            Serial.printf("[WARN] Final dropped frames for video: %lu (session total=%lu)\n",
                          static_cast<unsigned long>(videoDropped),
                          static_cast<unsigned long>(g_totalDroppedFrames));
        }

        Serial.printf("[PLAY] Video complete: shown=%lu, dropped=%lu\n",
                      static_cast<unsigned long>(shown),
                      static_cast<unsigned long>(videoDropped));

        if (!g_stopRequested && g_mode == PlayerMode::PLAYING) {
            g_ledDriver.clearAll();
            g_mode = PlayerMode::IDLE;
        }

        xSemaphoreGive(g_outputStoppedSem);
    }
}

// ============================================================================
// Core 0 Task: SD_MMC Playlist & Frame Streaming Producer
// ============================================================================
bool streamSingleVideo(const String& path) {
    g_currentFilePath = path;

    if (g_sdMutex) {
        xSemaphoreTake(g_sdMutex, portMAX_DELAY);
    }
    File file = SD_MMC.open(path.c_str(), FILE_READ);
    if (!file) {
        if (g_sdMutex) {
            xSemaphoreGive(g_sdMutex);
        }
        enterErrorState(String("Missing or unreadable file: ") + path);
        return false;
    }

    LedHeader hdr{};
    String errMsg;
    const bool valid = readAndValidateLedHeader(file, g_sd1BitMode, hdr, errMsg);
    if (g_sdMutex) {
        xSemaphoreGive(g_sdMutex);
    }

    if (!valid) {
        file.close();
        enterErrorState(String("Bad header in ") + path + ": " + errMsg);
        return false;
    }

    Serial.printf("[PLAY] %s | %ux%u @ %u fps | frames=%lu | color=%s | type=%s | gpio=%u | loop=%u | layout=%s\n",
                  path.c_str(),
                  hdr.width,
                  hdr.height,
                  hdr.fps,
                  static_cast<unsigned long>(hdr.frameCount),
                  colorOrderName(hdr.colorOrder),
                  ledTypeName(hdr.ledType),
                  hdr.gpio,
                  hdr.loop ? 1U : 0U,
                  layoutModeName(hdr.layout));

    const size_t frameBytes = hdr.frameBytes();
    if (!allocateRingBufferWithFallback(frameBytes)) {
        file.close();
        enterErrorState(String("Out of memory allocating ring buffer (need >= 4 x ") +
                        static_cast<unsigned long>(frameBytes) + " B)");
        return false;
    }

    // Pre-fill ring buffer up to capacity (or frameCount if non-looping and shorter).
    const size_t prefillTarget =
        hdr.loop ? g_ringBuffer.capacity()
                 : min(g_ringBuffer.capacity(), static_cast<size_t>(hdr.frameCount));

    uint32_t nextFrameIdx = 0;
    uint32_t framesQueued = 0;

    for (size_t i = 0; i < prefillTarget; ++i) {
        if (hdr.loop && nextFrameIdx >= hdr.frameCount) {
            if (g_sdMutex) {
                xSemaphoreTake(g_sdMutex, portMAX_DELAY);
            }
            file.seek(LED_HEADER_SIZE);
            if (g_sdMutex) {
                xSemaphoreGive(g_sdMutex);
            }
            nextFrameIdx = 0;
        }

        uint8_t* slot = g_ringBuffer.beginWriteSlot();
        if (!slot || !readFrameFromSd(file, slot, frameBytes)) {
            file.close();
            g_ringBuffer.freeStorage();
            enterErrorState(String("SD read failed prefilling ") + path);
            return false;
        }
        g_ringBuffer.commitWriteSlot();
        nextFrameIdx++;
        framesQueued++;
    }

    // Hand off to Core 1 outputTask
    g_activeHeader  = hdr;
    g_producerDone  = (!hdr.loop && framesQueued >= hdr.frameCount);
    g_stopRequested = false;
    g_mode          = PlayerMode::PLAYING;
    g_framesShown   = 0;

    // Drain any stale stop token before starting
    xSemaphoreTake(g_outputStoppedSem, 0);
    xSemaphoreGive(g_startPlaybackSem);

    // Stream remaining frames into ring buffer
    while (!g_stopRequested && !g_reloadPlaylist && !g_uploadPaused &&
           (hdr.loop || framesQueued < hdr.frameCount)) {
        uint8_t* slot = g_ringBuffer.beginWriteSlot();
        if (!slot) {
            ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(10));
            continue;
        }

        if (hdr.loop && nextFrameIdx >= hdr.frameCount) {
            if (g_sdMutex) {
                xSemaphoreTake(g_sdMutex, portMAX_DELAY);
            }
            const bool seekOk = file.seek(LED_HEADER_SIZE);
            if (g_sdMutex) {
                xSemaphoreGive(g_sdMutex);
            }
            if (!seekOk) {
                enterErrorState(String("SD seek failed looping ") + path);
                g_stopRequested = true;
                break;
            }
            nextFrameIdx = 0;
        }

        if (!readFrameFromSd(file, slot, frameBytes)) {
            enterErrorState(String("SD read failed streaming ") + path);
            g_stopRequested = true;
            break;
        }

        g_ringBuffer.commitWriteSlot();
        nextFrameIdx++;
        framesQueued++;
    }

    if (!hdr.loop && framesQueued >= hdr.frameCount) {
        g_producerDone = true;
    }
    if (g_reloadPlaylist || g_uploadPaused) {
        g_stopRequested = true;
    }

    // Wait for Core 1 outputTask to finish draining remaining buffered frames or stop
    xSemaphoreTake(g_outputStoppedSem, portMAX_DELAY);

    file.close();
    g_ringBuffer.freeStorage();
    return (g_mode != PlayerMode::ERROR_BLINK);
}

void readerTask(void* param) {
    (void)param;

    if (!g_sdMounted) {
        enterErrorState("SD_MMC not mounted; halting playback");
        for (;;) {
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }

    for (;;) {
        while (g_uploadPaused) {
            vTaskDelay(pdMS_TO_TICKS(50));
        }
        g_reloadPlaylist = false;

        if (g_sdMutex) {
            xSemaphoreTake(g_sdMutex, portMAX_DELAY);
        }
        std::vector<String> playlist;
        String scanErr;
        const bool scanOk = scanVideoPlaylist(playlist, scanErr);
        if (g_sdMutex) {
            xSemaphoreGive(g_sdMutex);
        }

        if (!scanOk) {
            enterErrorState(scanErr);
            // Wait until Wi-Fi upload triggers a reload (or idle forever)
            while (!g_reloadPlaylist) {
                vTaskDelay(pdMS_TO_TICKS(250));
            }
            continue;
        }

        Serial.printf("[PLAYLIST] Found %u .led file(s) in %s:\n",
                      static_cast<unsigned>(playlist.size()),
                      VIDEO_DIR);
        for (size_t i = 0; i < playlist.size(); ++i) {
            Serial.printf("  %u. %s\n", static_cast<unsigned>(i + 1), playlist[i].c_str());
        }

        bool playlistAbortedOnError = false;
        for (size_t i = 0; i < playlist.size(); ++i) {
            if (g_reloadPlaylist || g_uploadPaused) {
                break;
            }
            if (!streamSingleVideo(playlist[i])) {
                playlistAbortedOnError = true;
                break;
            }
        }

        if (g_reloadPlaylist || g_uploadPaused) {
            continue;
        }

        if (!playlistAbortedOnError) {
            Serial.println("[PLAYLIST] End of sequence (all non-looping files finished).");
        }

        // Stay in idle or error-blink until a reload is triggered (e.g. Wi-Fi upload)
        while (!g_reloadPlaylist) {
            vTaskDelay(pdMS_TO_TICKS(250));
        }
    }
}

#if ENABLE_WIFI_UPLOAD
void onWifiUploadBegin() {
    g_uploadPaused   = true;
    g_stopRequested  = true;
}

void onWifiUploadEnd(bool success, const String& uploadedPath) {
    (void)uploadedPath;
    g_uploadPaused = false;
    if (success) {
        g_reloadPlaylist = true;
        if (g_mode == PlayerMode::ERROR_BLINK) {
            g_mode = PlayerMode::IDLE;
        }
    }
}

String buildStatusJson() {
    String json = "{";
    json += "\"mode\":";
    switch (g_mode) {
        case PlayerMode::IDLE:        json += "\"idle\""; break;
        case PlayerMode::PLAYING:     json += "\"playing\""; break;
        case PlayerMode::ERROR_BLINK: json += "\"error\""; break;
    }
    json += ",\"file\":\"" + g_currentFilePath + "\"";
    json += ",\"frames_shown\":" + String(static_cast<unsigned long>(g_framesShown));
    json += ",\"dropped_frames\":" + String(static_cast<unsigned long>(g_totalDroppedFrames));
    json += ",\"free_heap\":" + String(static_cast<unsigned long>(ESP.getFreeHeap()));
    json += "}";
    return json;
}
#endif  // ENABLE_WIFI_UPLOAD

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.println();
    Serial.println("=== ESP32 LED Wall Player ===");

    g_startPlaybackSem = xSemaphoreCreateBinary();
    g_outputStoppedSem = xSemaphoreCreateBinary();
    g_sdMutex          = xSemaphoreCreateMutex();

    g_sdMounted = mountSdCard(g_sd1BitMode);

#if ENABLE_WIFI_UPLOAD
    WifiUploadHooks hooks{};
    hooks.sdMutex       = g_sdMutex;
    hooks.onUploadBegin = onWifiUploadBegin;
    hooks.onUploadEnd   = onWifiUploadEnd;
    hooks.getStatusJson = buildStatusJson;
    startWifiUploadService(hooks);
#endif

    xTaskCreatePinnedToCore(outputTask,
                            "led_output",
                            OUTPUT_TASK_STACK,
                            nullptr,
                            OUTPUT_TASK_PRIO,
                            &g_outputTaskHandle,
                            OUTPUT_TASK_CORE);

    xTaskCreatePinnedToCore(readerTask,
                            "sd_reader",
                            READER_TASK_STACK,
                            nullptr,
                            READER_TASK_PRIO,
                            &g_readerTaskHandle,
                            READER_TASK_CORE);
}

void loop() {
    // Work is handled by Core 0 (sd_reader) and Core 1 (led_output).
    vTaskDelay(pdMS_TO_TICKS(1000));
}
