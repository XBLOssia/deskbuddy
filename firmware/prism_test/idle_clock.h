#pragma once

#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <esp_timer.h>
#include <time.h>

class IdleClock {
public:
  explicit IdleClock(lgfx::LGFX_Device &display) : sprite(&display) {}
  bool uploading() const { return staging != nullptr; }
  bool beginUpload();
  void receive(WiFiClient &client);
  void cancelUpload();
  void disable();
  bool sync(time_t localEpoch, uint16_t delay);
  bool available() const { return artwork && epoch; }
  uint16_t minutes() const { return delayMinutes; }
  void redraw() { drawnTime = -1; }
  bool draw(bool offline, bool motion);
  time_t timeNow() const { return epoch ? epoch + (esp_timer_get_time() - syncedAt) / 1000000 : 0; }
  uint8_t drawnFrame() const { return lastPose % 10; }
  bool analog() const { return artwork && artwork[2]; }
  uint8_t aperture() const { return artwork ? artwork[5] : 0; }
  bool hasCanvas() { return sprite.getBuffer() != nullptr; }

private:
  LGFX_Sprite sprite;
  uint8_t *artwork = nullptr, *staging = nullptr;
  size_t uploaded = 0;
  time_t epoch = 0, drawnTime = -1;
  int64_t syncedAt = 0;
  uint16_t delayMinutes = 0, lastPose = 0;
  bool lastOffline = false;
};
