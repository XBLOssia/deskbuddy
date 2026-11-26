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
unsigned long clientStarted = 0, lastMessage = 0;

void drawPet() {
  display.setRotation(4 + (prefs.getUChar("rotation", 2) % 4));
  display.fillScreen(TFT_BLACK);
  display.setSwapBytes(true);
  display.pushImage(24, 16, 192, 208, pet);
  uint16_t color = state == "OFFLINE" ? TFT_DARKGREY : state == "INPUT TEST" || state == "NAME TEST" ? TFT_ORANGE : TFT_CYAN;
  display.fillRect(0, 216, 240, 24, TFT_BLACK);
  display.setTextDatum(middle_center);
  display.setTextColor(color, TFT_BLACK);
  display.drawString(state, 120, 228, 2);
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
  if (ssid.length()) WiFi.begin(ssid.c_str(), prefs.getString("pass", "").c_str());
  server.begin();
  Serial.println("Desk Buddy display test ready");
}
void loop() {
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
      String key = prefs.getString("key", ""), next = incoming.substring(tab + 1);
      bool allowed = next == "IDLE" || next == "WORKING TEST" || next == "TIMER RUNNING" ||
                     next == "INPUT TEST" || next == "NAME TEST" || next == "TIMER DONE" || next == "REPLY TEST";
      if (tab == 32 && key.length() == 32 && incoming.substring(0, tab) == key && allowed) {
        lastMessage = millis();
        if (state != next) { state = next; drawPet(); }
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
