#include "idle_clock.h"
#include <esp_heap_caps.h>
#include <math.h>

namespace {
constexpr int Size = 240, Header = 6;
constexpr int LargeW = 40, LargeH = 62, LargeColon = 14;
constexpr int SmallW = 12, SmallH = 18, SmallColon = 6;
constexpr int OfflineW = 86, OfflineH = 22;
constexpr int PetW = 60, PetH = 62;
constexpr int BackgroundPixels = Size*Size;
constexpr int LargePixels = (10*LargeW+LargeColon)*LargeH;
constexpr int SmallPixels = (10*SmallW+SmallColon)*SmallH;
constexpr int OfflinePixels = OfflineW*OfflineH;
constexpr size_t PayloadSize = Header+2*(BackgroundPixels+LargePixels+SmallPixels+OfflinePixels+10*PetW*PetH);
constexpr int CenterX = 120, CenterY = 103, Radius = 72;
constexpr uint16_t Background = 0x0041, Primary = 0xffbb, Secondary = 0x865f, Gold = 0xfe93, Mark = 0x4bf5;

struct Point { int x, y; };

class HandPosition {
public:
  explicit HandPosition(float angle) : s(sinf(angle)), c(cosf(angle)) {}
  Point at(float x, float y) const {
    return {int(lroundf(CenterX+x*c+y*s)), int(lroundf(CenterY+x*s-y*c))};
  }

private:
  float s, c;
};

void triangle(lgfx::LGFXBase &sprite, Point a, Point b, Point c, uint16_t color) {
  sprite.fillTriangle(a.x, a.y, b.x, b.y, c.x, c.y, color);
}

void quad(lgfx::LGFXBase &sprite, Point a, Point b, Point c, Point d, uint16_t color) {
  triangle(sprite, a, b, c, color);
  triangle(sprite, a, c, d, color);
}

void hand(lgfx::LGFXBase &sprite, float length, float angle, uint8_t style, bool hour) {
  const HandPosition pos(angle);
  const uint16_t color = hour ? Primary : Secondary;
  if (style == 1) {  // Mercedes
    quad(sprite, pos.at(-3,-5), pos.at(-3,length-7), pos.at(3,length-7), pos.at(3,-5), color);
    triangle(sprite, pos.at(-3,length-7), pos.at(0,length), pos.at(3,length-7), color);
    if (hour) {
      const Point middle = pos.at(0, length*0.68f);
      sprite.fillCircle(middle.x, middle.y, 9, color);
      sprite.fillCircle(middle.x, middle.y, 6, Background);
      for (int i = 0; i < 3; ++i) {
        const float ray = angle + i*2.0943951f;
        sprite.drawLine(middle.x, middle.y, middle.x+lroundf(7*sinf(ray)), middle.y-lroundf(7*cosf(ray)), color);
      }
    }
    return;
  }
  const float width = hour ? 8 : 6;
  const float start = length*(style == 0 ? 0.43f : 0.32f);
  const float shoulder = length*(style == 0 ? 0.71f : 0.80f);
  quad(sprite, pos.at(-3,-5), pos.at(-3,length*0.18f), pos.at(3,length*0.18f), pos.at(3,-5), color);
  quad(sprite, pos.at(-3,length*0.18f), pos.at(-width,start), pos.at(width,start), pos.at(3,length*0.18f), color);
  quad(sprite, pos.at(-width,start), pos.at(-width,shoulder), pos.at(width,shoulder), pos.at(width,start), color);
  triangle(sprite, pos.at(-width,shoulder), pos.at(0,length), pos.at(width,shoulder), color);
  const float inner = style == 0 ? 2.5f : 3.5f;
  quad(sprite, pos.at(0,length*0.86f), pos.at(-inner,length*0.66f), pos.at(0,length*0.49f),
       pos.at(inner,length*0.66f), style == 0 ? Background : Mark);
}

void drawGlyphs(LGFX_Sprite &sprite, const uint16_t *atlas, const char *text, int x, int y,
                int width, int height, int colon, bool transparent = false) {
  while (*text) {
    const int digit = *text == ':' ? 10 : *text-'0';
    ++text;
    const int advance = digit == 10 ? colon : width;
    const auto bitmap = atlas+digit*width*height;
    if (transparent) sprite.pushImage(x, y, advance, height, bitmap, uint16_t(0));
    else sprite.pushImage(x, y, advance, height, bitmap);
    x += advance;
  }
}

uint16_t pose(bool motion) {
  if (!motion) return 1200;
  const int step = (esp_timer_get_time()/140000) % 56;
  const bool left = step >= 28;
  const int half = step % 28;
  const int travel = constrain(half % 14-3, 0, 6);
  const int offset = 9*(6*(half/14)+travel);
  const int frame = (travel*4+3)/6;
  return left ? (174-offset)*10+frame+5 : (66+offset)*10+frame;
}
}  // namespace

