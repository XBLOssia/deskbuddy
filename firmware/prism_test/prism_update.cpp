#include <Arduino.h>
#include <WiFi.h>
#include <esp_app_desc.h>
#include <esp_ota_ops.h>
#include <esp_random.h>
#include <mbedtls/md.h>
#include <mbedtls/sha256.h>
#include "prism_update.h"

namespace {
constexpr uint16_t UPDATE_PORT = 4211;
constexpr char MAGIC[] = "DBO1";
constexpr size_t NONCE = 16, HASH = 32, HELLO = 20, PROOF = 60, REQUEST = 68;
constexpr unsigned HEADER_MS = 3500, TRANSFER_IDLE_MS = 6000, TRANSFER_LIMIT_MS = 90000;

WiFiServer listener(UPDATE_PORT);
WiFiClient peer;
uint8_t key[HASH], clientNonce[NONCE], deviceNonce[NONCE], expected[HASH];
uint8_t buffer[4096];
bool enabled = false, pendingBoot = false, writeOpen = false;
enum Stage { Closed, Greeting, Authorization, Image };
Stage stage = Closed;
size_t used = 0, left = 0;
uint32_t lastByte = 0, transferStart = 0, restartAt = 0, bootStarted = 0;
const esp_partition_t *target = nullptr;
esp_ota_handle_t writer;
mbedtls_sha256_context digest;

void writeNumber(uint8_t *out, uint32_t value) {
  for (int i = 3; i >= 0; --i) {
    out[i] = value & 0xff;
    value >>= 8;
  }
}

uint32_t readNumber(const uint8_t *in) {
  return uint32_t(in[0]) << 24 | uint32_t(in[1]) << 16 | uint32_t(in[2]) << 8 | in[3];
}

bool same(const uint8_t *a, const uint8_t *b) {
  volatile uint8_t differences = 0;
  for (size_t i = 0; i < HASH; ++i) differences = differences | (a[i] ^ b[i]);
  return differences == 0;
}

// Domain separation prevents using a device's greeting as an install authorization.
bool authenticate(char domain, const uint8_t *value, size_t length, uint8_t *out) {
  uint8_t input[1 + NONCE + PROOF];
  input[0] = domain;
  memcpy(input + 1, clientNonce, NONCE);
  memcpy(input + 1 + NONCE, value, length);
  return mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, sizeof(key),
                         input, 1 + NONCE + length, out) == 0;
}

void closePeer() {
  if (writeOpen) {
    esp_ota_abort(writer);
    mbedtls_sha256_free(&digest);
    writeOpen = false;
  }
  peer.stop();
  stage = Closed;
  used = 0;
}

void reject() {
  peer.write(uint8_t('E'));
  closePeer();
}

void greet() {
  if (memcmp(buffer, MAGIC, 4) != 0) {
    closePeer();
    return;
  }
  target = esp_ota_get_next_update_partition(nullptr);
  if (!target || pendingBoot) {
    closePeer();
    return;
  }
  memcpy(clientNonce, buffer + 4, NONCE);
  esp_fill_random(deviceNonce, NONCE);
  uint8_t response[PROOF + HASH];
  memcpy(response, MAGIC, 4);
  memcpy(response + 4, deviceNonce, NONCE);
  writeNumber(response + 20, target->size);
  writeNumber(response + 24, esp_ota_get_running_partition()->address);
  memcpy(response + 28, esp_app_get_description()->app_elf_sha256, HASH);
  if (!authenticate('G', response, PROOF, response + PROOF) ||
      peer.write(response, sizeof(response)) != sizeof(response)) {
    closePeer();
    return;
  }
  used = 0;
  stage = Authorization;
}

void authorize() {
  uint8_t signedFields[NONCE + 4 + HASH], mac[HASH];
  memcpy(signedFields, deviceNonce, NONCE);
  memcpy(signedFields + NONCE, buffer, 4 + HASH);
  left = readNumber(buffer);
  if (left < 256 || left > target->size ||
      !authenticate('I', signedFields, sizeof(signedFields), mac) ||
      !same(mac, buffer + 4 + HASH)) {
    reject();
    return;
  }
  if (esp_ota_begin(target, OTA_WITH_SEQUENTIAL_WRITES, &writer) != ESP_OK) {
    reject();
    return;
  }
  memcpy(expected, buffer + 4, HASH);
  mbedtls_sha256_init(&digest);
  writeOpen = true;
  if (mbedtls_sha256_starts(&digest, 0) != 0 || peer.write(uint8_t('R')) != 1) {
    reject();
    return;
  }
  stage = Image;
  transferStart = lastByte = millis();
}

