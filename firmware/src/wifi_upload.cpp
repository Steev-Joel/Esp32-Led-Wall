#include "wifi_upload.h"

#if ENABLE_WIFI_UPLOAD

#include <SD_MMC.h>
#include <WebServer.h>
#include <WiFi.h>

namespace {

WebServer g_server(WIFI_HTTP_PORT);
WifiUploadHooks g_hooks{};
File g_uploadFile;
String g_targetPath;
bool g_uploadOk = false;

constexpr const char* TMP_UPLOAD_PATH = "/videos/.upload.tmp";

String sanitizeLedFilename(const String& raw) {
    int slash = raw.lastIndexOf('/');
    int bslash = raw.lastIndexOf('\\');
    int cut = max(slash, bslash);
    String name = (cut >= 0) ? raw.substring(cut + 1) : raw;
    name.trim();
    // Strip characters unsafe on FAT32
    String clean;
    for (size_t i = 0; i < name.length(); ++i) {
        char c = name[i];
        if (isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '-' || c == '.') {
            clean += c;
        }
    }
    if (clean.length() < 5 || clean.startsWith(".")) {
        return "";
    }
    String tail = clean.substring(clean.length() - 4);
    tail.toLowerCase();
    if (tail != ".led") {
        return "";
    }
    return clean;
}

void handleRoot() {
    String html = F(
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>ESP32 LED Wall</title>"
        "<style>body{font-family:sans-serif;max-width:600px;margin:2rem auto;padding:0 1rem;}"
        "input,button{margin:0.5rem 0;padding:0.5rem;}</style></head><body>"
        "<h2>ESP32 LED Wall Uploader</h2>"
        "<form method='POST' action='/upload' enctype='multipart/form-data'>"
        "<input type='file' name='file' accept='.led' required><br>"
        "<button type='submit'>Upload .led</button></form>"
        "<p><a href='/status'>Status JSON</a></p></body></html>");
    g_server.send(200, "text/html", html);
}

void handleStatus() {
    if (g_hooks.getStatusJson) {
        g_server.send(200, "application/json", g_hooks.getStatusJson());
    } else {
        g_server.send(200, "application/json", "{\"status\":\"ok\"}");
    }
}

void handleUploadComplete() {
    if (g_uploadOk) {
        g_server.send(200, "text/plain", String("Uploaded ") + g_targetPath);
    } else {
        g_server.send(400, "text/plain", "Upload failed (invalid .led filename or SD error)");
    }
}

void handleUploadData() {
    HTTPUpload& upload = g_server.upload();

    if (upload.status == UPLOAD_FILE_START) {
        g_uploadOk = false;
        String cleanName = sanitizeLedFilename(upload.filename);
        if (cleanName.isEmpty()) {
            Serial.printf("[WIFI] Rejected upload filename: %s\n", upload.filename.c_str());
            return;
        }
        g_targetPath = String(VIDEO_DIR) + "/" + cleanName;
        Serial.printf("[WIFI] Receiving upload -> %s\n", g_targetPath.c_str());

        if (g_hooks.onUploadBegin) {
            g_hooks.onUploadBegin();
        }
        if (g_hooks.sdMutex) {
            xSemaphoreTake(g_hooks.sdMutex, portMAX_DELAY);
        }

        if (!SD_MMC.exists(VIDEO_DIR)) {
            SD_MMC.mkdir(VIDEO_DIR);
        }
        if (SD_MMC.exists(TMP_UPLOAD_PATH)) {
            SD_MMC.remove(TMP_UPLOAD_PATH);
        }
        g_uploadFile = SD_MMC.open(TMP_UPLOAD_PATH, FILE_WRITE);
        if (g_uploadFile) {
            g_uploadOk = true;
        } else {
            Serial.println("[WIFI] Failed to open temp upload file on SD_MMC");
            if (g_hooks.sdMutex) {
                xSemaphoreGive(g_hooks.sdMutex);
            }
            if (g_hooks.onUploadEnd) {
                g_hooks.onUploadEnd(false, "");
            }
        }
    } else if (upload.status == UPLOAD_FILE_WRITE) {
        if (g_uploadOk && g_uploadFile) {
            size_t written = g_uploadFile.write(upload.buf, upload.currentSize);
            if (written != upload.currentSize) {
                Serial.println("[WIFI] SD write short/failed during upload");
                g_uploadOk = false;
            }
        }
    } else if (upload.status == UPLOAD_FILE_END) {
        if (g_uploadFile) {
            g_uploadFile.close();
        }
        if (g_uploadOk) {
            if (SD_MMC.exists(g_targetPath)) {
                SD_MMC.remove(g_targetPath);
            }
            if (!SD_MMC.rename(TMP_UPLOAD_PATH, g_targetPath)) {
                Serial.println("[WIFI] Failed to rename uploaded file");
                SD_MMC.remove(TMP_UPLOAD_PATH);
                g_uploadOk = false;
            } else {
                Serial.printf("[WIFI] Upload complete (%u bytes): %s\n",
                              static_cast<unsigned>(upload.totalSize),
                              g_targetPath.c_str());
            }
        } else if (SD_MMC.exists(TMP_UPLOAD_PATH)) {
            SD_MMC.remove(TMP_UPLOAD_PATH);
        }

        if (g_hooks.sdMutex) {
            xSemaphoreGive(g_hooks.sdMutex);
        }
        if (g_hooks.onUploadEnd) {
            g_hooks.onUploadEnd(g_uploadOk, g_targetPath);
        }
    } else if (upload.status == UPLOAD_FILE_ABORTED) {
        if (g_uploadFile) {
            g_uploadFile.close();
        }
        if (SD_MMC.exists(TMP_UPLOAD_PATH)) {
            SD_MMC.remove(TMP_UPLOAD_PATH);
        }
        g_uploadOk = false;
        if (g_hooks.sdMutex) {
            xSemaphoreGive(g_hooks.sdMutex);
        }
        if (g_hooks.onUploadEnd) {
            g_hooks.onUploadEnd(false, "");
        }
        Serial.println("[WIFI] Upload aborted");
    }
}

void wifiTask(void* param) {
    (void)param;
    for (;;) {
        g_server.handleClient();
        vTaskDelay(pdMS_TO_TICKS(5));
    }
}

}  // namespace

