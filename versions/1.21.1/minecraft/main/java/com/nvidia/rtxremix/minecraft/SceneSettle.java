/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft;

import com.nvidia.rtxremix.minecraft.benchmark.BenchmarkController;
import com.nvidia.rtxremix.minecraft.benchmark.SettleWatch;
import com.nvidia.rtxremix.minecraft.terrain.ChunkManager;
import java.util.Locale;
import java.util.function.Consumer;
import net.minecraft.client.Minecraft;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Answers {@code /rtx settle}: watches rendered frames and reports once the
 * scene has been quiet for a run of them, or says what was still busy when the
 * wait ran out.
 *
 * <p>A frame is quiet when a world is showing with no load screen over it, the
 * terrain pipeline has nothing in flight and received no new column, and the
 * frame itself was not a long one. A long frame is how first-sight costs the
 * mod cannot see directly show up: a shader or acceleration structure the
 * runtime built on that frame. Long is judged against the shortest frame of
 * the wait as well as a fixed floor, because an unfocused window is paced to
 * a low frame rate and every one of its frames would otherwise count.</p>
 */
public final class SceneSettle {
    private static final Logger LOGGER = LoggerFactory.getLogger(SceneSettle.class);

    public static final int DEFAULT_QUIET_FRAMES = 60;
    public static final int DEFAULT_TIMEOUT_SECONDS = 60;
    /** A frame at least this long, and twice the shortest frame of the wait, counts as busy. */
    private static final long SLOW_FRAME_NANOS = 100_000_000L;

    private final SettleWatch watch = new SettleWatch();
    private Consumer<String> reply;
    private int quietFramesNeeded;
    private int lastColumns = -1;
    private long slowFrames;
    private long shortestFrameNanos;

    /** Starts a wait, replacing one already running; {@code reply} receives the single result line. */
    public void start(int quietFrames, int timeoutSeconds, Consumer<String> reply) {
        this.reply = reply;
        this.quietFramesNeeded = quietFrames;
        this.lastColumns = -1;
        this.slowFrames = 0;
        this.shortestFrameNanos = Long.MAX_VALUE;
        watch.start(quietFrames, timeoutSeconds * 1_000_000_000L, System.nanoTime());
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

        long now = System.nanoTime();
        SettleWatch.Outcome outcome = watch.onFrame(worldShowing && terrainIdle && !slow, now);
        if (outcome == SettleWatch.Outcome.WAITING) {
            return;
        }
        double seconds = watch.elapsedNanos(now) / 1_000_000_000.0;
        String message;
        if (outcome == SettleWatch.Outcome.SETTLED) {
            message = String.format(Locale.ROOT,
                    "Scene settled: %d quiet frames after %d frames (%.1f s, %.0f fps); %d columns, %d slow frames",
                    quietFramesNeeded, watch.frames(), seconds, watch.frames() / Math.max(seconds, 1e-3),
                    terrain != null ? terrain.columns() : 0, slowFrames);
        } else {
            message = String.format(Locale.ROOT,
                    "Scene NOT settled after %.1f s and %d frames (%.0f fps): world showing %b, pending builds %d, "
                            + "ready meshes %d, capture queue %d, columns missing geometry %d, "
                            + "columns changed %b, last frame %.0f ms, slow frames %d, quiet run %d of %d",
                    seconds, watch.frames(), watch.frames() / Math.max(seconds, 1e-3), worldShowing,
                    terrain != null ? terrain.pendingBuilds() : 0,
                    terrain != null ? terrain.readyMeshes() : 0,
                    terrain != null ? terrain.captureQueue() : 0,
                    terrain != null ? terrain.columnsMissingGeometry() : 0,
                    columnsChanged, fullFrameNanos / 1_000_000.0, slowFrames, watch.quietRun(), quietFramesNeeded);
        }
        LOGGER.info(message);
        Consumer<String> target = reply;
        reply = null;
        if (target != null) {
            target.accept(message);
        }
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
