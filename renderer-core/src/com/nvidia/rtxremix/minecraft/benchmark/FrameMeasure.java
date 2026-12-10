/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

import java.util.Locale;
import java.util.function.Consumer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Answers {@code /rtx dev measure}: times the frames of a fixed span and replies
 * with how long they took.
 *
 * <p>The reply says when the game saw its window inactive, because the mod
 * then paces frames to its unfocused limit, and unless that is lifted the
 * times are the limit's, not the renderer's. The game cannot tell whether its window is the one in the
 * foreground of the desktop, which changes frame times as well: a window that
 * opened behind another counts as active here. The session tools report
 * that.</p>
 */
public final class FrameMeasure {
    private static final Logger LOGGER = LoggerFactory.getLogger(FrameMeasure.class);

    public static final int DEFAULT_SECONDS = 10;

    private final FrameTimeTally tally = new FrameTimeTally();
    private Consumer<String> reply;
    private int inactiveFrames;

    /** Starts a measurement, replacing one already running; {@code reply} receives the single result line. */
    public void start(int seconds, Consumer<String> reply) {
        this.reply = reply;
        this.inactiveFrames = 0;
        tally.start(seconds * 1_000_000_000L);
    }

    /** Called once per rendered frame on the render thread. */
    public void onFrameEnd(boolean windowActive) {
        if (!tally.isActive()) {
            return;
        }
        if (!windowActive) {
            inactiveFrames++;
        }
        if (!tally.onFrame(System.nanoTime())) {
            return;
        }
        String message = describe(tally, inactiveFrames);
        LOGGER.info(message);
        Consumer<String> target = reply;
        reply = null;
        if (target != null) {
            target.accept(message);
        }
    }

    /** Drops a measurement in progress without replying, when the world goes away. */
    public void cancel() {
        tally.cancel();
        reply = null;
    }

    /** The result line. The words before the colon are what a script matches on. */
    static String describe(FrameTimeTally tally, int inactiveFrames) {
        double mean = tally.meanMillis();
        return String.format(Locale.ROOT,
                "Measured %.1f s: %d frames, mean %.2f ms (%.0f fps), median %.2f ms, "
                        + "99th percentile %.2f ms, longest %.2f ms%s",
                tally.seconds(), tally.intervals(), mean, mean > 0.0 ? 1000.0 / mean : 0.0,
                tally.percentileMillis(0.5), tally.percentileMillis(0.99), tally.longestMillis(),
                inactiveFrames == 0
                        ? ""
                        : "; the game saw its window inactive for " + inactiveFrames
                                + " of the frames, where the unfocused frame-rate limit applies");
    }
}
