/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.camera;

import java.util.Locale;

/**
 * Where a world position falls in the rendered image, and the ray that leaves
 * the camera through a point of it.
 *
 * <p>Holds the camera the renderer last gave Remix: a position, Minecraft's
 * yaw and pitch, a vertical field of view and an aspect ratio, with the same
 * forward, right and up vectors. Image positions are fractions, {@code 0, 0}
 * at the top left and {@code 1, 1} at the bottom right, which is how the
 * capture tools name a region. Nothing here knows what is in front of what:
 * a position behind a wall still has a place in the image.</p>
 *
 * <p>The instance is reused from frame to frame, so setting it allocates
 * nothing.</p>
 */
public final class ScreenProjection {

    /** The near plane the renderer gives Remix. */
    public static final double NEAR = 0.05;

    private boolean set;
    private double x;
    private double y;
    private double z;
    private double forwardX;
    private double forwardY;
    private double forwardZ;
    private double rightX;
    private double rightZ;
    private double upX;
    private double upY;
    private double upZ;
    private double tanHalfY;
    private double tanHalfX;

    /** A point of the image and how far in front of the camera it lies; {@code depth} below {@link #NEAR} is behind it. */
    public record Point(double u, double v, double depth) {
        public boolean inFront() {
            return depth >= NEAR;
        }

        public boolean inImage() {
            return inFront() && u >= 0.0 && u <= 1.0 && v >= 0.0 && v <= 1.0;
        }
    }

    /**
     * The part of the image a box covers, clipped to the image, and the
     * distances from the camera to its nearest and farthest points.
     * {@code whole} is false when some of the box lies outside the image or
     * behind the camera.
     */
    public record Region(
            double left, double top, double right, double bottom, double nearest, double farthest, boolean whole) {
        /** As the capture tools take a region: left, top, right, bottom, rounded outwards to a thousandth. */
        public String asArgument() {
            return String.format(Locale.ROOT, "%.3f,%.3f,%.3f,%.3f",
                    Math.floor(left * 1000.0) / 1000.0, Math.floor(top * 1000.0) / 1000.0,
                    Math.ceil(right * 1000.0) / 1000.0, Math.ceil(bottom * 1000.0) / 1000.0);
        }
    }

    /** Takes the camera of one frame. */
    public void set(double x, double y, double z, float yawDegrees, float pitchDegrees, double fovYDegrees, double aspect) {
        double yaw = Math.toRadians(-yawDegrees);
        double pitch = Math.toRadians(pitchDegrees);
        this.x = x;
        this.y = y;
        this.z = z;
        forwardX = Math.sin(yaw) * Math.cos(pitch);
        forwardY = -Math.sin(pitch);
        forwardZ = Math.cos(yaw) * Math.cos(pitch);
        rightX = -Math.cos(yaw);
        rightZ = Math.sin(yaw);
        // right x forward, with right.y = 0.
        upX = -rightZ * forwardY;
        upY = rightZ * forwardX - rightX * forwardZ;
        upZ = rightX * forwardY;
        tanHalfY = Math.tan(Math.toRadians(fovYDegrees) / 2.0);
        tanHalfX = tanHalfY * aspect;
        set = true;
    }

    /** False until a frame has set the camera. */
    public boolean isSet() {
        return set;
    }

    public double x() {
        return x;
    }

    public double y() {
        return y;
    }

    public double z() {
        return z;
    }

    /** Where a world position falls in the image. Behind the camera, {@code u} and {@code v} are not a number. */
    public Point project(double px, double py, double pz) {
        double dx = px - x;
        double dy = py - y;
        double dz = pz - z;
        double depth = dx * forwardX + dy * forwardY + dz * forwardZ;
        if (depth < NEAR) {
            return new Point(Double.NaN, Double.NaN, depth);
        }
        double across = dx * rightX + dz * rightZ;
        double upward = dx * upX + dy * upY + dz * upZ;
        return new Point(0.5 + across / depth / (2.0 * tanHalfX), 0.5 - upward / depth / (2.0 * tanHalfY), depth);
    }

