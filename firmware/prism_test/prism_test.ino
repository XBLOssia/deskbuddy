#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <Preferences.h>
#include <math.h>
#include "pet.h"
#include "prism_update.h"
#include "local_countdown.h"
#include "idle_clock.h"

// Display configuration adapted from joebentham/desk-buddy (MIT).
class PrismDisplay : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789 panel;
  lgfx::Bus_SPI bus;
public:
  PrismDisplay() {
    auto b = bus.config();
    b.spi_host = SPI2_HOST; b.spi_mode = 0; b.freq_write = 80000000;
    b.pin_sclk = 40; b.pin_mosi = 41; b.pin_miso = -1; b.pin_dc = 38;
    b.dma_channel = SPI_DMA_CH_AUTO; bus.config(b); panel.setBus(&bus);
    auto p = panel.config();
    p.pin_cs = 39; p.pin_rst = 42; p.pin_busy = -1;
    p.panel_width = 240; p.panel_height = 240;
    p.memory_width = 240; p.memory_height = 320;
    p.invert = true; p.readable = false; panel.config(p); setPanel(&panel);
  }
};
PrismDisplay display;
LGFX_Sprite usageSprite(&display);
LGFX_Sprite statusSprite(&display);
IdleClock idleClock(display);
bool clockShown = false, clockOffline = false;
bool graphShown = false, graphOffline = false, defaultGraphShown = false;
time_t overlayTick = -1;
Preferences prefs;
String command;
WiFiServer server(4210);
WiFiClient client;
String incoming, state = "OFFLINE";
String phase = "N";
unsigned long seconds = 0;
int fraction = 0;
unsigned int pendingAlerts = 0;
unsigned int parkedReplies = 0;
uint8_t queuedJobs = 0, drawnQueuedJobs = 0;
unsigned long clientStarted = 0, lastMessage = 0;
bool networkTrial = false;
unsigned long trialStarted = 0;
String trialConfig;
constexpr uint8_t BACKLIGHT_PIN = 20;
constexpr uint8_t BACKLIGHT_PWM_BITS = 12;
constexpr uint32_t BACKLIGHT_PWM_MAX = (1U << BACKLIGHT_PWM_BITS) - 1;
bool brightnessReady = false;
uint8_t brightness = 100;
uint8_t actualBrightness = 100;
uint8_t drivenBrightness = 255;
bool alertPulses = false;
uint8_t briefPulses = 0;
// Timer mode is latched with the run so an unplugged desktop cannot extend a brief alert.
uint8_t timerEffect = 0;
constexpr uint32_t briefMs = 2400;
unsigned long pulseStarted = 0, lastPulseUpdate = 0;
uint16_t idleSleepMinutes = 0;
uint8_t loadFlags = 0;
uint8_t drawnLoadFlags = 0;
constexpr uint8_t CPU_BUSY = 1, CORE_BUSY = 2, GPU_BUSY = 4;
uint32_t idleSince = 0;
bool idleSleepLatched = false;
constexpr uint16_t MAX_IDLE_SLEEP_MINUTES = 1440;
bool scheduledBrightness = false, manualOverride = false;
uint8_t scheduledLevel = 100;
String scheduledSlot;
bool symbolView = false;
bool robotPet = false;
// V13 service choices are transient. Only SYMBOLS changes the saved default.
uint8_t serviceFlags = 0;
bool useRobot() {
  return (serviceFlags & 48) ? bool(serviceFlags & 16) : robotPet;
}
bool usageAnimation = false;
uint32_t usageStarted = 0;
uint8_t usageFrame = USAGE_FRAME_COUNT - 1;
uint8_t drawnUsageArt = UINT8_MAX;
bool statusLoop = false;
uint32_t statusLoopStarted = 0;
uint8_t drawnStatusFrame = UINT8_MAX;
LocalCountdown countdown;
uint32_t drawnCountdownSecond = UINT32_MAX;
const char *drawnLowArtwork = nullptr;
const char *drawnConnectionIcon = "NONE";

constexpr uint32_t brightnessDuty(uint8_t percent) {
  uint32_t duty = (uint32_t(percent) * percent * BACKLIGHT_PWM_MAX + 5000) / 10000;
  return percent && !duty ? 1 : duty;
}
static_assert(brightnessDuty(0) == 0 && brightnessDuty(1) > 0 &&
              brightnessDuty(25) < brightnessDuty(50) && brightnessDuty(50) < brightnessDuty(75) &&
              brightnessDuty(100) == BACKLIGHT_PWM_MAX, "Invalid backlight mapping");

constexpr bool idleSleepDue(uint32_t now, uint32_t since, uint16_t minutes) {
  return minutes && uint32_t(now - since) >= uint32_t(minutes) * 60000U;
}
static_assert(!idleSleepDue(59999, 0, 1) && idleSleepDue(60000, 0, 1) &&
              !idleSleepDue(60000, 0, 0) && idleSleepDue(59999, UINT32_MAX, 1),
              "Invalid idle sleep timing");

bool quietIdle(bool graph = false) {
  return !countdown.installed() && state == "IDLE" && pendingAlerts == parkedReplies &&
         (graph || !loadFlags) && !queuedJobs;
}

bool isIdleSleeping(uint32_t now) {
  return quietIdle() && idleSleepMinutes &&
         (idleSleepLatched || idleSleepDue(now, idleSince, idleSleepMinutes));
}

bool ordinaryClockState() {
  return !showLocalCompletion() && (state == "IDLE" || state == "CODEX WORKING" || state == "CLAUDE WORKING" ||
    state == "WORKING TEST" || state == "TIMER RUNNING" || state == "COMFYUI WORKING" ||
    state == "COMFYUI QUEUED" || isLowWorking(state) || isLowIdle(state));
}

bool showOverlay() {
  return symbolView && idleClock.available() && idleClock.placement >= IdleClock::Overlay && ordinaryClockState();
}

bool showIdleClock(uint32_t now) {
  if (!idleClock.available() || isIdleSleeping(now)) return false;
  if (idleClock.placement == IdleClock::Main && ordinaryClockState()) return true;
  if (state == "OFFLINE" && clockOffline && !showLocalCompletion()) return true;
  return !idleSleepMinutes && quietIdle() && idleSleepDue(now, idleSince, idleClock.minutes());
}

bool showIdleGraph(uint32_t now) {
  return idleClock.graphMode() && !idleSleepMinutes && !countdown.installed() &&
    ((state == "OFFLINE" && graphOffline && !defaultGraphShown) ||
     (quietIdle(true) && idleSleepDue(now, idleSince, idleClock.graphMinutes())));
}

bool showDefaultGraph(uint32_t now) {
  if (!idleClock.graphMode(true) || isIdleSleeping(now) || showLocalCompletion()) return false;
  // A local timer alert clears the drawn frame. While a countdown is
  // installed only the default graph can be active, even after the alert.
  if (state == "OFFLINE") return graphOffline && (defaultGraphShown || countdown.installed());
  return ordinaryClockState() && !showIdleClock(now);
}

void restartIdleTimer(uint32_t now) {
  idleSince = now;
  idleSleepLatched = false;
}

bool isNameState(const String &value) {
  return value == "NAME TEST" || value == "NAME ALERT";
}

bool isAttentionState(const String &value) {
  return value == "INPUT TEST" || value == "INPUT NEEDED" ||
         value == "CALENDAR TEST" || value == "CALENDAR EVENT";
}

bool isUsageExhausted(const String &value) {
  return value == "CODEX OUT OF USAGE" || value == "USAGE OUT TEST" ||
         value == "WORKING / USAGE OUT" || value == "WORKING / OUT TEST";
}

bool isUsageRecovery(const String &value) {
  return value == "USAGE RESTORED" || value == "RECOVERY TEST";
}

bool isLowWorking(const String &value) {
  return value == "WORKING / USAGE LOW" || value == "WORKING / LOW TEST";
}

bool isLowIdle(const String &value) {
  return value == "CODEX NEAR LIMIT" || value == "USAGE LOW TEST";
}

bool isUsageState(const String &value) {
  return isUsageExhausted(value) || isUsageRecovery(value) || isLowIdle(value) || isLowWorking(value);
}

bool isConnectionState(const String &value) {
  return value == "NO INTERNET" || value == "CODEX OFFLINE" || value == "SERVICE OFFLINE" ||
         value == "COMFYUI OFFLINE" || value == "LM STUDIO OFFLINE" || value == "OFFLINE";
}

bool showLocalCompletion() {
  return countdown.finished() && timerEffect != 5 &&
         ((timerEffect != 3 && timerEffect != 4) || millis() - countdown.finishedAt() < briefMs) &&
         !isNameState(state) &&
         state != "CALENDAR TEST" && state != "CALENDAR EVENT";
}