void startWifiUploadService(const WifiUploadHooks& hooks) {
    g_hooks = hooks;

    bool connectedSta = false;
    if (strlen(WIFI_STA_SSID) > 0) {
        WiFi.mode(WIFI_STA);
        WiFi.begin(WIFI_STA_SSID, WIFI_STA_PASS);
        Serial.printf("[WIFI] Connecting to %s", WIFI_STA_SSID);
        uint32_t start = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - start) < WIFI_STA_CONNECT_TIMEOUT_MS) {
            vTaskDelay(pdMS_TO_TICKS(250));
            Serial.print(".");
        }
        Serial.println();
        if (WiFi.status() == WL_CONNECTED) {
            connectedSta = true;
            Serial.printf("[WIFI] Connected, IP: %s\n", WiFi.localIP().toString().c_str());
        } else {
            Serial.println("[WIFI] STA connection timed out; starting SoftAP");
        }
    }

    if (!connectedSta) {
        WiFi.mode(WIFI_AP);
        WiFi.softAP(WIFI_AP_SSID, WIFI_AP_PASS);
        Serial.printf("[WIFI] SoftAP '%s' started, IP: %s\n",
                      WIFI_AP_SSID,
                      WiFi.softAPIP().toString().c_str());
    }

    g_server.on("/", HTTP_GET, handleRoot);
    g_server.on("/status", HTTP_GET, handleStatus);
    g_server.on("/upload", HTTP_POST, handleUploadComplete, handleUploadData);
    g_server.begin();
    Serial.printf("[WIFI] HTTP upload server listening on port %u\n", WIFI_HTTP_PORT);

    xTaskCreatePinnedToCore(wifiTask,
                            "wifi_upload",
                            WIFI_TASK_STACK,
                            nullptr,
                            WIFI_TASK_PRIO,
                            nullptr,
                            READER_TASK_CORE);
}

#endif  // ENABLE_WIFI_UPLOAD
