/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft;

import com.nvidia.rtxremix.core.HostGraphicsIntegration;
import com.nvidia.rtxremix.minecraft.benchmark.BenchmarkController;
import com.nvidia.rtxremix.minecraft.benchmark.SettleWatch;
import com.nvidia.rtxremix.minecraft.benchmark.SteadyImageWatch;
import com.nvidia.rtxremix.minecraft.terrain.ChunkManager;
import java.util.Locale;
import java.util.function.Consumer;
import net.minecraft.client.Minecraft;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Answers {@code /rtx dev settle}: watches rendered frames and reports once the
 * scene has been quiet for a run of them, or says what was still busy when the
 * wait ran out.
 *
 * <p>A frame is quiet when a world is showing with no load screen over it, the
 * terrain pipeline has nothing in flight and received no new column, the
 * frame itself was not a long one, and the image has stopped changing. A long
 * frame is how first-sight costs the mod cannot see directly show up: a shader
 * or acceleration structure the runtime built on that frame. Long is judged
 * against the shortest frame of the wait as well as a fixed floor, because an
 * unfocused window is paced to a low frame rate and every one of its frames
 * would otherwise count.</p>
 *
 * <p>The image is watched because a path-traced picture keeps converging
 * after its geometry is in place, for most of a minute after the time of day
 * changes, and a capture taken meanwhile differs from one taken later.
 * {@link SteadyImageWatch} judges it from a coarse grid of the output's
 * brightness that the host samples while a wait is running. A host that
 * cannot sample its output leaves the image out of the wait, and the reply
 * says so.</p>
 */
public final class SceneSettle {
    private static final Logger LOGGER = LoggerFactory.getLogger(SceneSettle.class);

    public static final int DEFAULT_QUIET_FRAMES = 60;
    public static final int DEFAULT_TIMEOUT_SECONDS = 60;
    /** A frame at least this long, and twice the shortest frame of the wait, counts as busy. */
    private static final long SLOW_FRAME_NANOS = 100_000_000L;

    /** Logs the image watch's numbers four times a second during a wait, for tuning its thresholds. */
    private static final boolean TRACE = Boolean.getBoolean("rtxremix.debug.settleTrace");

    private final SettleWatch watch = new SettleWatch();
    private final SteadyImageWatch image = new SteadyImageWatch();
    private final float[] outputSampleCells = new float[HostGraphicsIntegration.MAX_OUTPUT_SAMPLE_CELLS];
    /** Whether this frame's output reached {@link #image}; cleared at the end of each frame. */
    private boolean imageSampled;
    /** False once the host has said it cannot sample its output; the image is then not part of any wait. */
    private boolean imageSupported = true;
    /** Whether this wait includes the image; a caller may ask for the geometry alone. */
    private boolean watchImage = true;
    private long lastTraceNanos;
    private Consumer<String> reply;
    private int quietFramesNeeded;
    private int lastColumns = -1;
    private long slowFrames;
    private long shortestFrameNanos;

    /** Starts a wait, replacing one already running; {@code reply} receives the single result line. */
    public void start(int quietFrames, int timeoutSeconds, boolean watchImage, Consumer<String> reply) {
        this.reply = reply;
        this.watchImage = watchImage;
        this.quietFramesNeeded = quietFrames;
        this.lastColumns = -1;
        this.slowFrames = 0;
        this.shortestFrameNanos = Long.MAX_VALUE;
        this.imageSampled = false;
        image.reset();
        watch.start(quietFrames, timeoutSeconds * 1_000_000_000L, System.nanoTime());
    }

    /** True while a wait is running and the host can sample its output for it. */
    public boolean wantsOutputSample() {
        return watch.isActive() && watchImage && imageSupported;
    }

    /** The array the host fills for {@link #onOutputSample}. */
    public float[] outputSampleCells() {
        return outputSampleCells;
    }

    /** Takes this frame's output grid, as {@link HostGraphicsIntegration#sampleOutputBrightness} returned it. */
    public void onOutputSample(int cells) {
        if (cells < 0) {
            imageSupported = false;
        } else if (cells > 0) {
            image.onSample(outputSampleCells, cells, System.nanoTime());
            imageSampled = true;
        }
    }

