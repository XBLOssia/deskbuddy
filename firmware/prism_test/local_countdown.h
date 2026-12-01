#pragma once

#include <stdint.h>

constexpr uint32_t MAX_COUNTDOWN_MS = 86400000;

class LocalCountdown {
 public:
  constexpr void arm(uint64_t run, uint32_t delayMs, uint32_t duration, bool pulses, uint32_t now) {
    const uint32_t proposed = now + delayMs;
    if (run != run_) {
      run_ = run;
      due_ = proposed;
      finished_ = false;
    } else if (!finished_ && afterOrAt(due_, proposed)) {
      // Repeated snapshots of the same run can never postpone its deadline.
      due_ = proposed;
    }
    duration_ = duration;
    pulses_ = pulses;
  }

  constexpr void clear() { *this = LocalCountdown(); }
  constexpr bool installed() const { return run_ != 0; }
  constexpr bool finished() const { return finished_; }
  constexpr bool pulses() const { return pulses_; }
  constexpr uint32_t finishedAt() const { return finishedAt_; }

  constexpr bool advance(uint32_t now) {
    if (!installed() || finished_ || !afterOrAt(now, due_)) return false;
    finishedAt_ = now;
    finished_ = true;
    return true;
  }

  constexpr uint32_t remaining(uint32_t now) const {
    return !installed() || finished_ || afterOrAt(now, due_) ? 0 : due_ - now;
  }

  constexpr uint32_t seconds(uint32_t now) const { return (remaining(now) + 999) / 1000; }

  constexpr uint16_t fraction(uint32_t now) const {
    return duration_ ? (uint64_t(remaining(now)) * 1000 + duration_ / 2) / duration_ : 0;
  }

 private:
  static constexpr bool afterOrAt(uint32_t now, uint32_t target) {
    // A countdown is at most 24 hours, well below half the millis() range.
    return uint32_t(now - target) < 0x80000000u;
  }

  uint64_t run_ = 0;
  uint32_t due_ = 0, duration_ = 0, finishedAt_ = 0;
  bool finished_ = false, pulses_ = false;
};

constexpr bool countdownTransitions() {
  LocalCountdown timer;
  const uint32_t start = UINT32_MAX - 400;
  timer.arm(1, 1000, 1000, true, start);
  timer.arm(1, 1000, 1000, true, start + 500);  // a stale heartbeat across rollover
  if (!timer.installed() || timer.remaining(start + 500) != 500 || timer.fraction(start + 500) != 500 ||
      timer.advance(start + 999) || !timer.advance(start + 1000) || !timer.finished()) return false;
  timer.arm(1, 3000, 3000, false, start + 1001);
  if (!timer.finished() || timer.advance(start + 4000) || timer.remaining(start + 4000)) return false;
  timer.arm(2, 3000, 3000, false, start + 4000);
  timer.arm(2, 500, 3000, false, start + 4100);
  if (timer.finished() || timer.advance(start + 4599) || !timer.advance(start + 4600)) return false;
  timer.clear();
  return !timer.installed() && !timer.finished();
}
static_assert(countdownTransitions(), "Local countdown must survive rollover and ignore stale snapshots");
