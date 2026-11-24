/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SteadyImageWatchTest {

    private static final long SECOND = 1_000_000_000L;
    private static final int CELLS = 200;
    /** 120 frames a second. */
    private static final long FRAME = SECOND / 120;

    /** The brightness of one cell on one frame. */
    @FunctionalInterface
    private interface Scene {
        double brightness(int frame, int cell);
    }

    private final SteadyImageWatch watch = new SteadyImageWatch();
    private final float[] grid = new float[CELLS];
    private long now;
    private int frame;

    private void run(double seconds, long frameNanos, Scene scene) {
        long end = now + (long) (seconds * SECOND);
        while (now < end) {
            for (int cell = 0; cell < CELLS; cell++) {
                grid[cell] = (float) scene.brightness(frame, cell);
            }
            watch.onSample(grid, CELLS, now);
            now += frameNanos;
            frame++;
        }
    }

    /** A still image: every cell its own grey. */
    private static double still(int cell) {
        return 0.2 + cell * 0.001;
    }

    /** Clouds or fire: every cell swings for ever by the same amount, each on its own beat. */
    private static double swinging(int frame, int cell) {
        return 0.5 + 0.05 * Math.sin(frame / 37.0 + cell * 1.7);
    }

    @Test
    void nothingIsKnownUntilTheTrendHasItsSpans() {
        run(5.5, FRAME, (f, cell) -> still(cell));

        assertEquals(SteadyImageWatch.Verdict.UNKNOWN, watch.verdict());

        run(1.0, FRAME, (f, cell) -> still(cell));

        assertEquals(SteadyImageWatch.Verdict.STEADY, watch.verdict());
        assertEquals(0.0f, watch.changedFraction());
        assertEquals(0.0f, watch.trend());
    }

    @Test
    void anImageThatKeepsBrighteningIsChangingUntilItStops() {
        // After the time of day changes: brightness closes on its final value with a ten second time constant.
        Scene adapting = (f, cell) -> still(cell) + 0.3 * (1.0 - Math.exp(-f / (10.0 * 120)));
        run(7.0, FRAME, adapting);

        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());
        assertEquals(1.0f, watch.changedFraction());
        assertTrue(watch.trend() > 0.0f);

        run(90.0, FRAME, adapting);

        assertEquals(SteadyImageWatch.Verdict.STEADY, watch.verdict());
    }

    @Test
    void aDriftTooSlowToMoveAnyCellPastItsLimitIsStillATrend() {
        // The long tail of that: 0.001 a second, a quarter of what counts as a changed cell.
        run(8.0, FRAME, (f, cell) -> still(cell) - 0.001 * f / 120.0);

        assertEquals(0.0f, watch.changedFraction());
        assertTrue(watch.meanChange() < SteadyImageWatch.STEADY_MEAN_CHANGE);
        assertTrue(watch.trend() < -SteadyImageWatch.TREND_LIMIT);
        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());
    }

    @Test
    void movementThatNeverShrinksBecomesLevel() {
        run(8.0, FRAME, SteadyImageWatchTest::swinging);

        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());

        run(8.0, FRAME, SteadyImageWatchTest::swinging);

        assertEquals(SteadyImageWatch.Verdict.LEVEL, watch.verdict());
        assertTrue(watch.changedFraction() > SteadyImageWatch.STEADY_CHANGED_FRACTION);
    }

    @Test
    void movementThatComesAndGoesInCyclesIsLevel() {
        // Flowing water: the movement swells and fades every six and a half seconds, so single seconds
        // differ by more than half while five seconds and the five before them agree.
        run(16.0, FRAME, (f, cell) -> 0.5
                + 0.05 * (1.0 + 0.4 * Math.sin(2.0 * Math.PI * f / (6.5 * 120))) * Math.sin(f / 37.0 + cell * 1.7));

        assertEquals(SteadyImageWatch.Verdict.LEVEL, watch.verdict());
    }

    @Test
    void movementThatIsDyingAwayIsNotLevel() {
        // A lit region converging: cells swing less and less around a brightness that holds.
        run(14.0, FRAME, (f, cell) -> 0.5 + 0.2 * Math.exp(-f / (6.0 * 120)) * Math.sin(f / 37.0 + cell * 1.7));

        assertEquals(0.0f, watch.trend(), SteadyImageWatch.TREND_LIMIT);
        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());
    }

    @Test
    void aChangeDuringLevelMovementIsNotLevel() {
        run(16.0, FRAME, SteadyImageWatchTest::swinging);
        assertEquals(SteadyImageWatch.Verdict.LEVEL, watch.verdict());
        int changedAt = frame;

        // The scene changes: a large step that then converges.
        run(4.0, FRAME, (f, cell) -> swinging(f, cell) + 0.4 * (1.0 - Math.exp(-(f - changedAt) / 240.0)));

        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());
    }

    @Test
    void levelMovementAroundADriftingBrightnessIsNotLevel() {
        // Animated content while the whole image is still brightening.
        run(20.0, FRAME, (f, cell) -> swinging(f, cell) + 0.001 * f / 120.0);

        assertEquals(SteadyImageWatch.Verdict.CHANGING, watch.verdict());
    }

    @Test
    void aSlowFrameRateIsComparedAcrossAsManyFrames() {
        // Four frames a second: one second holds too few frames to compare, so a span is ten frames,
        // two and a half seconds, and the trend needs five of them after the first comparison.
        long slowFrame = SECOND / 4;
        run(14.0, slowFrame, (f, cell) -> still(cell));

        assertEquals(SteadyImageWatch.Verdict.UNKNOWN, watch.verdict());

        run(2.0, slowFrame, (f, cell) -> still(cell));

        assertEquals(SteadyImageWatch.Verdict.STEADY, watch.verdict());
    }

    @Test
    void aGridOfAnotherSizeStartsOver() {
        run(7.0, FRAME, (f, cell) -> still(cell));
        assertEquals(SteadyImageWatch.Verdict.STEADY, watch.verdict());

        watch.onSample(new float[] {0.1f, 0.2f}, 2, now);

        assertEquals(SteadyImageWatch.Verdict.UNKNOWN, watch.verdict());
    }

    @Test
    void resetForgetsWhatWasSeen() {
        run(7.0, FRAME, (f, cell) -> still(cell));
        assertNotEquals(SteadyImageWatch.Verdict.UNKNOWN, watch.verdict());

        watch.reset();

        assertEquals(SteadyImageWatch.Verdict.UNKNOWN, watch.verdict());
    }

    @Test
    void anEmptySampleIsRejected() {
        assertThrows(IllegalArgumentException.class, () -> watch.onSample(grid, 0, 0L));
        assertThrows(IllegalArgumentException.class, () -> watch.onSample(grid, CELLS + 1, 0L));
    }
}
