/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.settings;

import org.junit.jupiter.api.Test;

import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RtxSettingTextTest {

    private final AtomicInteger framerate = new AtomicInteger(10);
    private final RtxSetting<Integer> framerateSetting = RtxSetting.ofInt(
            "framerate.unfocused", SettingGroup.FRAMERATE, "label", "tip", 10, 260, 10,
            framerate::get, framerate::set).withStep(10);

    private final AtomicBoolean sky = new AtomicBoolean(true);
    private final RtxSetting<Boolean> skySetting = RtxSetting.ofBool(
            "sky.enabled", SettingGroup.SKY, "label", "tip", true, sky::get, sky::set);

    private final AtomicReference<Double> exposure = new AtomicReference<>(0.5);
    private final RtxSetting<Double> exposureSetting = RtxSetting.ofFloat(
            "tonemap.exposure", SettingGroup.TONEMAPPING, "label", "tip", -2.0, 2.0, 0.5,
            exposure::get, exposure::set);

    @Test
    void aNumberAppliesThroughTheSettingsOwnStep() {
        RtxSettingText.apply(framerateSetting, "125");

        assertEquals(120, framerate.get());
        assertEquals("framerate.unfocused = 120 (default 10, range 10 to 260)",
                RtxSettingText.describe(framerateSetting));
    }

    @Test
    void minMaxAndDefaultNameTheEndsAndTheShippedValue() {
        RtxSettingText.apply(framerateSetting, "max");
        assertEquals(260, framerate.get());
        RtxSettingText.apply(framerateSetting, "MIN");
        assertEquals(10, framerate.get());
        RtxSettingText.apply(framerateSetting, "max");
        RtxSettingText.apply(framerateSetting, "default");
        assertEquals(10, framerate.get());
    }

    @Test
    void aSwitchTakesTrueOrFalse() {
        RtxSettingText.apply(skySetting, "off");
        assertFalse(sky.get());
        RtxSettingText.apply(skySetting, "true");
        assertTrue(sky.get());
        assertEquals("sky.enabled = true (default true)", RtxSettingText.describe(skySetting));
        assertEquals("sky.enabled is a switch: use true, false, or default",
                assertThrows(IllegalArgumentException.class, () -> RtxSettingText.apply(skySetting, "3"))
                        .getMessage());
    }

    @Test
    void aFractionAppliesAndIsDescribedWithItsRange() {
        RtxSettingText.apply(exposureSetting, "-1.25");

        assertEquals(-1.25, exposure.get());
        assertEquals("tonemap.exposure = -1.250 (default 0.5000, range -2.000 to 2.000)",
                RtxSettingText.describe(exposureSetting));
    }

    @Test
    void aValueOutsideTheRangeOrOfTheWrongKindChangesNothing() {
        assertEquals("framerate.unfocused must be between 10 and 260",
                assertThrows(IllegalArgumentException.class, () -> RtxSettingText.apply(framerateSetting, "5"))
                        .getMessage());
        assertEquals("framerate.unfocused takes a whole number",
                assertThrows(IllegalArgumentException.class, () -> RtxSettingText.apply(framerateSetting, "12.5"))
                        .getMessage());
        assertEquals("framerate.unfocused takes a number, default, min, or max; got 'fast'",
                assertThrows(IllegalArgumentException.class, () -> RtxSettingText.apply(framerateSetting, "fast"))
                        .getMessage());
        assertEquals(10, framerate.get());
    }
}
