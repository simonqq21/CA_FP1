#pragma once

#include "actual_hw.h"
#include "baseline_hw.h"
#include "student_hw.h"

#ifndef HW_CONFIG_CHOICE
#define HW_CONFIG_CHOICE 2
#endif

#if HW_CONFIG_CHOICE == 0
using ActiveHWConfig = actual_hw::Config;
inline constexpr const char *kActiveHWName = "actual_hw";
#elif HW_CONFIG_CHOICE == 1
using ActiveHWConfig = baseline_hw::Config;
inline constexpr const char *kActiveHWName = "baseline_hw";
#elif HW_CONFIG_CHOICE == 2
using ActiveHWConfig = student_hw::Config;
inline constexpr const char *kActiveHWName = "student_hw";
#else
#error "Invalid HW_CONFIG_CHOICE. Use 0=actual, 1=baseline, 2=student."
#endif

static_assert(ActiveHWConfig::NUM_BUFS == 12,
              "HW config must keep NUM_BUFS = 12.");