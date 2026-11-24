/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.benchmark;

/**
 * Tells whether a rendered image has stopped changing, from a coarse grid of
 * its brightness sampled once per frame.
 *
 * <p>A path-traced image keeps converging after its geometry is in place: a
 * placed block or a turned camera takes a second or two, and after the time
 * of day changes the whole picture goes on brightening or darkening for most
 * of a minute. None of that shows in the terrain pipeline, so a wait that
 * watches only geometry ends while the picture is still moving, and a capture
 * taken then differs from one taken later across most of the image.</p>
 *
 * <p>Each cell of the grid averages thousands of pixels, which removes
 * per-pixel noise. Every sample is compared with one from a span earlier, a
 * span being at least {@link #SPAN_NANOS} and, for a game running very
 * slowly, at least {@link #SPAN_FRAMES} frames. Three things are read from
 * that:</p>
 *
 * <ul>
 * <li>how many cells moved, and by how much on average, which shows anything
 * that changes quickly;</li>
 * <li>the trend, the signed change of the whole image averaged over the last
 * {@link #TREND_SPANS} spans. Noise and animation cancel in it and a slow
 * drift does not, so it shows the long tail after a change of lighting, which
 * moves every cell by less than its own noise;</li>
 * <li>whether the average movement has stopped shrinking, by comparing the
 * newer half of the last {@link #LEVEL_SPANS} spans with the older half.
 * Halves, because animation often comes in cycles of several seconds and
 * single spans then differ by half while the halves agree.</li>
 * </ul>
 *
 * <p>The image is {@link Verdict#STEADY} when almost no cell moves and there
 * is no trend. A scene with clouds, water or fire never gets there, so it is
 * {@link Verdict#LEVEL} once there is no trend and its movement has stopped
 * shrinking. The limits were set by capturing scenes at intervals after a
 * change and finding when captures stopped differing from later ones: with a
 * trend of 0.001 a second a tenth of the final image still differed, and
 * below 0.0003 nothing did.</p>
 */
public final class SteadyImageWatch {

    /** What the samples so far say about the image. */
    public enum Verdict {
        /** Too few samples to judge. */
        UNKNOWN,
        /** The image is moving, or brightening or darkening as a whole. */
        CHANGING,
        /** Almost nothing moves and the image as a whole holds its brightness. */
        STEADY,
        /** Something keeps moving, by an amount that has stopped shrinking, around a brightness that holds. */
        LEVEL
    }

    /** The shortest time a sample is compared across. */
    public static final long SPAN_NANOS = 1_000_000_000L;
    /** The fewest frames a sample is compared across. */
    public static final int SPAN_FRAMES = 10;
    /** A cell whose brightness moved by more than this over a span counts as changed; 1 is full white. */
    public static final float CELL_CHANGE = 0.004f;
    /** The share of changed cells a steady image may have. */
    public static final float STEADY_CHANGED_FRACTION = 0.02f;
    /** The mean movement of all cells over a span that a steady image may have. */
    public static final float STEADY_MEAN_CHANGE = 0.0015f;
    /** How many spans the trend is averaged over. */
    public static final int TREND_SPANS = 5;
    /** The largest change of the whole image's brightness per span, either way, that counts as no trend. */
    public static final float TREND_LIMIT = 0.0003f;
    /** How many spans the level test looks back over; it compares the newer half with the older. */
    public static final int LEVEL_SPANS = 10;
    /** The smaller half's average movement must be at least this share of the larger half's. */
    public static final float LEVEL_RATIO = 0.75f;

    private static final long STORE_INTERVAL_NANOS = 50_000_000L;
    private static final int HISTORY = 64;

    private final float[][] history = new float[HISTORY][];
    private final long[] times = new long[HISTORY];
    private final long[] frameNumbers = new long[HISTORY];
    private int newest = -1;
    private int stored;
    private int cells;
    private long frames;

    private boolean compared;
    private float changedFraction;
    private float largestChange;
    private float meanChange;
    private float signedChange;

    private final float[] spanMeans = new float[LEVEL_SPANS];
    private final float[] spanSigned = new float[TREND_SPANS];
    private int spansClosed;
    private double spanTotal;
    private int spanSamples;
    private boolean spanOpen;
    private long spanStartNanos;
    private long spanStartFrame;
    private boolean level;
    private float trend;

    /** Forgets every sample, so the next verdict needs its spans again. */
    public void reset() {
        newest = -1;
        stored = 0;
        frames = 0;
        compared = false;
        changedFraction = 0.0f;
        largestChange = 0.0f;
        meanChange = 0.0f;
        signedChange = 0.0f;
        spansClosed = 0;
        spanTotal = 0.0;
        spanSamples = 0;
        spanOpen = false;
        level = false;
        trend = 0.0f;
    }