void receiveImage(size_t count) {
  if (mbedtls_sha256_update(&digest, buffer, count) != 0 ||
      esp_ota_write(writer, buffer, count) != ESP_OK) {
    reject();
    return;
  }
  left -= count;
  if (left) return;
  uint8_t received[HASH];
  if (mbedtls_sha256_finish(&digest, received) != 0 || !same(received, expected)) {
    reject();
    return;
  }
  mbedtls_sha256_free(&digest);
  writeOpen = false;
  if (esp_ota_end(writer) != ESP_OK || esp_ota_set_boot_partition(target) != ESP_OK) {
    reject();
    return;
  }
  peer.write(uint8_t('K'));
  restartAt = millis() + 350;
  closePeer();
}
}

void beginPrismUpdates(Preferences &settings) {
  const esp_partition_t *running = esp_ota_get_running_partition();
  esp_ota_img_states_t state;
  pendingBoot = esp_ota_get_state_partition(running, &state) == ESP_OK &&
                state == ESP_OTA_IMG_PENDING_VERIFY;
  bootStarted = millis();
  enabled = settings.getBytesLength("updatekey") == sizeof(key) &&
            settings.getBytes("updatekey", key, sizeof(key)) == sizeof(key);
  if (enabled) listener.begin();
}

bool handlePrismUpdateUsb(const String &line, Preferences &settings) {
  if (line == "OTACAPS?") {
    Serial.println("OK DeskBuddyPrismOTA1");
  } else if (line.startsWith("OTASET\t")) {
    constexpr size_t keyOffset = 7 + 32 + 1;
    if (stage == Image || restartAt || line.length() != keyOffset + HASH * 2) {
      Serial.println("ERR update setup unavailable");
      return true;
    }
    if (line[keyOffset - 1] != '\t' || line.substring(7, keyOffset - 1) != settings.getString("key", "")) {
      Serial.println("ERR USB prism does not match this pairing");
      return true;
    }
    uint8_t replacement[HASH];
    for (size_t i = 0; i < HASH; ++i) {
      const char high = line[keyOffset + 2 * i], low = line[keyOffset + 2 * i + 1];
      auto hex = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        return -1;
      };
      int a = hex(high), b = hex(low);
      if (a < 0 || b < 0) {
        Serial.println("ERR invalid update key");
        return true;
      }
      replacement[i] = (a << 4) | b;
    }
    if (settings.putBytes("updatekey", replacement, sizeof(replacement)) != sizeof(replacement)) {
      Serial.println("ERR could not save update setup");
      return true;
    }
    closePeer();
    memcpy(key, replacement, sizeof(key));
    if (!enabled) listener.begin();
    enabled = true;
    Serial.println("OK update enabled");
  } else {
    return false;
  }
  return true;
}

void pollPrismUpdates() {
  uint32_t now = millis();
  if (restartAt) {
    if (int32_t(now - restartAt) >= 0) ESP.restart();
    return;
  }
  if (pendingBoot) {
    if (WiFi.status() == WL_CONNECTED) {
      pendingBoot = esp_ota_mark_app_valid_cancel_rollback() != ESP_OK;
    } else if (now - bootStarted >= 45000) {
      esp_ota_mark_app_invalid_rollback_and_reboot();
      // Avoid writing flash repeatedly if a prior bootable image is missing.
      bootStarted = now;
    }
  }
  if (!enabled || pendingBoot || WiFi.status() != WL_CONNECTED) {
    if (stage != Closed) closePeer();
    return;
  }
  if (stage == Closed) {
    peer = listener.accept();
    if (!peer) return;
    peer.setNoDelay(true);
    stage = Greeting;
    used = 0;
    transferStart = lastByte = now;
  }
  // Allow partial TCP reads, while bounding unauthenticated time and stalled transfers.
  if ((stage == Image && (now - lastByte > TRANSFER_IDLE_MS || now - transferStart > TRANSFER_LIMIT_MS)) ||
      (stage != Image && now - transferStart > HEADER_MS)) {
    closePeer();
    return;
  }
  int available = peer.available();
  if (available <= 0) {
    if (!peer.connected()) closePeer();
    return;
  }
  size_t limit = stage == Image ? min(left, sizeof(buffer)) : (stage == Greeting ? HELLO : REQUEST) - used;
  int count = peer.read(buffer + (stage == Image ? 0 : used), min(limit, size_t(available)));
  if (count <= 0) return;
  lastByte = now;
  if (stage == Image) {
    receiveImage(count);
  } else {
    used += count;
    if (stage == Greeting && used == HELLO) greet();
    else if (stage == Authorization && used == REQUEST) authorize();
  }
}
