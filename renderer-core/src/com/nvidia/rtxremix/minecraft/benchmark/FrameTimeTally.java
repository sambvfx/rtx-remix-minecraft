/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

import java.util.Arrays;

/**
 * Tallies the time between rendered frames over a fixed span, for
 * {@code /rtx dev measure}.
 *
 * <p>The first frame after {@link #start} only marks the time; every frame
 * after it adds the interval since the frame before. Intervals go into a
 * histogram of fixed size, so a measurement of any length allocates nothing
 * while it runs and a percentile is read to the width of one bucket.</p>
 */
public final class FrameTimeTally {

    /** Width of one histogram bucket. */
    static final long BUCKET_NANOS = 50_000L;
    /** Intervals of {@code BUCKETS * BUCKET_NANOS} and longer share the last bucket. */
    static final int BUCKETS = 4_000;

    private final int[] buckets = new int[BUCKETS + 1];
    private boolean active;
    private long spanNanos;
    private long firstFrameNanos;
    private long lastFrameNanos;
    private boolean marked;
    private int intervals;
    private long totalNanos;
    private long longestNanos;
    private long shortestNanos;

    /** Starts, or restarts, a measurement that ends once {@code spanNanos} have passed since its first frame. */
    public void start(long spanNanos) {
        if (spanNanos < 1) {
            throw new IllegalArgumentException("the span must be positive");
        }
        Arrays.fill(buckets, 0);
        this.spanNanos = spanNanos;
        this.marked = false;
        this.intervals = 0;
        this.totalNanos = 0;
        this.longestNanos = 0;
        this.shortestNanos = Long.MAX_VALUE;
        this.active = true;
    }

    public boolean isActive() {
        return active;
    }

    public void cancel() {
        active = false;
    }

    /** Accounts for one rendered frame; true on the frame that completes the measurement. */
    public boolean onFrame(long nowNanos) {
        if (!active) {
            return false;
        }
        if (!marked) {
            marked = true;
            firstFrameNanos = nowNanos;
            lastFrameNanos = nowNanos;
            return false;
        }
        long interval = Math.max(0L, nowNanos - lastFrameNanos);
        lastFrameNanos = nowNanos;
        intervals++;
        totalNanos += interval;
        longestNanos = Math.max(longestNanos, interval);
        shortestNanos = Math.min(shortestNanos, interval);
        buckets[(int) Math.min(BUCKETS, interval / BUCKET_NANOS)]++;
        if (nowNanos - firstFrameNanos >= spanNanos) {
            active = false;
            return true;
        }
        return false;
    }

    /** Frame intervals counted, one fewer than the frames seen. */
    public int intervals() {
        return intervals;
    }

    public double seconds() {
        return totalNanos / 1e9;
    }

    public double meanMillis() {
        return intervals == 0 ? 0.0 : totalNanos / 1e6 / intervals;
    }

    public double longestMillis() {
        return longestNanos / 1e6;
    }

    public double shortestMillis() {
        return intervals == 0 ? 0.0 : shortestNanos / 1e6;
    }

    /**
     * The interval that {@code fraction} of the frames did not exceed, to the
     * middle of its bucket and never outside the shortest and longest seen.
     */
    public double percentileMillis(double fraction) {
        if (intervals == 0) {
            return 0.0;
        }
        long rank = Math.max(1L, (long) Math.ceil(fraction * intervals));
        long seen = 0;
        for (int bucket = 0; bucket <= BUCKETS; bucket++) {
            seen += buckets[bucket];
            if (seen >= rank) {
                if (bucket == BUCKETS) {
                    return longestMillis();
                }
                long middle = bucket * BUCKET_NANOS + BUCKET_NANOS / 2;
                return Math.min(longestNanos, Math.max(shortestNanos, middle)) / 1e6;
            }
        }
        return longestMillis();
    }
}