    /** The part of the image an axis-aligned box covers, or null when none of it is in the image. */
    public Region projectBox(double x1, double y1, double z1, double x2, double y2, double z2) {
        double minX = Math.min(x1, x2);
        double minY = Math.min(y1, y2);
        double minZ = Math.min(z1, z2);
        double maxX = Math.max(x1, x2);
        double maxY = Math.max(y1, y2);
        double maxZ = Math.max(z1, z2);
        double[] bounds = {Double.POSITIVE_INFINITY, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY,
                Double.NEGATIVE_INFINITY};
        boolean crossesCamera = false;
        // Each corner, and the three edges that leave it towards higher coordinates.
        for (int corner = 0; corner < 8; corner++) {
            double cx = (corner & 1) == 0 ? minX : maxX;
            double cy = (corner & 2) == 0 ? minY : maxY;
            double cz = (corner & 4) == 0 ? minZ : maxZ;
            for (int axis = 0; axis < 3; axis++) {
                if ((corner & (1 << axis)) != 0) {
                    continue;
                }
                crossesCamera |= extendByEdge(bounds, cx, cy, cz,
                        axis == 0 ? maxX : cx, axis == 1 ? maxY : cy, axis == 2 ? maxZ : cz);
            }
        }
        if (bounds[0] > 1.0 || bounds[2] < 0.0 || bounds[1] > 1.0 || bounds[3] < 0.0) {
            return null;
        }
        boolean whole = !crossesCamera && bounds[0] >= 0.0 && bounds[1] >= 0.0 && bounds[2] <= 1.0 && bounds[3] <= 1.0;
        double nearX = Math.max(minX, Math.min(maxX, x)) - x;
        double nearY = Math.max(minY, Math.min(maxY, y)) - y;
        double nearZ = Math.max(minZ, Math.min(maxZ, z)) - z;
        double farX = Math.max(Math.abs(minX - x), Math.abs(maxX - x));
        double farY = Math.max(Math.abs(minY - y), Math.abs(maxY - y));
        double farZ = Math.max(Math.abs(minZ - z), Math.abs(maxZ - z));
        return new Region(
                Math.max(0.0, bounds[0]), Math.max(0.0, bounds[1]), Math.min(1.0, bounds[2]), Math.min(1.0, bounds[3]),
                Math.sqrt(nearX * nearX + nearY * nearY + nearZ * nearZ),
                Math.sqrt(farX * farX + farY * farY + farZ * farZ),
                whole);
    }

    /** Grows the bounds by the part of one edge in front of the camera; true when the edge had to be cut. */
    private boolean extendByEdge(double[] bounds, double ax, double ay, double az, double bx, double by, double bz) {
        double depthA = (ax - x) * forwardX + (ay - y) * forwardY + (az - z) * forwardZ;
        double depthB = (bx - x) * forwardX + (by - y) * forwardY + (bz - z) * forwardZ;
        if (depthA < NEAR && depthB < NEAR) {
            return true;
        }
        boolean cut = depthA < NEAR || depthB < NEAR;
        if (depthA < NEAR) {
            double t = (NEAR - depthA) / (depthB - depthA);
            ax += (bx - ax) * t;
            ay += (by - ay) * t;
            az += (bz - az) * t;
        } else if (depthB < NEAR) {
            double t = (NEAR - depthB) / (depthA - depthB);
            bx += (ax - bx) * t;
            by += (ay - by) * t;
            bz += (az - bz) * t;
        }
        extendByPoint(bounds, ax, ay, az);
        extendByPoint(bounds, bx, by, bz);
        return cut;
    }

    private void extendByPoint(double[] bounds, double px, double py, double pz) {
        double dx = px - x;
        double dy = py - y;
        double dz = pz - z;
        // A point cut to the near plane can land a rounding error short of it.
        double depth = Math.max(NEAR, dx * forwardX + dy * forwardY + dz * forwardZ);
        double u = 0.5 + (dx * rightX + dz * rightZ) / depth / (2.0 * tanHalfX);
        double v = 0.5 - (dx * upX + dy * upY + dz * upZ) / depth / (2.0 * tanHalfY);
        bounds[0] = Math.min(bounds[0], u);
        bounds[1] = Math.min(bounds[1], v);
        bounds[2] = Math.max(bounds[2], u);
        bounds[3] = Math.max(bounds[3], v);
    }

    /** The unit direction of the ray that leaves the camera through a point of the image. */
    public double[] ray(double u, double v) {
        double across = (2.0 * u - 1.0) * tanHalfX;
        double upward = (1.0 - 2.0 * v) * tanHalfY;
        double dx = forwardX + rightX * across + upX * upward;
        double dy = forwardY + upY * upward;
        double dz = forwardZ + rightZ * across + upZ * upward;
        double length = Math.sqrt(dx * dx + dy * dy + dz * dz);
        return new double[] {dx / length, dy / length, dz / length};
    }
}
