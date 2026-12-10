/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FrameTimeTallyTest {

    private static final long MILLI = 1_000_000L;

    @Test
    void theFirstFrameOnlyMarksTheTimeAndTheSpanRunsFromIt() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(10 * MILLI);

        assertFalse(tally.onFrame(1_000 * MILLI));
        assertEquals(0, tally.intervals());
        assertFalse(tally.onFrame(1_004 * MILLI));
        assertFalse(tally.onFrame(1_008 * MILLI));
        assertTrue(tally.onFrame(1_012 * MILLI));

        assertEquals(3, tally.intervals());
        assertEquals(4.0, tally.meanMillis(), 1e-9);
        assertEquals(0.012, tally.seconds(), 1e-9);
        assertFalse(tally.isActive());
    }

    @Test
    void aFinishedOrIdleTallyIgnoresFramesUntilRestarted() {
        FrameTimeTally tally = new FrameTimeTally();
        assertFalse(tally.onFrame(5L));

        tally.start(MILLI);
        tally.onFrame(0L);
        assertTrue(tally.onFrame(2 * MILLI));
        assertFalse(tally.onFrame(4 * MILLI));
        assertEquals(1, tally.intervals());

        tally.start(MILLI);
        assertEquals(0, tally.intervals());
        tally.cancel();
        assertFalse(tally.onFrame(6 * MILLI));
    }

    @Test
    void percentilesComeFromTheSpreadOfIntervalsNotTheirMean() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(Long.MAX_VALUE);
        long now = 0L;
        tally.onFrame(now);
        // Ninety-eight frames of 3 ms, then one of 5 ms and one of 40 ms.
        for (int frame = 0; frame < 98; frame++) {
            tally.onFrame(now += 3 * MILLI);
        }
        tally.onFrame(now += 5 * MILLI);
        tally.onFrame(now += 40 * MILLI);

        assertEquals(100, tally.intervals());
        assertEquals(3.0, tally.percentileMillis(0.5), 0.05);
        assertEquals(5.0, tally.percentileMillis(0.99), 0.05);
        assertEquals(40.0, tally.percentileMillis(1.0), 0.05);
        assertEquals(40.0, tally.longestMillis(), 1e-9);
        assertEquals(3.0, tally.shortestMillis(), 1e-9);
        assertEquals(3.39, tally.meanMillis(), 1e-9);
    }

    @Test
    void aPercentileNeverLeavesTheRangeOfWhatWasSeen() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(Long.MAX_VALUE);
        tally.onFrame(0L);
        // 3.01 ms falls in a bucket whose middle is 3.025 ms.
        tally.onFrame(3_010_000L);
        tally.onFrame(6_020_000L);

        assertEquals(3.01, tally.percentileMillis(0.5), 1e-9);
    }

    @Test
    void anIntervalPastTheHistogramReportsTheLongestSeen() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(Long.MAX_VALUE);
        tally.onFrame(0L);
        tally.onFrame(900 * MILLI);

        assertEquals(900.0, tally.percentileMillis(0.99), 1e-9);
    }

    @Test
    void anEmptyTallyReadsAsZero() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(MILLI);

        assertEquals(0.0, tally.meanMillis());
        assertEquals(0.0, tally.percentileMillis(0.99));
        assertEquals(0.0, tally.shortestMillis());
    }

    @Test
    void rejectsASpanThatCouldNeverBeMeasured() {
        assertThrows(IllegalArgumentException.class, () -> new FrameTimeTally().start(0L));
    }

    @Test
    void theReplyLeadsWithTheWordsAScriptMatchesAndSaysWhenTheWindowWasInactive() {
        FrameTimeTally tally = new FrameTimeTally();
        tally.start(Long.MAX_VALUE);
        long now = 0L;
        tally.onFrame(now);
        for (int frame = 0; frame < 250; frame++) {
            tally.onFrame(now += 4 * MILLI);
        }

        assertEquals(
                "Measured 1.0 s: 250 frames, mean 4.00 ms (250 fps), median 4.00 ms, 99th percentile 4.00 ms, "
                        + "longest 4.00 ms",
                FrameMeasure.describe(tally, 0));
        assertTrue(FrameMeasure.describe(tally, 12).endsWith(
                "; the game saw its window inactive for 12 of the frames, "
                        + "where the unfocused frame-rate limit applies"));
    }
}
