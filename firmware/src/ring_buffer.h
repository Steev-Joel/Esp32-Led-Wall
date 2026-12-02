#pragma once

#include <Arduino.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/portmacro.h>

// Single-producer (Core 0 SD reader) / single-consumer (Core 1 LED output) ring buffer.
// Slot data pointers remain stable between beginWriteSlot()/commitWriteSlot() and
// peekReadSlot()/releaseReadSlot() without holding the spinlock during I/O or RMT TX.
class FrameRingBuffer {
public:
    FrameRingBuffer() = default;
    ~FrameRingBuffer() { freeStorage(); }

    FrameRingBuffer(const FrameRingBuffer&) = delete;
    FrameRingBuffer& operator=(const FrameRingBuffer&) = delete;

    bool allocate(size_t frameBytes, size_t slotCount) {
        freeStorage();
        if (frameBytes == 0 || slotCount < 4) {
            return false;
        }

        const size_t totalBytes = frameBytes * slotCount;
        // Prefer PSRAM if available and buffer is large, otherwise standard 8-bit DMA/DRAM.
        if (psramFound() && totalBytes > 32768U) {
            storage_ = static_cast<uint8_t*>(ps_malloc(totalBytes));
        }
        if (!storage_) {
            storage_ = static_cast<uint8_t*>(heap_caps_malloc(totalBytes, MALLOC_CAP_8BIT));
        }
        if (!storage_) {
            return false;
        }

        frameBytes_ = frameBytes;
        capacity_   = slotCount;
        reset();
        return true;
    }

    void freeStorage() {
        portENTER_CRITICAL(&mux_);
        head_  = 0;
        tail_  = 0;
        count_ = 0;
        portEXIT_CRITICAL(&mux_);

        if (storage_) {
            free(storage_);
            storage_ = nullptr;
        }
        frameBytes_ = 0;
        capacity_   = 0;
    }

    void reset() {
        portENTER_CRITICAL(&mux_);
        head_  = 0;
        tail_  = 0;
        count_ = 0;
        portEXIT_CRITICAL(&mux_);
    }

    size_t capacity() const { return capacity_; }
    size_t frameBytes() const { return frameBytes_; }

    size_t count() const {
        portENTER_CRITICAL(&mux_);
        const size_t c = count_;
        portEXIT_CRITICAL(&mux_);
        return c;
    }

    bool isFull() const {
        portENTER_CRITICAL(&mux_);
        const bool full = (count_ >= capacity_);
        portEXIT_CRITICAL(&mux_);
        return full;
    }

    bool isEmpty() const {
        portENTER_CRITICAL(&mux_);
        const bool empty = (count_ == 0);
        portEXIT_CRITICAL(&mux_);
        return empty;
    }

    // Producer: returns writable slot pointer, or nullptr if ring buffer is full.
    uint8_t* beginWriteSlot() {
        portENTER_CRITICAL(&mux_);
        if (!storage_ || count_ >= capacity_) {
            portEXIT_CRITICAL(&mux_);
            return nullptr;
        }
        const size_t idx = head_;
        portEXIT_CRITICAL(&mux_);
        return storage_ + (idx * frameBytes_);
    }

    // Producer: publish the slot previously acquired via beginWriteSlot().
    void commitWriteSlot() {
        portENTER_CRITICAL(&mux_);
        if (count_ < capacity_) {
            head_ = (head_ + 1) % capacity_;
            count_++;
        }
        portEXIT_CRITICAL(&mux_);
    }

    // Consumer: returns readable slot pointer, or nullptr if ring buffer is empty.
    const uint8_t* peekReadSlot() const {
        portENTER_CRITICAL(&mux_);
        if (!storage_ || count_ == 0) {
            portEXIT_CRITICAL(&mux_);
            return nullptr;
        }
        const size_t idx = tail_;
        portEXIT_CRITICAL(&mux_);
        return storage_ + (idx * frameBytes_);
    }

    // Consumer: release the slot previously read via peekReadSlot().
    void releaseReadSlot() {
        portENTER_CRITICAL(&mux_);
        if (count_ > 0) {
            tail_ = (tail_ + 1) % capacity_;
            count_--;
        }
        portEXIT_CRITICAL(&mux_);
    }

private:
    uint8_t* storage_  = nullptr;
    size_t frameBytes_ = 0;
    size_t capacity_   = 0;
    size_t head_       = 0;
    size_t tail_       = 0;
    size_t count_      = 0;
    mutable portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
};