bool IdleClock::beginUpload() {
  cancelUpload();
  uploadSize = PayloadSize;
  staging = static_cast<uint8_t *>(heap_caps_malloc(PayloadSize, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  return staging != nullptr;
}

bool IdleClock::beginGraph(size_t size, uint16_t minutes, uint8_t mode, bool main) {
  if (size < 33 || size > 12288 || (main ? minutes != 0 : !minutes || minutes > 1440) ||
      !mode || mode > 5) return false;
  cancelUpload();
  staging = static_cast<uint8_t *>(heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  uploadSize = size;
  uploadDelay = minutes;
  uploadKind = mode;
  uploadMain = main;
  return staging != nullptr;
}

void IdleClock::receive(WiFiClient &client) {
  const size_t size = min(uploadSize-uploaded, size_t(constrain(client.available(), 0, 8192)));
  if (!size) return;
  const int received = client.read(staging+uploaded, size);
  if (received <= 0) return;
  uploaded += received;
  if (uploaded != uploadSize) return;
  // PNG signature and IHDR dimensions for the fixed 240-by-240 canvas.
  static constexpr uint8_t graphHeader[] = {
    137,80,78,71,13,10,26,10,0,0,0,13,'I','H','D','R',0,0,0,240,0,0,0,240
  };
  const bool valid = uploadKind ? memcmp(staging, graphHeader, sizeof(graphHeader)) == 0 :
    staging[0] == 'I' && staging[1] == 'C' && staging[2] <= 1 &&
    staging[3] <= 1 && staging[4] <= 2 && staging[5] <= 3;
  if (valid) {
    if (uploadKind) {
      auto &graph = graphs[uploadMain];
      free(graph.art);
      graph = {staging, uploadSize, uploadKind};
      if (!uploadMain) graphDelay = uploadDelay;
    } else {
      free(artwork);
      artwork = staging;
    }
    staging = nullptr;
    redraw();
  }
  client.println(valid ? (uploadKind ? "OK GRAPH" : "OK CLOCK") : "ERR");
  client.stop();
  cancelUpload();
}

void IdleClock::cancelUpload() {
  free(staging);
  staging = nullptr;
  uploaded = 0;
  uploadKind = 0;
}

void IdleClock::disableGraph(bool main) {
  free(graphs[main].art);
  graphs[main] = {};
  if (!main) graphDelay = 0;
  redraw();
}

void IdleClock::disable() {
  placement = Idle;
  free(artwork);
  artwork = nullptr;
  epoch = 0;
  sprite.deleteSprite();
  redraw();
}

bool IdleClock::sync(time_t localEpoch, uint16_t delay, Placement mode) {
  if (!artwork || delay > 1440 || localEpoch < 1577836800 || localEpoch > 4102444800LL) return false;
  epoch = localEpoch;
  if (placement != mode) redraw();
  placement = mode;
  syncedAt = esp_timer_get_time();
  delayMinutes = delay;
  return true;
}

void IdleClock::drawOverlay(lgfx::LGFXBase &target, int x, int y) {
  const auto large = reinterpret_cast<const uint16_t *>(artwork+Header)+BackgroundPixels;
  const auto now = timeNow();
  tm wall{};
  gmtime_r(&now, &wall);
  if (analog()) {
    target.fillRectAlpha(16, 0, 208, 208, 148, TFT_BLACK);
    constexpr float turn = 6.2831853f;
    target.setTextDatum(middle_center);
    if (overlayLegend != 3) {
      for (int i = 0; i < 60; ++i) {
        const HandPosition pos(i*turn/60);
        const bool major = i%5 == 0;
        const Point outer = pos.at(0,90), inner = pos.at(0,major ? 81 : 87);
        target.drawLine(outer.x, outer.y, inner.x, inner.y, major ? Primary : 0x9d55);
        if (!major) continue;
        const int hour = i/5;
        if ((aperture() == 1 && hour == 3) || (aperture() == 3 && hour == 6)) continue;
        const Point label = pos.at(0,72);
        if (overlayLegend == 2 && hour == 0) {
          triangle(target, pos.at(-5,80), pos.at(5,80), pos.at(0,73), Primary);
        } else if ((overlayLegend == 0 && hour%3 == 0) || (overlayLegend == 1 && hour%2 == 0)) {
          target.setTextColor(Primary);
          target.drawNumber(hour ? hour : 12,label.x,label.y,2);
        }
      }
    }
    if (aperture()) {
      const Point date = aperture() == 1 ? Point{178,103} : aperture() == 2 ? Point{161,144} : Point{120,161};
      target.fillRoundRect(date.x-16,date.y-10,32,20,10,Secondary);
      target.fillRoundRect(date.x-13,date.y-7,26,14,7,TFT_BLACK);
      char day[3];
      snprintf(day,sizeof(day),"%02d",wall.tm_mday);
      target.setTextColor(Primary);
      target.drawString(day,date.x,date.y,2);
    }
    hand(target,49,((wall.tm_hour%12)+wall.tm_min/60.0f)*turn/12,artwork[4],true);
    hand(target,76,wall.tm_min*turn/60,artwork[4],false);
    if (artwork[3]) {
      const HandPosition pos(wall.tm_sec*turn/60);
      const Point tail = pos.at(0,-10), tip = pos.at(0,84);
      target.drawLine(tail.x,tail.y,tip.x,tip.y,Gold);
    }
    target.fillCircle(CenterX,CenterY,4,Primary);
    target.fillCircle(CenterX,CenterY,1,Background);
    return;
  }
  char text[9];
  snprintf(text, sizeof(text), "%02d:%02d:%02d", wall.tm_hour, wall.tm_min, wall.tm_sec);
  const bool backed = placement == Overlay;
  if (backed) target.fillRect(x-2,y-1,artwork[3] ? 116 : 91,33,Background);
  for (int i=0; i<(artwork[3] ? 8 : 5); ++i) {
    const int digit = text[i] == ':' ? 10 : text[i]-'0';
    const int w = digit == 10 ? LargeColon : LargeW;
    const int step = i<5 ? 2 : 4;
    const auto tile = large + digit*LargeW*LargeH;
    for (int dy=0; dy<LargeH/step; ++dy) {
      for (int dx=0; dx<w/step; ++dx) {
        const uint16_t color = tile[dy*step*w+dx*step];
        if (color!=Background) target.drawPixel(x+dx,y+dy+(i<5?0:15),color);
      }
    }
    x += w/step;
  }
}

bool IdleClock::ensureCanvas() {
  if (!sprite.getBuffer()) {
    sprite.setPsram(true);
    sprite.setColorDepth(16);
    // Uploaded uint16_t pixels are native RGB565; pushImage defaults to display byte order.
    sprite.setSwapBytes(true);
    if (!sprite.createSprite(Size, Size)) return false;
    redraw();
  }
  return true;
}

bool IdleClock::drawGraph(bool main, bool offline, bool motion, bool &updated) {
  updated = false;
  const auto &graph = graphs[main];
  if (!graph.art || !ensureCanvas()) return false;
  const bool withPet = graph.kind >= 4 && artwork;
  const uint16_t currentPose = withPet ? pose(motion) : 0;
  if (drewGraph && drewMainGraph == main && drawnTime == 0 && lastPose == currentPose && lastOffline == offline)
    return true;
  if (!sprite.drawPng(graph.art, graph.size, 0, 0)) return false;
  if (withPet) {
    const auto pets = reinterpret_cast<const uint16_t *>(artwork+Header) +
      BackgroundPixels + LargePixels + SmallPixels + OfflinePixels;
    sprite.pushImage(currentPose/10-PetW/2, (main ? 214 : 228)-PetH, PetW, PetH,
                     pets+(currentPose%10)*PetW*PetH, uint16_t(0xf81f));
  }
  if (offline) {
    sprite.setTextDatum(top_center);
    sprite.setTextColor(TFT_WHITE, TFT_BLACK);
    sprite.drawString("OFFLINE", 120, 3, 1);
  }
  sprite.pushSprite(0, 0);
  drewGraph = updated = true;
  drewMainGraph = main;
  drawnTime = 0;
  lastPose = currentPose;
  lastOffline = offline;
  return true;
}

bool IdleClock::draw(bool offline, bool motion, bool &updated) {
  updated = false;
  if (!available() || !ensureCanvas()) return false;
  const bool includeSeconds = artwork[3];
  const time_t now = timeNow();
  const time_t tick = includeSeconds ? now : now/60;
  const uint16_t currentPose = pose(motion);
  if (!drewGraph && tick == drawnTime && lastPose == currentPose && lastOffline == offline) return true;
  const bool isAnalog = analog();
  const uint8_t date = aperture();
  tm wall{};
  gmtime_r(&now, &wall);
  const auto layers = reinterpret_cast<const uint16_t *>(artwork+Header);
  const auto large = layers+BackgroundPixels;
  const auto small = large+LargePixels;
  const auto offlineArt = small+SmallPixels;
  const auto pets = offlineArt+OfflinePixels;
  sprite.pushImage(0, 0, Size, Size, layers);
  if (isAnalog) {
    if (date) {
      const Point position = date == 1 ? Point{167,103} : date == 2 ? Point{145,128} : Point{120,150};
      char label[3];
      snprintf(label, sizeof(label), "%02u", unsigned(wall.tm_mday));
      drawGlyphs(sprite, small, label, position.x-SmallW, position.y-9, SmallW, SmallH, SmallColon, true);
    }
    constexpr float turn = 6.2831853f;
    hand(sprite, Radius*0.52f, ((wall.tm_hour % 12)+wall.tm_min/60.0f)*turn/12, artwork[4], true);
    hand(sprite, Radius*0.85f, wall.tm_min*turn/60, artwork[4], false);
    if (includeSeconds) {
      const HandPosition position(wall.tm_sec*turn/60);
      const Point tail = position.at(0,-12), tip = position.at(0,Radius-5);
      sprite.drawLine(tail.x, tail.y, tip.x, tip.y, Gold);
    }
    sprite.fillCircle(CenterX, CenterY, 4, Primary);
    sprite.fillCircle(CenterX, CenterY, 2, Background);
  } else {
    constexpr int mainWidth = 4*LargeW+LargeColon;
    const int x = (Size-mainWidth-(includeSeconds ? 2*SmallW+SmallColon+6 : 0))/2;
    char label[6];
    snprintf(label, sizeof(label), "%02u:%02u", unsigned(wall.tm_hour), unsigned(wall.tm_min));
    drawGlyphs(sprite, large, label, x, 62, LargeW, LargeH, LargeColon);
    if (includeSeconds) {
      char seconds[4];
      snprintf(seconds, sizeof(seconds), ":%02u", unsigned(wall.tm_sec));
      drawGlyphs(sprite, small, seconds, x+mainWidth+6, 105, SmallW, SmallH, SmallColon);
    }
  }
  if (offline) sprite.pushImage((Size-OfflineW)/2, 6, OfflineW, OfflineH, offlineArt);
  const int frame = currentPose % 10;
  sprite.pushImage(currentPose/10-PetW/2, (isAnalog ? 222 : 217)-PetH, PetW, PetH,
                   pets+frame*PetW*PetH, uint16_t(0xf81f));
  sprite.pushSprite(0, 0);
  updated = true;
  drewGraph = false;
  drawnTime = tick;
  lastPose = currentPose;
  lastOffline = offline;
  return true;
}
