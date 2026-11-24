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

class SettleWatchTest {

    private static final long SECOND = 1_000_000_000L;

    @Test
    void settlesOnTheFrameThatCompletesTheQuietRun() {
        SettleWatch watch = new SettleWatch();
        watch.start(3, 10 * SECOND, 0L);

        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 1L));
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 2L));
        assertEquals(SettleWatch.Outcome.SETTLED, watch.onFrame(true, 3L));
        assertEquals(3, watch.frames());
        assertFalse(watch.isActive());
    }

    @Test
    void aBusyFrameRestartsTheQuietRun() {
        SettleWatch watch = new SettleWatch();
        watch.start(2, 10 * SECOND, 0L);

        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 1L));
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(false, 2L));
        assertEquals(0, watch.quietRun());
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 3L));
        assertEquals(SettleWatch.Outcome.SETTLED, watch.onFrame(true, 4L));
        assertEquals(4, watch.frames());
    }

    @Test
    void timesOutWhenTheSceneNeverGoesQuietAndKeepsTheRunItReached() {
        SettleWatch watch = new SettleWatch();
        watch.start(5, SECOND, 100L);

        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(false, 100L + SECOND / 2));
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 100L + SECOND - 1));
        assertEquals(SettleWatch.Outcome.TIMED_OUT, watch.onFrame(true, 100L + SECOND));
        assertEquals(2, watch.quietRun());
        assertEquals(SECOND, watch.elapsedNanos(100L + SECOND));
        assertFalse(watch.isActive());
    }

    @Test
    void theFrameThatCompletesTheRunSettlesEvenAtTheDeadline() {
        SettleWatch watch = new SettleWatch();
        watch.start(1, SECOND, 0L);

        assertEquals(SettleWatch.Outcome.SETTLED, watch.onFrame(true, 2 * SECOND));
    }

    @Test
    void anIdleOrCancelledWatchIgnoresFramesUntilRestarted() {
        SettleWatch watch = new SettleWatch();
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 1L));
        assertEquals(0, watch.frames());

        watch.start(1, SECOND, 0L);
        watch.cancel();
        assertEquals(SettleWatch.Outcome.WAITING, watch.onFrame(true, 1L));

        watch.start(1, SECOND, 5L);
        assertTrue(watch.isActive());
        assertEquals(SettleWatch.Outcome.SETTLED, watch.onFrame(true, 6L));
    }

    @Test
    void rejectsAWaitThatCouldNeverEnd() {
        SettleWatch watch = new SettleWatch();
        assertThrows(IllegalArgumentException.class, () -> watch.start(0, SECOND, 0L));
        assertThrows(IllegalArgumentException.class, () -> watch.start(1, 0L, 0L));
    }
}
