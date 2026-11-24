/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

/**
 * Decides when a scene has settled: a run of consecutive quiet frames, or a
 * deadline, whichever comes first.
 *
 * <p>The watch owns only the count. Its caller says whether each frame was
 * quiet, which keeps this class free of Minecraft and testable on its own.</p>
 */
public final class SettleWatch {

    /** What one frame did to the watch. */
    public enum Outcome { WAITING, SETTLED, TIMED_OUT }

    private boolean active;
    private int quietFramesNeeded;
    private long startNanos;
    private long deadlineNanos;
    private int frames;
    private int quietRun;

    /** Starts, or restarts, a wait for {@code quietFramesNeeded} quiet frames in a row. */
    public void start(int quietFramesNeeded, long timeoutNanos, long nowNanos) {
        if (quietFramesNeeded < 1 || timeoutNanos < 1) {
            throw new IllegalArgumentException("quiet frames and timeout must be positive");
        }
        this.quietFramesNeeded = quietFramesNeeded;
        this.startNanos = nowNanos;
        this.deadlineNanos = nowNanos + timeoutNanos;
        this.frames = 0;
        this.quietRun = 0;
        this.active = true;
    }

    /** Accounts for one rendered frame. A settled or timed-out watch stops until restarted. */
    public Outcome onFrame(boolean quiet, long nowNanos) {
        if (!active) {
            return Outcome.WAITING;
        }
        frames++;
        quietRun = quiet ? quietRun + 1 : 0;
        if (quietRun >= quietFramesNeeded) {
            active = false;
            return Outcome.SETTLED;
        }
        if (nowNanos - deadlineNanos >= 0) {
            active = false;
            return Outcome.TIMED_OUT;
        }
        return Outcome.WAITING;
    }

    public void cancel() {
        active = false;
    }

    public boolean isActive() {
        return active;
    }

    /** Frames counted since the last start. */
    public int frames() {
        return frames;
    }

    /** Length of the current run of quiet frames. */
    public int quietRun() {
        return quietRun;
    }

    public long elapsedNanos(long nowNanos) {
        return nowNanos - startNanos;
    }
}