String displayedState() {
  if (showLocalCompletion()) return "TIMER DONE";
  // Desktop heartbeats can stop before the deadline. Retain the completed
  // run for reconciliation, but retire its stale activity label.
  if (countdown.finished() && state == "TIMER RUNNING") return "IDLE";
  if (countdown.installed() && !countdown.finished() && state == "OFFLINE") return "TIMER RUNNING";
  return state;
}

unsigned int displayedPending() {
  return min(100u, pendingAlerts + (showLocalCompletion() && state != "TIMER DONE" ? 1u : 0u));
}

bool writeBacklight(uint8_t percent) {
  if (!brightnessReady || percent > 100) return false;
  if (drivenBrightness == percent) return true;
  // Approximate perceptual brightness with a gamma-2 curve. Preserve true off
  // and full scale, and retain a nonzero PWM step for any nonzero setting.
  if (!ledcWrite(BACKLIGHT_PIN, brightnessDuty(percent))) return false;
  drivenBrightness = percent;
  return true;
}

bool setBrightness(uint8_t percent) {
  if (actualBrightness == percent && drivenBrightness <= 100) return true;
  if (!writeBacklight(isIdleSleeping(millis()) ? 0 : percent)) return false;
  actualBrightness = percent;
  return true;
}

void updateDisplayBrightness(unsigned long now) {
  if (isIdleSleeping(now)) {
    idleSleepLatched = true;
    writeBacklight(0);
    return;
  }
  bool localAlert = showLocalCompletion();
  if (actualBrightness == 0 || !(localAlert ? countdown.pulses() : alertPulses && state != "OFFLINE")) {
    writeBacklight(actualBrightness);
    return;
  }
  if (now - lastPulseUpdate < 20) return;
  lastPulseUpdate = now;
  unsigned long elapsed = now - (localAlert ? countdown.finishedAt() : pulseStarted);
  unsigned long period = 4000;
  float depth = .28f;
  if (localAlert ? timerEffect == 3 : briefPulses) {
    if (elapsed >= briefMs) {
      writeBacklight(actualBrightness);
      return;
    }
    period = briefMs / 2;
    depth = .44f;
  } else if (isNameState(state)) {
    // Two smooth dips, then a steady interval.
    elapsed %= 2400;
    if (elapsed >= 1400) {
      writeBacklight(actualBrightness);
      return;
    }
    period = 700;
    depth = .44f;
  }
  float dip = (1.0f - cosf(6.2831853f * (elapsed % period) / period)) * .5f;
  uint8_t target = lroundf(actualBrightness * (1.0f - depth * dip));
  writeBacklight(target ? target : 1);
}

bool validSlot(const String& slot) {
  if (!slot.length() || slot.length() > 32) return false;
  for (unsigned i = 0; i < slot.length(); i++) {
    char c = slot[i];
    if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
          (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
  }
  return true;
}

bool saveSchedule(bool active, const String& slot, uint8_t level, bool overridden) {
  String saved = active ? slot + "," + String(level) + "," + (overridden ? "1" : "0") : "manual";
  return prefs.getString("sched", "manual") == saved || prefs.putString("sched", saved) > 0;
}

void loadSchedule() {
  String saved = prefs.getString("sched", "manual");
  if (saved == "manual") return;
  int a = saved.indexOf(','), b = saved.indexOf(',', a + 1);
  if (a < 1 || b <= a + 1 || saved.indexOf(',', b + 1) >= 0) return;
  String slot = saved.substring(0, a), level = saved.substring(a + 1, b), overridden = saved.substring(b + 1);
  if (!validSlot(slot) || !level.length() || level.length() > 3 || (overridden != "0" && overridden != "1")) return;
  for (unsigned i = 0; i < level.length(); i++) if (!isDigit(level[i])) return;
  if (level.toInt() > 100) return;
  scheduledBrightness = true; scheduledSlot = slot; scheduledLevel = level.toInt(); manualOverride = overridden == "1";
}

bool setScheduledBrightness(const String& level, const String& slot) {
  if (level == "M" && slot == "manual") {
    if (!saveSchedule(false, "", 0, false)) return false;
    scheduledBrightness = false; manualOverride = false; scheduledSlot = "";
    return setBrightness(brightness);
  }
  if (!validSlot(slot) || !level.length() || level.length() > 3) return false;
  for (unsigned i = 0; i < level.length(); i++) if (!isDigit(level[i])) return false;
  if (level.toInt() > 100) return false;
  uint8_t target = level.toInt();
  bool overridden = scheduledBrightness && scheduledSlot == slot && manualOverride;
  if (!saveSchedule(true, slot, target, overridden)) return false;
  scheduledBrightness = true; scheduledSlot = slot; scheduledLevel = target; manualOverride = overridden;
  return overridden || setBrightness(target);
}

bool configureAddress(const String& config) {
  if (config == "dhcp") {
    IPAddress zero(0, 0, 0, 0);
    return WiFi.config(zero, zero, zero, zero);
  }
  int a = config.indexOf(','), b = config.indexOf(',', a + 1), c = config.indexOf(',', b + 1);
  if (a < 1 || b <= a + 1 || c <= b + 1 || config.indexOf(',', c + 1) >= 0) return false;
  IPAddress ip, gateway, mask, dns;
  if (!ip.fromString(config.substring(0, a)) || !gateway.fromString(config.substring(a + 1, b)) ||
      !mask.fromString(config.substring(b + 1, c)) || !dns.fromString(config.substring(c + 1))) return false;
  if (ip == IPAddress(0, 0, 0, 0) || gateway == IPAddress(0, 0, 0, 0) ||
      mask == IPAddress(0, 0, 0, 0) || dns == IPAddress(0, 0, 0, 0)) return false;
  return WiFi.config(ip, gateway, mask, dns);
}

bool connectWithConfig(const String& config) {
  String ssid = prefs.getString("ssid", "");
  if (!ssid.length()) return false;
  WiFi.disconnect();
  if (!configureAddress(config)) return false;
  WiFi.begin(ssid.c_str(), prefs.getString("pass", "").c_str());
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) delay(100);
  return WiFi.status() == WL_CONNECTED;
}

bool restoreNetwork() {
  networkTrial = false;
  return connectWithConfig(prefs.getString("netcfg", "dhcp"));
}

void startNetworkTrial(const String& config) {
  if (networkTrial) { Serial.println("ERR network trial already active"); return; }
  if (!prefs.getString("ssid", "").length()) { Serial.println("ERR set Wi-Fi first"); return; }
  if (!connectWithConfig(config)) {
    bool restored = restoreNetwork();
    Serial.println(restored ? "ERR trial failed; previous network reconnected" : "ERR trial failed; previous settings retained but reconnect failed");
    return;
  }
  trialConfig = config;
  networkTrial = true;
  trialStarted = millis();
  Serial.println("OK " + WiFi.localIP().toString());
}

void drawFooter() {
  const String shown = displayedState();
  const unsigned int count = displayedPending();
  const uint32_t now = millis();
  const bool local = countdown.installed();
  const String shownPhase = local ? (countdown.finished() ? "F" : "RD") : phase;
  const unsigned long shownSeconds = local ? countdown.seconds(now) : seconds;
  const int shownFraction = local ? countdown.fraction(now) : fraction;
  drawnCountdownSecond = local ? shownSeconds : UINT32_MAX;
  bool attentionColor = isAttentionState(shown) || isNameState(shown) || isConnectionState(shown) ||
                        (isUsageState(shown) && !isUsageRecovery(shown));
  uint16_t color = attentionColor ? TFT_ORANGE : TFT_CYAN;
  display.fillRect(0, 208, 240, 32, TFT_BLACK);
  display.setTextColor(color, TFT_BLACK);
  if (count) {
    display.setTextDatum(middle_left);
    display.drawString(shown, 16, 215, 1);
    display.setTextDatum(middle_right);
    display.setTextColor(TFT_WHITE, TFT_BLACK);
    String badge = count >= 100 ? "99+ ALERTS" : count == 1 ? "1 ALERT" : String(count) + " ALERTS";
    display.drawString(badge, 224, 215, 2);
  } else {
    display.setTextDatum(middle_center);
    bool large = isUsageState(shown) || isConnectionState(shown);
    display.drawString(shown, 120, large ? 215 : 213, large ? 2 : 1);
  }
  if (shownPhase != "N" && shown != "OFFLINE") {
    char clock[32];
    unsigned long h = shownSeconds / 3600, m = (shownSeconds / 60) % 60, s = shownSeconds % 60;
    if (h) snprintf(clock, sizeof(clock), "%lu:%02lu:%02lu", h, m, s);
    else snprintf(clock, sizeof(clock), "%02lu:%02lu", m, s);
    String text = (shownPhase.startsWith("P") ? "PAUSED " : shownPhase == "F" ? "DONE " : "") + String(clock);
    display.setTextDatum(middle_center);
    display.setTextColor(color, TFT_BLACK);
    display.drawString(text, 120, count ? 229 : 225, 2);
    display.fillRect(20, 237, 200, 3, TFT_DARKGREY);
    display.fillRect(20, 237, shownFraction / 5, 3, color);
  }
}

