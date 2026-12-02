#pragma once

#include "config.h"

#if ENABLE_WIFI_UPLOAD

#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

struct WifiUploadHooks {
    SemaphoreHandle_t sdMutex;
    void (*onUploadBegin)();
    void (*onUploadEnd)(bool success, const String& uploadedPath);
    String (*getStatusJson)();
};

void startWifiUploadService(const WifiUploadHooks& hooks);

#endif  // ENABLE_WIFI_UPLOAD
