/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft;

import com.nvidia.rtxremix.minecraft.camera.ScreenProjection;
import com.nvidia.rtxremix.minecraft.light.BlockLightRuleManager;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.client.renderer.block.model.BakedQuad;
import net.minecraft.client.resources.model.BakedModel;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.util.RandomSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.LightLayer;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

/**
 * Answers {@code /rtx dev probe}: names what the game world has under a point of
 * the image.
 *
 * <p>The ray leaves the camera Remix was last given and stops at the first
 * block outline, fluid, or entity bounding box. That is the game's world, not
 * the rendered picture: particles, clouds, the hand, and anything the renderer
 * drew differently from the game's own shapes are not found, and glass stops
 * the ray although the picture shows what is behind it. Runs on the render
 * thread, which is the only one that may read client light while capture is
 * on.</p>
 */
final class ScreenProbe {
    /** How far the ray goes, in blocks. */
    static final double REACH = 256.0;
    private static final int MAX_TEXTURES = 6;

    private ScreenProbe() {
    }

    static List<String> probe(ScreenProjection view, double u, double v) {
        Minecraft client = Minecraft.getInstance();
        ClientLevel level = client.level;
        LocalPlayer player = client.player;
        if (level == null || player == null || !view.isSet()) {
            return List.of("Probe did NOT run: no world has been rendered yet");
        }
        double[] direction = view.ray(u, v);
        Vec3 from = new Vec3(view.x(), view.y(), view.z());
        Vec3 to = from.add(direction[0] * REACH, direction[1] * REACH, direction[2] * REACH);
        BlockHitResult block = level.clip(
                new ClipContext(from, to, ClipContext.Block.OUTLINE, ClipContext.Fluid.ANY, player));
        boolean blockHit = block.getType() != HitResult.Type.MISS;
        double blockDistance = blockHit ? block.getLocation().distanceTo(from) : REACH;
        Vec3 end = from.add(direction[0] * blockDistance, direction[1] * blockDistance, direction[2] * blockDistance);

        // In first person the camera sits inside the player, who is not in the picture.
        Entity hidden = client.options.getCameraType().isFirstPerson() ? client.getCameraEntity() : null;
        Entity nearest = null;
        double nearestDistance = blockDistance;
        for (Entity entity : level.getEntities(
                (Entity) null, new AABB(from, end).inflate(1.0), candidate -> candidate != hidden && !candidate.isSpectator())) {
            AABB box = entity.getBoundingBox();
            Optional<Vec3> hit = box.clip(from, end);
            double distance = box.contains(from) ? 0.0 : hit.map(from::distanceTo).orElse(Double.NaN);
            if (distance < nearestDistance) {
                nearest = entity;
                nearestDistance = distance;
            }
        }

        String at = String.format(Locale.ROOT, "Probe at %.3f, %.3f: ", u, v);
        List<String> lines = new ArrayList<>();
        if (nearest != null) {
            describeEntity(lines, at, nearest, nearestDistance, view);
        } else if (blockHit) {
            describeBlock(lines, at, level, block, blockDistance, view);
        } else {
            lines.add(at + String.format(Locale.ROOT, "nothing within %.0f blocks", REACH));
        }
        return lines;
    }

    private static void describeBlock(
            List<String> lines, String at, ClientLevel level, BlockHitResult hit, double distance, ScreenProjection view) {
        BlockPos pos = hit.getBlockPos();
        BlockState state = level.getBlockState(pos);
        Direction face = hit.getDirection();
        lines.add(at + String.format(Locale.ROOT, "block %s at %d %d %d, %s face, %.2f blocks away",
                BlockStateParser.serialize(state), pos.getX(), pos.getY(), pos.getZ(), face.getName(), distance));
        FluidState fluid = level.getFluidState(pos);
        if (!fluid.isEmpty()) {
            lines.add("  fluid " + BuiltInRegistries.FLUID.getKey(fluid.getType()));
        }
        BlockPos outside = pos.relative(face);
        lines.add(String.format(Locale.ROOT,
                "  light in front of the face: block %d, sky %d; the block emits %d; mod light rule: %s",
                level.getBrightness(LightLayer.BLOCK, outside), level.getBrightness(LightLayer.SKY, outside),
                state.getLightEmission(), BlockLightRuleManager.hasMatchingRules(state) ? "yes" : "no"));
        Set<String> textures = faceTextures(state, pos, face);
        if (!textures.isEmpty()) {
            lines.add("  textures on that face: " + String.join(", ", textures));
        }
        addRegion(lines, view.projectBox(
                pos.getX(), pos.getY(), pos.getZ(), pos.getX() + 1.0, pos.getY() + 1.0, pos.getZ() + 1.0));
    }

    /** The sprites of the quads the block's model draws on a face, and of those it draws whatever the face. */
    private static Set<String> faceTextures(BlockState state, BlockPos pos, Direction face) {
        Set<String> names = new LinkedHashSet<>();
        BakedModel model = Minecraft.getInstance().getBlockRenderer().getBlockModel(state);
        RandomSource random = RandomSource.create();
        for (Direction side : new Direction[] {face, null}) {
            // Vanilla seeds the model's random from the position before each query.
            random.setSeed(state.getSeed(pos));
            for (BakedQuad quad : model.getQuads(state, side, random)) {
                if (quad.getSprite() != null && names.size() < MAX_TEXTURES) {
                    names.add(quad.getSprite().contents().name().toString());
                }
            }
        }
        return names;
    }

    private static void describeEntity(
            List<String> lines, String at, Entity entity, double distance, ScreenProjection view) {
        lines.add(at + String.format(Locale.ROOT, "entity %s (id %d) at %.2f %.2f %.2f, %.2f blocks away",
                BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType()), entity.getId(),
                entity.getX(), entity.getY(), entity.getZ(), distance));
        if (entity instanceof LivingEntity living) {
            ItemStack main = living.getMainHandItem();
            ItemStack off = living.getOffhandItem();
            if (!main.isEmpty() || !off.isEmpty()) {
                lines.add("  holding " + describeItem(main) + ", off hand " + describeItem(off));
            }
        }
        AABB box = entity.getBoundingBox();
        addRegion(lines, view.projectBox(box.minX, box.minY, box.minZ, box.maxX, box.maxY, box.maxZ));
    }

    private static String describeItem(ItemStack stack) {
        return stack.isEmpty() ? "nothing" : BuiltInRegistries.ITEM.getKey(stack.getItem()).toString();
    }

    private static void addRegion(List<String> lines, ScreenProjection.Region region) {
        if (region != null) {
            lines.add("  its box covers region " + region.asArgument() + " of the image"
                    + (region.whole() ? "" : ", cut off at the image's edge or the camera"));
        }
    }
}