void drawReplyBadge(lgfx::LGFXBase &target, int x = 212) {
  if (!parkedReplies) return;
  const uint16_t green = target.color565(80, 225, 113);
  const uint16_t ink = target.color565(16, 37, 26);
  target.fillRect(x, 6, 24, 18, ink);
  target.fillRect(x+2, 8, 20, 14, green);
  for (int dy = 0; dy < 2; ++dy) {
    target.drawLine(x+2, 9+dy, x+12, 16+dy, ink);
    target.drawLine(x+12, 16+dy, x+21, 9+dy, ink);
  }
}

void drawServiceBadge(lgfx::LGFXBase &target) {
  const uint8_t mask = serviceFlags & 15;
  if (!mask) return;
  const char *name = mask & 1 ? "NET" : mask & 2 ? "CX" : mask & 4 ? "CUI" : "LM";
  const int x = queuedJobs ? 63 : 4;
  target.fillRoundRect(x, 4, 43, 24, 5, 0x4143);
  target.setTextDatum(middle_center);
  target.setTextColor(TFT_ORANGE, 0x4143);
  target.drawString(name, x+19, 16, 2);
  if (mask & (mask-1)) target.drawString("+", x+37, 16, 1);
}

void drawQueuedJobs(lgfx::LGFXBase &target) {
  drawServiceBadge(target);
  drawnQueuedJobs = 0;
  if (!queuedJobs) return;
  target.fillRect(4, 4, 55, 26, TFT_BLACK);
  target.drawRect(4, 4, 55, 26, TFT_CYAN);
  target.setTextDatum(middle_center);
  target.setTextColor(TFT_CYAN, TFT_BLACK);
  String label = "Q " + (queuedJobs >= 100 ? String("99+") : String(queuedJobs));
  if (target.drawString(label, 31, 17, 2) > 0) drawnQueuedJobs = queuedJobs;
}

bool drawLoadBadge(lgfx::LGFXBase &target, int x, const char *text) {
  target.drawFastHLine(x, 191, 50, TFT_ORANGE);
  target.drawFastHLine(x, 198, 50, TFT_ORANGE);
  target.fillRect(x + 3, 185, 44, 21, TFT_BLACK);
  target.drawRect(x + 3, 185, 44, 21, TFT_ORANGE);
  target.setTextDatum(middle_center);
  target.setTextColor(TFT_ORANGE, TFT_BLACK);
  return target.drawString(text, x + 25, 195, 2) > 0;
}

void drawLoadBadges(lgfx::LGFXBase &target) {
  drawnLoadFlags = 0;
  if (loadFlags & CPU_BUSY) {
    if (drawLoadBadge(target, 4, "CPU")) drawnLoadFlags |= CPU_BUSY;
  } else if ((loadFlags & CORE_BUSY) && drawLoadBadge(target, 4, "CPU 1")) {
    drawnLoadFlags |= CORE_BUSY;
  }
  if ((loadFlags & GPU_BUSY) && drawLoadBadge(target, 186, "GPU")) drawnLoadFlags |= GPU_BUSY;
}

uint8_t usageArtworkFrame() {
  return isUsageRecovery(state) ? USAGE_FRAME_COUNT - 1 - usageFrame : usageFrame;
}

// Match the original desktop vector character without storing another set
// of full-size portraits in each OTA slot. Reserve rows 208–239 for text.
void drawRobot(lgfx::LGFXBase &target, StatusRole role, int dy, bool low, int sign) {
  const uint16_t ink = target.color565(16, 26, 36);
  const uint16_t amber = target.color565(255, 203, 140);
  const uint16_t tint = low ? target.color565(255, 94, 94) :
    role == WORKING_ART ? target.color565(172, 207, 255) :
    role == NAME_ART ? target.color565(229, 180, 227) :
    role == ATTENTION_ART || sign >= 0 ? amber : target.color565(156, 226, 192);
  target.drawCircle(120, 117, 84, target.color565(38, 66, 73));
  target.fillEllipse(120, 197, 59, 7, target.color565(9, 21, 28));
  for (int i = 0; i <= 25; ++i) {
    target.fillCircle(79 - i/2, 160 + dy + i, 5, tint);
    target.fillCircle(161 + i/2, 160 + dy + i, 5, tint);
  }
  target.fillRoundRect(59, 68 + dy, 123, 112, 21, tint);
  target.fillRect(118, 48 + dy, 5, 22, tint);
  target.fillCircle(120, 43 + dy, 7, tint);
  target.fillRoundRect(77, 91 + dy, 87, 63, 12, ink);
  for (int x : {100, 140}) {
    if (role == DONE_ART) {
      target.drawLine(x - 7, 119 + dy, x, 114 + dy, tint);
      target.drawLine(x, 114 + dy, x + 7, 119 + dy, tint);
    } else target.fillEllipse(x, 117 + dy, 4, 7, tint);
  }
  if (role == ATTENTION_ART || role == NAME_ART) target.drawCircle(120, 139 + dy, 4, tint);
  else for (int x = -13; x <= 13; ++x) target.fillRect(120 + x, 141 + dy - x*x/26, 1, 2, tint);
  if (role == ATTENTION_ART || role == NAME_ART || role == WORKING_ART) {
    target.fillCircle(197, 53, 22, tint);
    target.setTextDatum(middle_center);
    target.setTextColor(ink, tint);
    target.drawString(role == WORKING_ART ? "..." : role == NAME_ART ? "?" : "!", 197, 53, 2);
  }
  if (sign >= 0) {
    const int y = 48 + sign * 18;
    target.fillRect(66, y, 109, 31, ink);
    target.drawRect(66, y, 109, 31, amber);
    target.setTextDatum(middle_center);
    target.setTextColor(amber, ink);
    target.drawString("CLOSED", 120, y+15, 2);
  }
}

void drawUsageFrame() {
  const bool working = state == "WORKING / USAGE OUT" || state == "WORKING / OUT TEST";
  const uint8_t art = isUsageRecovery(state) ? 0 : working ? 2 : 1;
  const uint8_t frame = usageArtworkFrame();
  drawnUsageArt = UINT8_MAX;
  if (symbolView) {
    const ArtworkFrame &image = usage_symbols[useRobot()][art][frame];
    if (display.drawPng(image.data, image.size, 16, 0, 0, 0, 0, 0, 4)) drawnUsageArt = art;
    return;
  }
  if (useRobot()) {
    const int step = isUsageRecovery(state) && !frame ? -1 : frame * 5 / (USAGE_FRAME_COUNT - 1);
    if (statusSprite.getBuffer() || statusSprite.createSprite(240, 208)) {
      statusSprite.fillSprite(TFT_BLACK);
      drawRobot(statusSprite, IDLE_ART, 0, false, step);
      statusSprite.pushSprite(0, 0);
    } else {
      display.fillRect(0, 0, 240, 208, TFT_BLACK);
      drawRobot(display, IDLE_ART, 0, false, step);
    }
    drawnUsageArt = art;
    return;
  }
  const ArtworkFrame &pot = usage_pots[art];
  const UsageLayer &motion = usage_layers[frame];
  if (usageSprite.getBuffer() || usageSprite.createSprite(192, 208)) {
    const bool base = usageSprite.drawJpg(pot.data, pot.size, 0, 0);
    const bool layer = !motion.data || usageSprite.drawPng(motion.data, motion.size, motion.x, motion.y);
    if (base && layer) {
      usageSprite.pushSprite(24, 0);
      drawnUsageArt = art;
      return;
    }
  }
  const bool base = display.drawJpg(pot.data, pot.size, 24, 0);
  const bool layer = !motion.data || display.drawPng(motion.data, motion.size, 24 + motion.x, motion.y);
  if (base && layer) drawnUsageArt = art;
}

