#pragma once

#include <Preferences.h>

void beginPrismUpdates(Preferences &settings);
bool handlePrismUpdateUsb(const String &line, Preferences &settings);
void pollPrismUpdates();