    /**
     * Accounts for one frame's grid. The first {@code count} entries of
     * {@code brightness} are read and copied; the array stays the caller's.
     */
    public void onSample(float[] brightness, int count, long nowNanos) {
        if (count <= 0 || count > brightness.length) {
            throw new IllegalArgumentException("sample holds no cells");
        }
        if (count != cells) {
            reset();
            cells = count;
        }
        frames++;
        compare(brightness, nowNanos);
        if (compared) {
            accountForSpan(nowNanos);
        }
        if (newest < 0 || nowNanos - times[newest] >= STORE_INTERVAL_NANOS) {
            newest = (newest + 1) % HISTORY;
            if (history[newest] == null || history[newest].length != cells) {
                history[newest] = new float[cells];
            }
            System.arraycopy(brightness, 0, history[newest], 0, cells);
            times[newest] = nowNanos;
            frameNumbers[newest] = frames;
            stored = Math.min(stored + 1, HISTORY);
        }
    }

    private void compare(float[] brightness, long nowNanos) {
        compared = false;
        for (int back = 0; back < stored; back++) {
            int index = Math.floorMod(newest - back, HISTORY);
            if (nowNanos - times[index] < SPAN_NANOS || frames - frameNumbers[index] < SPAN_FRAMES) {
                continue;
            }
            float[] earlier = history[index];
            int changed = 0;
            float largest = 0.0f;
            float total = 0.0f;
            float signedTotal = 0.0f;
            for (int cell = 0; cell < cells; cell++) {
                float signed = brightness[cell] - earlier[cell];
                float change = Math.abs(signed);
                total += change;
                signedTotal += signed;
                if (change > largest) {
                    largest = change;
                }
                if (change > CELL_CHANGE) {
                    changed++;
                }
            }
            changedFraction = (float) changed / cells;
            largestChange = largest;
            meanChange = total / cells;
            signedChange = signedTotal / cells;
            compared = true;
            return;
        }
    }

    /**
     * Closes a span once it is long enough: records its average movement and
     * the image's signed change across it, then judges trend and level.
     */
    private void accountForSpan(long nowNanos) {
        if (!spanOpen) {
            spanOpen = true;
            spanStartNanos = nowNanos;
            spanStartFrame = frames;
        }
        spanTotal += meanChange;
        spanSamples++;
        if (nowNanos - spanStartNanos < SPAN_NANOS || frames - spanStartFrame < SPAN_FRAMES) {
            return;
        }
        spanMeans[spansClosed % LEVEL_SPANS] = (float) (spanTotal / spanSamples);
        // The comparison just made reaches back one span, so consecutive closes tile time without overlap.
        spanSigned[spansClosed % TREND_SPANS] = signedChange;
        spansClosed++;
        spanTotal = 0.0;
        spanSamples = 0;
        // The next span starts where this one ended, so spans tile time with no frame between them.
        spanStartNanos = nowNanos;
        spanStartFrame = frames;

        if (spansClosed >= TREND_SPANS) {
            float sum = 0.0f;
            for (float signed : spanSigned) {
                sum += signed;
            }
            trend = sum / TREND_SPANS;
        }
        if (spansClosed >= LEVEL_SPANS) {
            float newer = 0.0f;
            float older = 0.0f;
            for (int back = 0; back < LEVEL_SPANS; back++) {
                float mean = spanMeans[Math.floorMod(spansClosed - 1 - back, LEVEL_SPANS)];
                if (back < LEVEL_SPANS / 2) {
                    newer += mean;
                } else {
                    older += mean;
                }
            }
            // Shrinking movement is convergence and growing movement is a change in the scene; neither is level.
            level = Math.min(newer, older) >= LEVEL_RATIO * Math.max(newer, older);
        }
    }

    public Verdict verdict() {
        if (!compared || spansClosed < TREND_SPANS) {
            return Verdict.UNKNOWN;
        }
        if (Math.abs(trend) > TREND_LIMIT) {
            return Verdict.CHANGING;
        }
        if (changedFraction <= STEADY_CHANGED_FRACTION && meanChange <= STEADY_MEAN_CHANGE) {
            return Verdict.STEADY;
        }
        return level ? Verdict.LEVEL : Verdict.CHANGING;
    }

    /** Share of cells that changed over the last span, 0 to 1; meaningful once the verdict is known. */
    public float changedFraction() {
        return changedFraction;
    }

    /** The largest change of any one cell over the last span. */
    public float largestChange() {
        return largestChange;
    }

    /** The mean change of all cells over the last span. */
    public float meanChange() {
        return meanChange;
    }

    /**
     * How much the whole image brightened (positive) or darkened per span,
     * averaged over the last {@link #TREND_SPANS} spans.
     */
    public float trend() {
        return trend;
    }
}