StatusRole statusRole(const String &shown) {
  if (shown == "WORKING TEST" || shown == "CODEX WORKING" || shown == "CLAUDE WORKING" ||
      shown == "TIMER RUNNING" || isLowWorking(shown))
    return WORKING_ART;
  if (shown == "COMFYUI WORKING" || shown == "COMFYUI QUEUED") return WORKING_ART;
  if (isAttentionState(shown)) return ATTENTION_ART;
  if (isNameState(shown)) return NAME_ART;
  if (shown == "TIMER DONE" || shown == "REPLY TEST" || shown == "CODEX READY" || shown == "CLAUDE READY") return DONE_ART;
  return IDLE_ART;
}

uint8_t statusArtworkFrame(StatusRole role, uint32_t now) {
  const StatusLoop &motion = status_loops[role];
  const uint16_t cycle = motion.rest + (symbolView ? SYMBOL_MOTION_FRAMES * SYMBOL_POSE_MS : motion.alternate);
  const uint16_t phase = (now - statusLoopStarted) % cycle;
  if (phase < motion.rest) return 0;
  return symbolView ? 1 + (phase - motion.rest) / SYMBOL_POSE_MS : 1;
}

bool drawStatusArtwork(lgfx::LGFXBase &target, const String &shown, StatusRole role, uint8_t frame) {
  const bool low = isLowIdle(shown) || isLowWorking(shown);
  const bool working = role == WORKING_ART;
  if (symbolView) {
    const uint8_t row = low ? LOW_SYMBOL_MOTION + working : uint8_t(role);
    const ArtworkFrame &tile = symbol_tiles[useRobot()][row][frame];
    if (!target.drawPng(tile.data, tile.size, 16, 0, 0, 0, 0, 0, 4)) return false;
    if (low) drawnLowArtwork = working ? "SYMBOL WORKING" : "SYMBOL IDLE";
  } else if (useRobot()) {
    drawRobot(target, role, frame ? status_loops[role].y : 0, low, -1);
    if (low) drawnLowArtwork = working ? "CHARACTER WORKING" : "CHARACTER IDLE";
  } else {
    const int dx = frame ? status_loops[role].x : 0;
    const int dy = frame ? status_loops[role].y : 0;
    const ArtworkFrame &portrait = status_portraits[role];
    if (!target.drawJpg(portrait.data, portrait.size, 24 + dx, dy)) return false;
    if (low) {
      const bool red = working ?
        target.drawPng(pet_low_working, sizeof(pet_low_working), 24 + dx + pet_low_working_x, dy + pet_low_working_y) :
        target.drawPng(pet_low_idle, sizeof(pet_low_idle), 24 + dx + pet_low_idle_x, dy + pet_low_idle_y);
      if (!red) return false;
      drawnLowArtwork = working ? "CHARACTER WORKING" : "CHARACTER IDLE";
    }
  }
  return true;
}

bool drawStatusLoop(const String &shown, StatusRole role, uint8_t frame) {
  statusSprite.fillSprite(TFT_BLACK);
  if (!drawStatusArtwork(statusSprite, shown, role, frame)) return false;
  if (showOverlay()) {
    idleClock.drawOverlay(statusSprite, 17, (queuedJobs || (serviceFlags & 15)) ? 34 : 19);
    overlayTick = idleClock.tick();
  }
  drawReplyBadge(statusSprite);
  drawQueuedJobs(statusSprite);
  drawLoadBadges(statusSprite);
  statusSprite.pushSprite(0, 0);
  drawnStatusFrame = frame;
  return true;
}

void drawPet() {
  overlayTick = -1;
  clockShown = false;
  graphShown = false;
  defaultGraphShown = false;
  idleClock.redraw();
  const String shown = displayedState();
  drawnLowArtwork = nullptr;
  drawnUsageArt = UINT8_MAX;
  drawnStatusFrame = UINT8_MAX;
  drawnConnectionIcon = "NONE";
  display.setRotation(4 + (prefs.getUChar("rotation", 2) % 4));
  display.fillScreen(TFT_BLACK);
  if (isConnectionState(shown)) {
    if (shown == "NO INTERNET" || shown == "OFFLINE") {
      if (display.drawPng(connection_network, sizeof(connection_network), 16, 0)) drawnConnectionIcon = "NETWORK";
    } else if (shown == "COMFYUI OFFLINE" || shown == "LM STUDIO OFFLINE") {
      bool nodes = shown == "COMFYUI OFFLINE";
      drawnConnectionIcon = nodes ? "COMFYUI" : "STUDIO";
      for (int i = -4; i <= 4; ++i) {
        if (nodes) {
          display.drawLine(70, 58+i, 170, 58+i, TFT_WHITE);
          display.drawLine(70+i, 58, 120+i, 150, TFT_WHITE);
          display.drawLine(170+i, 58, 120+i, 150, TFT_WHITE);
        } else {
          for (int y = 40+i; y < 135; y += 35) {
            display.drawLine(56, y+26, 120, y+52, TFT_WHITE);
            display.drawLine(184, y+26, 120, y+52, TFT_WHITE);
          }
          display.drawLine(56, 66+i, 120, 40+i, TFT_WHITE);
          display.drawLine(184, 66+i, 120, 40+i, TFT_WHITE);
        }
      }
      if (nodes) {
        display.fillCircle(70,58,16,TFT_WHITE);
        display.fillCircle(170,58,16,TFT_WHITE);
        display.fillCircle(120,150,16,TFT_WHITE);
      }
      for (int i = -15; i <= 15; ++i) display.drawLine(68+i,46,172+i,162,TFT_BLACK);
      for (int i = -7; i <= 7; ++i) display.drawLine(68+i,46,172+i,162,TFT_ORANGE);
    } else {
      if (display.drawPng(connection_service, sizeof(connection_service), 16, 0)) drawnConnectionIcon = "SERVICE";
    }
  } else if (isUsageExhausted(shown) || isUsageRecovery(shown)) {
    drawUsageFrame();
  } else {
    const StatusRole role = statusRole(shown);
    if ((statusSprite.getBuffer() || ((symbolView || statusLoop || showOverlay()) && statusSprite.createSprite(240, 208))) &&
        drawStatusLoop(shown, role, statusLoop ? statusArtworkFrame(role, millis()) : 0)) {
      drawFooter();
      return;
    }
    if (drawStatusArtwork(display, shown, role, 0)) drawnStatusFrame = 0;
    if (showOverlay()) {
      idleClock.drawOverlay(display, 17, (queuedJobs || (serviceFlags & 15)) ? 34 : 19);
      overlayTick = idleClock.tick();
    }
  }
  drawReplyBadge(display);
  drawQueuedJobs(display);
  drawLoadBadges(display);
  drawFooter();
}

bool digitsOnly(const String& value) {
  if (!value.length() || value.length() > 7) return false;
  for (unsigned i = 0; i < value.length(); i++) if (!isDigit(value[i])) return false;
  return true;
}

bool countdownMilliseconds(const String &value, uint32_t &out) {
  if (!value.length() || value.length() > 8) return false;
  uint32_t result = 0;
  for (unsigned i = 0; i < value.length(); ++i) {
    char c = value[i];
    if (c < '0' || c > '9') return false;
    result = result * 10 + c - '0';
  }
  if (result > MAX_COUNTDOWN_MS) return false;
  out = result;
  return true;
}

uint64_t countdownIdentity(const String &value) {
  if (value.length() != 16) return 0;
  uint64_t result = 0;
  for (unsigned i = 0; i < value.length(); ++i) {
    char c = value[i];
    if (c >= '0' && c <= '9') result = (result << 4) | (c - '0');
    else if (c >= 'a' && c <= 'f') result = (result << 4) | (c - 'a' + 10);
    else return 0;
  }
  return result;
}

