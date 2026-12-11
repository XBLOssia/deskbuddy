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
  bool beginGraph(size_t size, uint16_t minutes, uint8_t mode, bool main);
  void receive(WiFiClient &client);
  void cancelUpload();
  void disable();
  void disableGraph(bool main);
  enum Placement { Idle, Main, Overlay, TransparentOverlay };
  Placement placement = Idle;
  uint8_t overlayLegend = 0;
  bool sync(time_t localEpoch, uint16_t delay, Placement mode);
  time_t tick() const { return artwork && artwork[3] ? timeNow() : timeNow()/60; }
  void drawOverlay(lgfx::LGFXBase &target, int x, int y);
  bool available() const { return artwork && epoch; }
  uint16_t minutes() const { return delayMinutes; }
  void redraw() { drawnTime = -1; }
  bool draw(bool offline, bool motion, bool &updated);
  bool drawGraph(bool main, bool offline, bool motion, bool &updated);
  uint8_t graphMode(bool main = false) const { return graphs[main].kind; }
  uint16_t graphMinutes() const { return graphDelay; }
  time_t timeNow() const { return epoch ? epoch + (esp_timer_get_time() - syncedAt) / 1000000 : 0; }
  uint8_t drawnFrame() const { return lastPose % 10; }
  bool analog() const { return artwork && artwork[2]; }
  uint8_t aperture() const { return artwork ? artwork[5] : 0; }
  bool hasCanvas() { return sprite.getBuffer() != nullptr; }
  uint16_t pixel(int x, int y) { return sprite.readPixel(x, y); }

private:
  bool ensureCanvas();
  LGFX_Sprite sprite;
  uint8_t *artwork = nullptr, *staging = nullptr;
  struct Graph {
    uint8_t *art = nullptr;
    size_t size = 0;
    uint8_t kind = 0;
  };
  Graph graphs[2];
  size_t uploaded = 0, uploadSize = 0;
  uint16_t uploadDelay = 0, graphDelay = 0;
  uint8_t uploadKind = 0;
  time_t epoch = 0, drawnTime = -1;
  int64_t syncedAt = 0;
  uint16_t delayMinutes = 0, lastPose = 0;
  bool lastOffline = false, drewGraph = false, drewMainGraph = false, uploadMain = false;
};