    /** Called once per rendered frame on the render thread, with that frame's full duration. */
    public void onFrameEnd(RemixRenderer renderer, long fullFrameNanos) {
        if (!watch.isActive()) {
            return;
        }
        Minecraft client = Minecraft.getInstance();
        ChunkManager.TerrainDiagnostics terrain = renderer.getChunkManager() != null
                ? renderer.getChunkManager().getTerrainDiagnostics()
                : null;
        boolean worldShowing = client.level != null && client.player != null && !isWorldLoadScreen(client);
        boolean columnsChanged = terrain != null && terrain.columns() != lastColumns;
        if (terrain != null) {
            lastColumns = terrain.columns();
        }
        boolean terrainIdle = terrain == null
                || (!columnsChanged
                        && terrain.pendingBuilds() == 0
                        && terrain.readyMeshes() == 0
                        && terrain.captureQueue() == 0
                        && terrain.columnsMissingGeometry() == 0);
        shortestFrameNanos = Math.min(shortestFrameNanos, fullFrameNanos);
        boolean slow = fullFrameNanos >= SLOW_FRAME_NANOS && fullFrameNanos >= 2 * shortestFrameNanos;
        if (slow) {
            slowFrames++;
        }

        // A frame with no sample is one Remix did not write; the image is then not known to be steady.
        SteadyImageWatch.Verdict verdict = imageSampled ? image.verdict() : SteadyImageWatch.Verdict.UNKNOWN;
        // With path tracing switched off there is no Remix image to watch.
        boolean imageWatched = watchImage && imageSupported && MinecraftRuntime.isRtxEnabled();
        boolean imageSteady = !imageWatched
                || verdict == SteadyImageWatch.Verdict.STEADY
                || verdict == SteadyImageWatch.Verdict.LEVEL;
        imageSampled = false;

        long now = System.nanoTime();
        if (TRACE && now - lastTraceNanos >= 250_000_000L) {
            lastTraceNanos = now;
            LOGGER.info(String.format(Locale.ROOT,
                    "settle trace: t=%.2f frames=%d terrainIdle=%b slow=%b image=%s "
                            + "changed=%.4f largest=%.5f mean=%.6f trend=%.6f",
                    watch.elapsedNanos(now) / 1e9, watch.frames(), terrainIdle, slow, verdict,
                    image.changedFraction(), image.largestChange(), image.meanChange(), image.trend()));
        }
        SettleWatch.Outcome outcome = watch.onFrame(worldShowing && terrainIdle && !slow && imageSteady, now);
        if (outcome == SettleWatch.Outcome.WAITING) {
            return;
        }
        double seconds = watch.elapsedNanos(now) / 1_000_000_000.0;
        String message;
        if (outcome == SettleWatch.Outcome.SETTLED) {
            message = String.format(Locale.ROOT,
                    "Scene settled: %d quiet frames after %d frames (%.1f s, %.0f fps); %d columns, %d slow frames; %s",
                    quietFramesNeeded, watch.frames(), seconds, watch.frames() / Math.max(seconds, 1e-3),
                    terrain != null ? terrain.columns() : 0, slowFrames, describeImage(verdict, imageWatched));
        } else {
            message = String.format(Locale.ROOT,
                    "Scene NOT settled after %.1f s and %d frames (%.0f fps): world showing %b, pending builds %d, "
                            + "ready meshes %d, capture queue %d, columns missing geometry %d, "
                            + "columns changed %b, last frame %.0f ms, slow frames %d, quiet run %d of %d; %s",
                    seconds, watch.frames(), watch.frames() / Math.max(seconds, 1e-3), worldShowing,
                    terrain != null ? terrain.pendingBuilds() : 0,
                    terrain != null ? terrain.readyMeshes() : 0,
                    terrain != null ? terrain.captureQueue() : 0,
                    terrain != null ? terrain.columnsMissingGeometry() : 0,
                    columnsChanged, fullFrameNanos / 1_000_000.0, slowFrames, watch.quietRun(), quietFramesNeeded,
                    describeImage(verdict, imageWatched));
        }
        LOGGER.info(message);
        Consumer<String> target = reply;
        reply = null;
        if (target != null) {
            target.accept(message);
        }
    }

    /** The image part of a reply. The words before the colon are what a script matches on. */
    private String describeImage(SteadyImageWatch.Verdict verdict, boolean imageWatched) {
        if (!imageWatched) {
            return "image not watched";
        }
        return switch (verdict) {
            case STEADY -> "image steady";
            case LEVEL -> String.format(Locale.ROOT,
                    "image level, not still: %.0f%% of it keeps moving by a steady amount, as animated content does",
                    image.changedFraction() * 100.0f);
            case CHANGING -> Math.abs(image.trend()) > SteadyImageWatch.TREND_LIMIT
                    ? String.format(Locale.ROOT,
                            "image still %s as a whole, by %.4f a second",
                            image.trend() > 0.0f ? "brightening" : "darkening", Math.abs(image.trend()))
                    : String.format(Locale.ROOT,
                            "image still changing: %.0f%% of it moved in the last second, mean change %.4f",
                            image.changedFraction() * 100.0f, image.meanChange());
            case UNKNOWN -> "image not yet judged";
        };
    }

    /** Drops a wait in progress without replying, when the world goes away. */
    public void cancel() {
        watch.cancel();
        reply = null;
    }

    private static boolean isWorldLoadScreen(Minecraft client) {
        if (client.screen == null) {
            return false;
        }
        return BenchmarkController.isWorldLoadScreenName(client.screen.getClass().getSimpleName());
    }
}