void handleCommand(const String& line) {
  if (handlePrismUpdateUsb(line, prefs)) return;
  if (line.startsWith("W\t")) {
    int tab = line.indexOf('\t', 2);
    if (tab < 0) { Serial.println("ERR invalid setup"); return; }
    String ssid = line.substring(2, tab), pass = line.substring(tab + 1);
    if (!ssid.length() || ssid.length() > 32 || pass.length() > 63) {
      Serial.println("ERR invalid network details"); return;
    }
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    WiFi.begin(ssid.c_str(), pass.c_str());
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) delay(100);
    if (WiFi.status() == WL_CONNECTED) {
      prefs.putString("ssid", ssid); prefs.putString("pass", pass);
      Serial.println("OK " + WiFi.localIP().toString());
    } else {
      Serial.println("ERR could not join network");
    }
  } else if (line.startsWith("R ") && line.length() == 3 && line[2] >= '0' && line[2] <= '3') {
    restartIdleTimer(millis());
    prefs.putUChar("rotation", line[2] - '0'); drawPet(); Serial.println("OK orientation saved");
  } else if (line.startsWith("K ") && line.length() == 34) {
    String key = line.substring(2);
    for (unsigned i = 0; i < key.length(); i++) if (!isxdigit(key[i])) { Serial.println("ERR invalid key"); return; }
    prefs.putString("key", key); Serial.println("OK paired");
  } else if (line == "S") {
    if (WiFi.status() == WL_CONNECTED) Serial.println("OK " + WiFi.localIP().toString());
    else Serial.println("ERR not connected");
  } else if (line == "M") {
    Serial.println("OK " + WiFi.macAddress());
  } else if (line == "BR?") {
    if (!brightnessReady) Serial.println("ERR backlight unavailable");
    else Serial.println("OK " + String(actualBrightness));
  } else if (line == "VIEW?") {
    Serial.println(String("OK ") + (symbolView ? "symbol" : "character"));
  } else if (line == "PULSE?") {
    bool pulses = showLocalCompletion() ? countdown.pulses() : alertPulses && state != "OFFLINE";
    Serial.println(String("OK ") + (pulses ? displayedState() : "STEADY") +
                   " " + String(drivenBrightness));
  } else if (line == "ALERTS?") {
    Serial.println("OK " + String(displayedPending()));
  } else if (line == "REPLIES?") {
    Serial.println("OK " + String(parkedReplies));
  } else if (line == "QUEUEDRAW?") {
    Serial.println("OK " + String(drawnQueuedJobs));
  } else if (line == "SOURCE?") {
    Serial.printf("OK %u %u\n", serviceFlags, useRobot());
  } else if (line == "CLOCK?") {
    Serial.printf("OK %u %u %u %u %u %lld\n", clockShown, clockOffline, idleClock.analog(),
                  idleClock.aperture(), idleClock.drawnFrame(), (long long)idleClock.timeNow());
  } else if (line == "GRAPH?") {
    Serial.printf("OK %u %u %u %u\n", idleClock.graphMode(), graphShown && !defaultGraphShown,
                  graphOffline && !defaultGraphShown, idleClock.drawnFrame());
  } else if (line == "DEFAULTGRAPH?") {
    Serial.printf("OK %u %u %u %u\n", idleClock.graphMode(true), defaultGraphShown,
                  graphOffline && defaultGraphShown, idleClock.drawnFrame());
  } else if (line == "GRAPHWAIT?") {
    const uint32_t now = millis();
    Serial.printf("OK %u %lu %u %u %u %u\n", idleClock.graphMinutes(), (unsigned long)(now-idleSince),
                  quietIdle(true), showIdleGraph(now), idleClock.hasCanvas(), drivenBrightness);
  } else if (line.startsWith("CLOCKPIXEL? ") || line.startsWith("STATUSPIXEL? ")) {
    const bool status = line.startsWith("STATUS");
    const int start = status ? 13 : 12;
    const int split = line.indexOf(' ', start);
    const String x = line.substring(start, split), y = line.substring(split+1);
    if ((status ? !clockShown && drawnStatusFrame != UINT8_MAX && statusSprite.getBuffer() : clockShown) && split > start && x.length() <= 3 && y.length() <= 3 &&
        digitsOnly(x) && digitsOnly(y) && x.toInt() < 240 && y.toInt() < (status ? 208 : 240))
      Serial.printf("OK %04X\n", unsigned(status ? statusSprite.readPixel(x.toInt(), y.toInt()) : idleClock.pixel(x.toInt(), y.toInt())));
    else Serial.println("ERR requested frame or coordinates unavailable");
  } else if (line == "CLOCKWAIT?") {
    const uint32_t now = millis();
    Serial.printf("OK %u %lu %u %u %u %u\n", idleClock.minutes(), (unsigned long)(now-idleSince),
                  quietIdle(), showIdleClock(now), idleClock.hasCanvas(), drivenBrightness);
  } else if (line == "SLEEP?") {
    if (!brightnessReady) Serial.println("ERR backlight unavailable");
    else Serial.println("OK " + String(idleSleepMinutes) + " " +
                        String(isIdleSleeping(millis()) ? 1 : 0) + " " + String(drivenBrightness));
  } else if (line == "STATE?") {
    Serial.println("OK " + displayedState());
  } else if (line == "LOAD?") {
    Serial.println("OK " + String(loadFlags));
  } else if (line == "INDICATORS?") {
    Serial.println(String("OK ") + drawnConnectionIcon + " " + String(drawnLoadFlags));
  } else if (line == "LOWDRAW?") {
    Serial.println(String("OK ") + (drawnLowArtwork ? drawnLowArtwork : "NONE"));
  } else if (line == "MOTIONDRAW?") {
    if (drawnStatusFrame == UINT8_MAX) Serial.println("OK NONE");
    else Serial.println(String("OK ") + (symbolView ? "SYMBOL " : "CHARACTER ") + String(drawnStatusFrame));
  } else if (line == "TIMER?") {
    Serial.println(String("OK ") + (countdown.finished() ? "DONE" : countdown.installed() ? "ARMED" : "NONE") +
                   " " + String(countdown.seconds(millis())));
  } else if (line == "USAGE?") {
    Serial.println("OK USAGE " + String(usageArtworkFrame()) + " " + String(USAGE_FRAME_COUNT));
  } else if (line == "USAGEDRAW?") {
    if (drawnUsageArt == UINT8_MAX) Serial.println("OK NONE");
    else Serial.println(String("OK ") + (symbolView ? "SYMBOL " : "CHARACTER ") +
                        (drawnUsageArt == 0 ? "RECOVERY " : drawnUsageArt == 1 ? "IDLE " : "WORKING ") +
                        String(usageArtworkFrame()));
  } else if (line == "BRSTATE") {
    if (!brightnessReady) Serial.println("ERR backlight unavailable");
    else Serial.println("OK " + String(brightness) + " " + String(actualBrightness) + " " +
                        String(manualOverride ? 1 : 0) + " " + (scheduledBrightness ? scheduledSlot : "manual"));
  } else if (line.startsWith("BRI ")) {
    String value = line.substring(4);
    if (value == "RESET") value = "100";
    if (!digitsOnly(value) || value.length() > 3 || value.toInt() > 100) {
      Serial.println("ERR brightness must be 0 to 100"); return;
    }
    uint8_t requested = value.toInt();
    // Persist an override before applying it so USB recovery survives a reboot.
    if (scheduledBrightness && !manualOverride) {
      if (!saveSchedule(true, scheduledSlot, scheduledLevel, true)) { Serial.println("ERR could not save override"); return; }
      manualOverride = true;
    }
    restartIdleTimer(millis());
    if (!setBrightness(requested)) { Serial.println("ERR backlight unavailable"); return; }
    if (requested != brightness && !prefs.putUChar("brightness", requested)) {
      setBrightness(brightness);
      Serial.println("ERR could not save brightness"); return;
    }
    brightness = requested;
    Serial.println("OK " + String(brightness));
  } else if (line == "D") {
    startNetworkTrial("dhcp");
  } else if (line.startsWith("A\t")) {
    startNetworkTrial(line.substring(2));
  } else if (line == "C") {
    if (!networkTrial) { Serial.println("ERR no network trial"); return; }
    if (!prefs.putString("netcfg", trialConfig)) {
      bool restored = restoreNetwork();
      Serial.println(restored ? "ERR could not save; previous network reconnected" : "ERR could not save; previous settings retained but reconnect failed");
      return;
    }
    networkTrial = false;
    Serial.println("OK settings saved");
  } else if (line == "X") {
    if (networkTrial && !restoreNetwork()) { Serial.println("ERR previous settings retained but reconnect failed"); return; }
    Serial.println("OK previous settings restored");
  } else if (line == "B") {
    networkTrial = false;
    if (!prefs.putString("netcfg", "dhcp")) { Serial.println("ERR could not save DHCP"); return; }
    if (connectWithConfig("dhcp")) Serial.println("OK DHCP restored; " + WiFi.localIP().toString());
    else Serial.println("OK DHCP saved; reconnect or configure Wi-Fi");
  } else Serial.println("ERR unknown command");
}

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(100);
  prefs.begin("deskbuddy", false);
  pinMode(BACKLIGHT_PIN, OUTPUT); digitalWrite(BACKLIGHT_PIN, LOW);
  brightness = prefs.getUChar("brightness", 100);
  robotPet = prefs.getBool("robotIcons", false);
  symbolView = prefs.getUChar("view", 0) == 1;
  if (brightness > 100) brightness = 100;
  loadSchedule();
  brightnessReady = ledcAttach(BACKLIGHT_PIN, 5000, BACKLIGHT_PWM_BITS);
  if (brightnessReady) brightnessReady = setBrightness(scheduledBrightness && !manualOverride ? scheduledLevel : brightness);
  if (!brightnessReady) { pinMode(BACKLIGHT_PIN, OUTPUT); digitalWrite(BACKLIGHT_PIN, HIGH); }
  display.init();
  statusSprite.setPsram(true);
  drawPet();
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  String ssid = prefs.getString("ssid", "");
  if (ssid.length()) {
    if (!configureAddress(prefs.getString("netcfg", "dhcp"))) configureAddress("dhcp");
    WiFi.begin(ssid.c_str(), prefs.getString("pass", "").c_str());
  }
  server.begin();
  beginPrismUpdates(prefs);
  Serial.println("Desk Buddy display test ready");
}
void loop() {
  pollPrismUpdates();
  if (networkTrial && millis() - trialStarted > 45000) restoreNetwork();
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') { handleCommand(command); command = ""; }
    else if (c != '\r' && command.length() < 200) command += c;
  }
  if (!client || !client.connected()) {
    if (client) client.stop();
    if (idleClock.uploading()) idleClock.cancelUpload();
    client = server.available();
    if (client) { incoming = ""; clientStarted = millis(); }
  }
  if (idleClock.uploading()) {
    const uint16_t oldGraphDelay = idleClock.graphMinutes();
    idleClock.receive(client);
    if (!idleClock.uploading()) {
      overlayTick = -1;
      if (oldGraphDelay != idleClock.graphMinutes()) restartIdleTimer(millis());
    }
  }
  while (!idleClock.uploading() && client && client.available() && millis() - clientStarted <= 2000) {
    char c = client.read();
    if (c == '\n') {
      int tab = incoming.indexOf('\t');
      String key = prefs.getString("key", "");
      bool paired = tab == 32 && key.length() == 32 && incoming.substring(0, tab) == key;
      if (paired && incoming.startsWith("SYMBOLS\t", tab+1)) {
        const String command = incoming.substring(tab+9);
        const int split = command.indexOf('\t');
        const String pack = command.substring(0, split);
        bool valid = split > 0 && (pack == "robot" || pack == "diogenes") &&
                     command.length() == split+2 && command[split+1] >= '0' && command[split+1] <= '3';
        if (valid) {
          const bool next = pack == "robot";
          const uint8_t legend = command[split+1]-'0';
          if (next != robotPet && !prefs.putBool("robotIcons", next)) valid = false;
          if (valid && (robotPet != next || idleClock.overlayLegend != legend)) {
            robotPet = next;
            idleClock.overlayLegend = legend;
            drawPet();
          }
        }
        client.println(valid ? "OK SYMBOLS" : "ERR"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.startsWith("CLOCK ", tab+1)) {
        String action = incoming.substring(tab+7);
        const char *reply = "ERR";
        if (action == "CAPS") {
          reply = "OK CLOCK";
        } else if (action == "MODES") {
          reply = "OK MODES";
        } else if (action == "HOLD") {
          reply = "OK HOLD";
        } else if (action == "DATA" && idleClock.beginUpload()) {
          clientStarted = millis();
          incoming = "";
          break;
        } else if (action == "OFF") {
          idleClock.disable();
          clockOffline = false;
          drawPet();
          reply = "OK CLOCK";
        } else if (action.startsWith("TIME\t")) {
          const char *start = action.c_str()+5;
          char *separator, *end;
          const long long wall = strtoll(start, &separator, 10);
          const uint16_t prior = idleClock.minutes();
          if (separator != start && *separator == '\t') {
            const unsigned long waitMinutes = strtoul(separator+1, &end, 10);
            const bool hasDelay = end != separator+1;
            const auto oldMode = idleClock.placement;
            int mode = 0;
            if (*end == '\t' && end[1] >= '0' && end[1] <= '3' && !end[2]) {
              mode = end[1]-'0';
              end += 2;
            }
            if (hasDelay && !*end && waitMinutes <= MAX_IDLE_SLEEP_MINUTES &&
                idleClock.sync(wall, waitMinutes, IdleClock::Placement(mode))) {
              if (prior != waitMinutes) restartIdleTimer(millis());
              if (oldMode != idleClock.placement &&
                  !(showIdleClock(millis()) || showIdleGraph(millis()) || showDefaultGraph(millis()))) drawPet();
              reply = "OK CLOCK";
            }
          }
        }
        client.println(reply); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.startsWith("GRAPH ", tab+1)) {
        const char *action = incoming.c_str()+tab+7;
        const bool main = !strncmp(action, "MAIN ", 5);
        if (main) action += 5;
        const char *reply = "ERR";
        if (!strcmp(action, "CAPS")) {
          reply = "OK GRAPH";
        } else if (!strcmp(action, "OFF")) {
          if (idleClock.graphMode(main)) {
            idleClock.disableGraph(main);
            if (graphShown && defaultGraphShown == main) {
              graphOffline = false;
              if (!(showIdleClock(millis()) || showIdleGraph(millis()))) drawPet();
            }
          }
          reply = "OK GRAPH";
        } else {
          char *end;
          const unsigned long size = strtoul(action, &end, 10);
          if (end != action && *end == '\t') {
            const char *delay = end+1;
            const unsigned long minutes = strtoul(delay, &end, 10);
            if (end != delay && *end == '\t' && end[1] >= '1' && end[1] <= '5' && !end[2] &&
                minutes <= MAX_IDLE_SLEEP_MINUTES && idleClock.beginGraph(size, minutes, end[1]-'0', main)) {
              clientStarted = millis();
              incoming = "";
              break;
            }
          }
        }
        client.println(reply); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS") {
        client.println("OK V6"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS FLASH") {
        client.println("OK FLASH"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS ROBOT") {
        client.println("OK ROBOT"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS CODEX") {
        client.println("OK CODEX"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS CLAUDE") {
        client.println("OK CLAUDE"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS NAME") {
        client.println("OK NAME"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS INPUT") {
        client.println("OK INPUT"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS CALENDAR") {
        client.println("OK CALENDAR"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS USAGE") {
        client.println("OK USAGE"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS LOW") {
        client.println("OK LOW"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS RECOVERY") {
        client.println("OK RECOVERY"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS HEALTH") {
        client.println("OK HEALTH"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS BADGE") {
        client.println("OK V7"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS SLEEP") {
        client.println("OK V8"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS TIMER") {
        client.println("OK V9"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS LOAD") {
        client.println("OK V10"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS LOOP") {
        client.println("OK V11"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS SOURCE") {
        client.println("OK V13"); client.stop(); incoming = ""; break;
      }
      if (paired && incoming.substring(tab + 1) == "CAPS COMFY") {
        client.println("OK V12"); client.stop(); incoming = ""; break;
      }
      int t2 = incoming.indexOf('\t', tab + 1), t3 = incoming.indexOf('\t', t2 + 1);
      int t4 = incoming.indexOf('\t', t3 + 1), t5 = incoming.indexOf('\t', t4 + 1);
      int t6 = incoming.indexOf('\t', t5 + 1), t7 = incoming.indexOf('\t', t6 + 1);
      int t8 = incoming.indexOf('\t', t7 + 1);
      String next = incoming.substring(t2 + 1, t3), nextPhase = incoming.substring(t3 + 1, t4);
      String version = incoming.substring(tab + 1, t2);
      String secondsText = incoming.substring(t4 + 1, t5);
      const bool serviceProtocol = version == "V13";
      const bool comfyProtocol = version == "V12" || serviceProtocol;
      bool loopProtocol = version == "V11" || comfyProtocol;
      bool loadProtocol = version == "V10" || loopProtocol;
      bool localProtocol = version == "V9" || loadProtocol;
      bool sleepProtocol = version == "V8" || localProtocol;
      bool badgeProtocol = version == "V7" || sleepProtocol;
      bool countProtocol = version == "V6" || badgeProtocol;
      bool mayPulse = isNameState(next) || next == "TIMER DONE";
      bool mayAnimate = isUsageExhausted(next) || isUsageRecovery(next);
      int t9 = t8 < 0 ? -1 : incoming.indexOf('\t', t8 + 1);
      int t10 = t9 < 0 ? -1 : incoming.indexOf('\t', t9 + 1);
      int t11 = t10 < 0 ? -1 : incoming.indexOf('\t', t10 + 1);
      int t12 = t11 < 0 ? -1 : incoming.indexOf('\t', t11 + 1);
      int t13 = !localProtocol || t12 < 0 ? -1 : incoming.indexOf('\t', t12 + 1);
      int t14 = t13 < 0 ? -1 : incoming.indexOf('\t', t13 + 1);
      int t15 = t14 < 0 ? -1 : incoming.indexOf('\t', t14 + 1);
      int t16 = t15 < 0 ? -1 : incoming.indexOf('\t', t15 + 1);
      int t17 = !loadProtocol || t16 < 0 ? -1 : incoming.indexOf('\t', t16 + 1);
      const int t18 = !loopProtocol || t17 < 0 ? -1 : incoming.indexOf('\t', t17 + 1);
      const int t19 = !comfyProtocol || t18 < 0 ? -1 : incoming.indexOf('\t', t18 + 1);
      const int t20 = !serviceProtocol || t19 < 0 ? -1 : incoming.indexOf('\t', t19 + 1);
      const String serviceText = serviceProtocol && t20 > t19 ? incoming.substring(t20 + 1) : "0";
      const bool validService = !serviceProtocol || (t20 > t19 && digitsOnly(serviceText) &&
                                serviceText.length() <= 2 && serviceText.toInt() < 48);
      const String queueText = comfyProtocol && t19 > t18 ?
        (serviceProtocol ? incoming.substring(t19 + 1, t20) : incoming.substring(t19 + 1)) : "0";
      const bool validQueue = !comfyProtocol || (t19 > t18 && digitsOnly(queueText) &&
                                                queueText.length() <= 3 && queueText.toInt() <= 100);
      const String loopText = loopProtocol && t18 > t17 ?
        (comfyProtocol ? incoming.substring(t18 + 1, t19) : incoming.substring(t18 + 1)) : "0";
      const bool validLoop = !loopProtocol || (t18 > t17 && (loopText == "0" || loopText == "1"));
      const String loadText = loadProtocol && t17 > t16 ?
        (loopProtocol ? incoming.substring(t17 + 1, t18) : incoming.substring(t17 + 1)) : "";
      const bool validLoad = !loadProtocol ||
                             (loadText.length() == 1 && loadText[0] >= '0' && loadText[0] <= '7');
      String pulseFlag = countProtocol && t10 > t9 ? incoming.substring(t9 + 1, t10) : "";
      String countText = countProtocol && t10 >= 0 ?
        (badgeProtocol ? incoming.substring(t10 + 1, t11) : incoming.substring(t10 + 1)) : "0";
      String replyText = badgeProtocol && t11 > t10 ?
        (sleepProtocol ? incoming.substring(t11 + 1, t12) : incoming.substring(t11 + 1)) : "0";
      String sleepText = sleepProtocol && t12 > t11 ?
        (localProtocol ? incoming.substring(t12 + 1, t13) : incoming.substring(t12 + 1)) : "0";
      bool validSleep = sleepProtocol ?
        (t12 > t11 && digitsOnly(sleepText) && sleepText.length() <= 4 &&
         sleepText.toInt() <= MAX_IDLE_SLEEP_MINUTES) : t12 < 0;
      uint64_t run = 0;
      uint32_t leftMs = 0, totalMs = 0;
      bool timerPulses = false, validCountdown = !localProtocol;
      uint8_t nextTimerEffect = 0;
      if (localProtocol && t13 > t12 && t14 > t13 && t15 > t14 && t16 > t15) {
        const String id = incoming.substring(t13 + 1, t14);
        const String motion = loadProtocol ? incoming.substring(t16 + 1, t17) : incoming.substring(t16 + 1);
        run = countdownIdentity(id);
        timerPulses = motion == "1" || motion == "3";
        nextTimerEffect = motion.toInt();
        validCountdown = countdownMilliseconds(incoming.substring(t14 + 1, t15), leftMs) &&
                         countdownMilliseconds(incoming.substring(t15 + 1, t16), totalMs) &&
                         (nextPhase == "RD" ?
                          run && totalMs && leftMs <= totalMs &&
                            (timerPulses || motion == "0" || motion == "4" || motion == "5") :
                          id == "-" && leftMs == 0 && totalMs == 0 && motion == "0");
      }
      uint8_t nextBrief = pulseFlag == "3" ? 3 : pulseFlag == "4" ? 4 : 0;
      bool customPulse = countProtocol && (pulseFlag == "2" || nextBrief) &&
        (mayPulse || isAttentionState(next) || next == "REPLY TEST" ||
         next == "CODEX READY" || next == "CLAUDE READY");
      bool pulses = customPulse || (mayPulse && (version == "V5" || pulseFlag == "1"));
      // The existing motion bit requests a one-shot animation for this state.
      bool animateUsage = mayAnimate && pulseFlag == "1";
      bool withView = version == "V4" || pulses || countProtocol;
      String fractionText = (version == "V3" || withView) && t6 > t5 ? incoming.substring(t5 + 1, t6) : incoming.substring(t5 + 1);
      bool allowed = next == "IDLE" || next == "WORKING TEST" || next == "TIMER RUNNING" ||
                     isAttentionState(next) || isNameState(next) || next == "TIMER DONE" || next == "REPLY TEST" ||
                     next == "CODEX WORKING" || next == "CODEX READY" || next == "CODEX INTERRUPTED" ||
                     next == "CLAUDE WORKING" || next == "CLAUDE READY" || next == "CLAUDE INTERRUPTED" ||
                     (countProtocol && (isUsageState(next) || (next != "OFFLINE" && isConnectionState(next)))) ||
                     (comfyProtocol && (next == "COMFYUI WORKING" || next == "COMFYUI QUEUED"));
      if (!serviceProtocol && next == "LM STUDIO OFFLINE") allowed = false;
      if (!comfyProtocol && next == "COMFYUI OFFLINE") allowed = false;
      bool validPhase = nextPhase == "N" || nextPhase == "RD" || nextPhase == "RU" ||
                        nextPhase == "PD" || nextPhase == "PU" || nextPhase == "F";
      bool validExtension = countProtocol ?
        (t9 > t8 && t10 > t9 && (pulseFlag == "0" || customPulse || (pulseFlag == "1" && (mayPulse || mayAnimate))) &&
         digitsOnly(countText) && countText.length() <= 3 && countText.toInt() <= 100 &&
         (badgeProtocol ? (t11 > t10 && digitsOnly(replyText) && replyText.length() <= 3 &&
                           replyText.toInt() <= countText.toInt() && validSleep) : t11 < 0)) :
        t9 < 0;
      if (paired && t2 > tab && t3 > t2 && t4 > t3 && t5 > t4 &&
          (version == "V2" || (version == "V3" && t6 > t5 && t7 > t6 && t8 < 0) ||
           (withView && t6 > t5 && t7 > t6 && t8 > t7 && validExtension)) &&
          allowed && validPhase && validCountdown && validLoad && validLoop && validQueue && validService &&
          digitsOnly(secondsText) && digitsOnly(fractionText) &&
          secondsText.toInt() <= 3599999 && fractionText.toInt() <= 1000) {
        if (version == "V3" && !setScheduledBrightness(incoming.substring(t6 + 1, t7), incoming.substring(t7 + 1))) {
          client.println("ERR"); client.stop(); incoming = ""; break;
        }
        bool viewChanged = false;
        if (withView) {
          String level = incoming.substring(t6 + 1, t7), slot = incoming.substring(t7 + 1, t8);
          String view = countProtocol ? incoming.substring(t8 + 1, t9) : incoming.substring(t8 + 1);
          if ((view != "character" && view != "symbol" && !((pulses || countProtocol) && view == "keep")) ||
              !((level == "N" && slot == "none") || setScheduledBrightness(level, slot))) {
            client.println("ERR"); client.stop(); incoming = ""; break;
          }
          bool nextView = view == "symbol";
          viewChanged = view != "keep" && nextView != symbolView;
          if (viewChanged) {
            if (!prefs.putUChar("view", nextView ? 1 : 0)) { client.println("ERR"); client.stop(); incoming = ""; break; }
            symbolView = nextView;
          }
        }
        lastMessage = millis();
        bool changed = state != next;
        bool localWasVisible = showLocalCompletion();
        if (changed || alertPulses != pulses || briefPulses != nextBrief)
          pulseStarted = localWasVisible && next == "TIMER DONE" ? countdown.finishedAt() : lastMessage;
        briefPulses = nextBrief;
        if (localProtocol && nextPhase == "RD") {
          timerEffect = nextTimerEffect;
          countdown.arm(run, leftMs, totalMs, timerPulses, lastMessage);
          countdown.advance(lastMessage);
        } else if (nextPhase != "RD") {
          countdown.clear();
        }
        bool usageMotionChanged = usageAnimation != animateUsage;
        if (changed || usageMotionChanged) {
          usageAnimation = animateUsage;
          usageStarted = lastMessage;
          usageFrame = usageAnimation ? 0 : USAGE_FRAME_COUNT - 1;
        }
        unsigned long nextSeconds = secondsText.toInt();
        int nextFraction = fractionText.toInt();
        unsigned int nextPending = countText.toInt(), nextReplies = replyText.toInt();
        uint16_t nextIdleMinutes = sleepText.toInt();
        bool sourceChanged = serviceFlags != serviceText.toInt();
        serviceFlags = serviceText.toInt();
        bool badgeChanged = bool(parkedReplies) != bool(nextReplies);
        bool foregroundCountChanged = nextPending-nextReplies != pendingAlerts-parkedReplies;
        uint8_t nextLoadFlags = loadText.toInt();
        bool loadChanged = loadFlags != nextLoadFlags;
        const uint8_t nextQueueCount = queueText.toInt();
        const bool queueChanged = queuedJobs != nextQueueCount;
        const bool resumeIdleClock = (clockOffline || (graphOffline && !defaultGraphShown)) &&
                                     next == "IDLE" && nextPending == nextReplies &&
                                     (!nextLoadFlags || graphOffline) &&
                                     !nextQueueCount && !nextIdleMinutes && !countdown.installed();
        clockOffline = false;
        graphOffline = false;
        if (!resumeIdleClock && (changed || viewChanged || nextPhase != phase || nextSeconds != seconds ||
            nextFraction != fraction || foregroundCountChanged ||
            (loadChanged && !idleClock.graphMode()) || queueChanged || nextIdleMinutes != idleSleepMinutes)) {
          restartIdleTimer(lastMessage);
        }
        idleSleepMinutes = nextIdleMinutes;
        alertPulses = pulses;
        state = next; phase = nextPhase; seconds = nextSeconds; fraction = nextFraction;
        pendingAlerts = nextPending;
        parkedReplies = nextReplies;
        queuedJobs = nextQueueCount;
        loadFlags = nextLoadFlags;
        const bool localVisibilityChanged = localWasVisible != showLocalCompletion();
        const bool loopChanged = statusLoop != (loopText == "1");
        statusLoop = loopText == "1";
        if (clockShown && (sourceChanged || badgeChanged || defaultGraphShown || idleClock.placement == IdleClock::Main)) idleClock.redraw();
        if (changed || viewChanged || loopChanged || localVisibilityChanged) statusLoopStarted = lastMessage;
        if (sourceChanged || changed || viewChanged || usageMotionChanged || loopChanged || loadChanged || queueChanged ||
            (badgeChanged && !parkedReplies) || localVisibilityChanged) {
          if (!clockShown || !(showIdleGraph(lastMessage) || showDefaultGraph(lastMessage) ||
                               showIdleClock(lastMessage))) drawPet();
        } else if (!clockShown) {
          if (badgeChanged) drawReplyBadge(display);
          drawFooter();
        }
        client.println(localProtocol && countdown.finished() ? "OK DONE" : "OK");
      } else client.println("ERR");
      client.stop(); incoming = ""; break;
    }
    if (c != '\r') incoming += c;
    if (incoming.length() > 200) { client.stop(); incoming = ""; break; }
  }
  if (client && millis() - clientStarted > (idleClock.uploading() ? 6000 : 2000)) {
    idleClock.cancelUpload();
    client.stop();
  }
  if (state != "OFFLINE" && millis() - lastMessage > 20000) {
    // The link can time out during the brief completion itself.
    graphOffline = graphShown || (countdown.installed() && idleClock.graphMode(true));
    clockOffline = !graphOffline && (showIdleClock(millis()) ||
                   (countdown.installed() && idleClock.placement == IdleClock::Main));
    state = "OFFLINE";
    serviceFlags = 0;
    idleClock.redraw();
    alertPulses = false;
    usageAnimation = false;
    pendingAlerts = 0;
    parkedReplies = 0;
    queuedJobs = 0;
    loadFlags = 0;
    if (!clockOffline && !graphOffline) {
      restartIdleTimer(millis());
      drawPet();
    }
  }
  const uint32_t now = millis();
  static bool wasLocalAlert = false;
  bool justFinished = countdown.advance(now);
  bool localAlert = showLocalCompletion();
  if (justFinished || wasLocalAlert != localAlert) {
    statusLoopStarted = now;
    if (clockShown && !localAlert) idleClock.redraw();
    else drawPet();
  } else if (countdown.installed() && !countdown.finished() && countdown.seconds(now) != drawnCountdownSecond) {
    if (clockShown) {
      idleClock.redraw();
      drawnCountdownSecond = countdown.seconds(now);
    } else drawFooter();
  }
  wasLocalAlert = localAlert;
  if (usageAnimation && !showLocalCompletion() && usageFrame < USAGE_FRAME_COUNT - 1) {
    uint32_t elapsed = millis() - usageStarted;
    uint8_t nextFrame = usageFrame;
    const uint16_t *ends = isUsageRecovery(state) ? RECOVERY_FRAME_ENDS : USAGE_FRAME_ENDS;
    while (nextFrame < USAGE_FRAME_COUNT - 1 && elapsed >= ends[nextFrame]) ++nextFrame;
    if (nextFrame != usageFrame) {
      usageFrame = nextFrame;
      drawUsageFrame();
      if (symbolView || useRobot()) drawReplyBadge(display);
      drawQueuedJobs(display);
      drawLoadBadges(display);
    }
  }
  const bool idleGraph = showIdleGraph(now);
  const bool defaultGraph = !idleGraph && showDefaultGraph(now);
  if (idleGraph || defaultGraph) {
    bool updated = false;
    if (drivenBrightness) {
      clockShown = graphShown = idleClock.drawGraph(defaultGraph, graphOffline, statusLoop, updated);
      defaultGraphShown = graphShown && defaultGraph;
    }
    if (graphShown && updated) {
      drawServiceBadge(display);
      drawReplyBadge(display, 108);
      if (defaultGraphShown) {
        display.fillRect(0,224,240,16,TFT_BLACK);
        display.setTextColor(TFT_WHITE,TFT_BLACK);
        display.setTextDatum(middle_left);
        if (!graphOffline) display.drawString(displayedState(),5,232,1);
        char right[28] = "";
        size_t used = 0;
        if (queuedJobs) {
          used = queuedJobs >= 100 ? snprintf(right, sizeof(right), "Q 99+") :
            snprintf(right, sizeof(right), "Q %u", unsigned(queuedJobs));
        }
        if (phase != "N" || countdown.installed()) {
          unsigned long left = countdown.installed() ? countdown.seconds(now) : seconds;
          snprintf(right+used, sizeof(right)-used, "%s%lu:%02lu", used ? "  " : "", left/60, left%60);
        }
        if (right[0]) {
          display.setTextDatum(middle_right);
          display.drawString(right,235,232,2);
        }
      }
    }
  } else if (showIdleClock(now)) {
    bool updated = false;
    graphShown = false;
    defaultGraphShown = false;
    if (drivenBrightness) clockShown = idleClock.draw(clockOffline, statusLoop, updated);
    if (clockShown && updated) {
      drawReplyBadge(display);
      if (idleClock.placement != IdleClock::Main) drawServiceBadge(display);
    }
    if (clockShown && updated && idleClock.placement == IdleClock::Main) {
      drawQueuedJobs(display);
      drawLoadBadges(display);
      display.fillRect(0,224,240,16,TFT_BLACK);
      display.setTextColor(TFT_WHITE,TFT_BLACK);
      display.setTextDatum(middle_left);
      if (!clockOffline) display.drawString(displayedState(),5,232,1);
      if (phase != "N" || countdown.installed()) {
        unsigned long left = countdown.installed() ? countdown.seconds(now) : seconds;
        char text[20];
        snprintf(text,sizeof(text),"%lu:%02lu",left/60,left%60);
        display.setTextDatum(middle_right);
        display.drawString(text,235,232,2);
      }
    }
  } else if (clockShown) {
    drawPet();
  }
  if (!clockShown && drivenBrightness && showOverlay() && overlayTick != idleClock.tick() && !statusSprite.getBuffer()) drawPet();
  if (!clockShown && (statusLoop || showOverlay()) && drivenBrightness && drawnStatusFrame != UINT8_MAX && statusSprite.getBuffer()) {
    const String shown = displayedState();
    const StatusRole role = statusRole(shown);
    const uint8_t frame = statusLoop ? statusArtworkFrame(role, now) : 0;
    if (frame != drawnStatusFrame || (showOverlay() && overlayTick != idleClock.tick())) drawStatusLoop(shown, role, frame);
  }
  updateDisplayBrightness(millis());
  delay(10);
}
