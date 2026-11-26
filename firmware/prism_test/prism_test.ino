#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <Preferences.h>
#include "pet.h"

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
Preferences prefs;
String command;
WiFiServer server(4210);
WiFiClient client;
String incoming, state = "OFFLINE";
String phase = "N";
unsigned long seconds = 0;
int fraction = 0;
unsigned long clientStarted = 0, lastMessage = 0;
bool networkTrial = false;
unsigned long trialStarted = 0;
String trialConfig;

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
  uint16_t color = state == "OFFLINE" ? TFT_DARKGREY : state == "INPUT TEST" || state == "NAME TEST" ? TFT_ORANGE : TFT_CYAN;
  display.fillRect(0, 208, 240, 32, TFT_BLACK);
  display.setTextDatum(middle_center);
  display.setTextColor(color, TFT_BLACK);
  display.drawString(state, 120, 213, 1);
  if (phase != "N" && state != "OFFLINE") {
    char clock[32];
    unsigned long h = seconds / 3600, m = (seconds / 60) % 60, s = seconds % 60;
    if (h) snprintf(clock, sizeof(clock), "%lu:%02lu:%02lu", h, m, s);
    else snprintf(clock, sizeof(clock), "%02lu:%02lu", m, s);
    String text = (phase.startsWith("P") ? "PAUSED " : phase == "F" ? "DONE " : "") + String(clock);
    display.drawString(text, 120, 225, 2);
    display.fillRect(20, 237, 200, 3, TFT_DARKGREY);
    display.fillRect(20, 237, fraction / 5, 3, color);
  }
}

void drawPet() {
  display.setRotation(4 + (prefs.getUChar("rotation", 2) % 4));
  display.fillScreen(TFT_BLACK);
  if (state == "WORKING TEST" || state == "TIMER RUNNING")
    display.drawJpg(pet_working, sizeof(pet_working), 24, 0);
  else if (state == "INPUT TEST")
    display.drawJpg(pet_attention, sizeof(pet_attention), 24, 0);
  else if (state == "NAME TEST")
    display.drawJpg(pet_name, sizeof(pet_name), 24, 0);
  else if (state == "TIMER DONE" || state == "REPLY TEST")
    display.drawJpg(pet_done, sizeof(pet_done), 24, 0);
  else
    display.drawJpg(pet_default, sizeof(pet_default), 24, 0);
  drawFooter();
}

bool digitsOnly(const String& value) {
  if (!value.length() || value.length() > 7) return false;
  for (unsigned i = 0; i < value.length(); i++) if (!isDigit(value[i])) return false;
  return true;
}

void handleCommand(const String& line) {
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
  pinMode(20, OUTPUT); digitalWrite(20, HIGH);
  display.init();
  drawPet();
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  String ssid = prefs.getString("ssid", "");
  if (ssid.length()) {
    if (!configureAddress(prefs.getString("netcfg", "dhcp"))) configureAddress("dhcp");
    WiFi.begin(ssid.c_str(), prefs.getString("pass", "").c_str());
  }
  server.begin();
  Serial.println("Desk Buddy display test ready");
}
void loop() {
  if (networkTrial && millis() - trialStarted > 45000) restoreNetwork();
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') { handleCommand(command); command = ""; }
    else if (c != '\r' && command.length() < 200) command += c;
  }
  if (!client || !client.connected()) {
    if (client) client.stop();
    client = server.available();
    if (client) { incoming = ""; clientStarted = millis(); }
  }
  while (client && client.available()) {
    char c = client.read();
    if (c == '\n') {
      int tab = incoming.indexOf('\t');
      int t2 = incoming.indexOf('\t', tab + 1), t3 = incoming.indexOf('\t', t2 + 1);
      int t4 = incoming.indexOf('\t', t3 + 1), t5 = incoming.indexOf('\t', t4 + 1);
      String key = prefs.getString("key", "");
      String next = incoming.substring(t2 + 1, t3), nextPhase = incoming.substring(t3 + 1, t4);
      String secondsText = incoming.substring(t4 + 1, t5), fractionText = incoming.substring(t5 + 1);
      bool allowed = next == "IDLE" || next == "WORKING TEST" || next == "TIMER RUNNING" ||
                     next == "INPUT TEST" || next == "NAME TEST" || next == "TIMER DONE" || next == "REPLY TEST";
      bool validPhase = nextPhase == "N" || nextPhase == "RD" || nextPhase == "RU" ||
                        nextPhase == "PD" || nextPhase == "PU" || nextPhase == "F";
      if (tab == 32 && t2 > tab && t3 > t2 && t4 > t3 && t5 > t4 &&
          key.length() == 32 && incoming.substring(0, tab) == key &&
          incoming.substring(tab + 1, t2) == "V2" && allowed && validPhase &&
          digitsOnly(secondsText) && digitsOnly(fractionText) &&
          secondsText.toInt() <= 3599999 && fractionText.toInt() <= 1000) {
        lastMessage = millis();
        bool changed = state != next;
        state = next; phase = nextPhase; seconds = secondsText.toInt(); fraction = fractionText.toInt();
        if (changed) drawPet(); else drawFooter();
        client.println("OK");
      } else client.println("ERR");
      client.stop(); incoming = ""; break;
    }
    if (c != '\r') incoming += c;
    if (incoming.length() > 100) { client.stop(); incoming = ""; break; }
  }
  if (client && millis() - clientStarted > 2000) client.stop();
  if (state != "OFFLINE" && millis() - lastMessage > 20000) { state = "OFFLINE"; drawPet(); }
  delay(10);
}
