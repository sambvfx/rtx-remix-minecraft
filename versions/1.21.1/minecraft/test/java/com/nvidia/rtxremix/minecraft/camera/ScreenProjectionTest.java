/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.camera;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ScreenProjectionTest {

    private static final double EPSILON = 1e-9;

    /** A camera at the origin with a 90 degree vertical field of view. */
    private static ScreenProjection camera(float yaw, float pitch, double aspect) {
        ScreenProjection view = new ScreenProjection();
        view.set(0.0, 0.0, 0.0, yaw, pitch, 90.0, aspect);
        return view;
    }

    @Test
    void isUnsetUntilAFrameGivesItACamera() {
        ScreenProjection view = new ScreenProjection();
        assertFalse(view.isSet());
        view.set(1.0, 2.0, 3.0, 0.0f, 0.0f, 70.0, 16.0 / 9.0);
        assertTrue(view.isSet());
        assertEquals(2.0, view.y());
    }

    @Test
    void yawZeroLooksSouthWithWestToTheRightAndUpAtTheTop() {
        ScreenProjection view = camera(0.0f, 0.0f, 1.0);

        ScreenProjection.Point ahead = view.project(0.0, 0.0, 10.0);
        assertEquals(0.5, ahead.u(), EPSILON);
        assertEquals(0.5, ahead.v(), EPSILON);
        assertEquals(10.0, ahead.depth(), EPSILON);

        // At 90 degrees the image's edge is as far to the side as the point is ahead.
        assertEquals(1.0, view.project(-10.0, 0.0, 10.0).u(), EPSILON);
        assertEquals(0.0, view.project(10.0, 0.0, 10.0).u(), EPSILON);
        assertEquals(0.0, view.project(0.0, 10.0, 10.0).v(), EPSILON);
        assertEquals(1.0, view.project(0.0, -10.0, 10.0).v(), EPSILON);
    }

    @Test
    void aWiderImageSpreadsTheSameAngleOverLessOfItsWidth() {
        ScreenProjection view = camera(0.0f, 0.0f, 2.0);

        assertEquals(0.75, view.project(-10.0, 0.0, 10.0).u(), EPSILON);
        assertEquals(0.0, view.project(0.0, 10.0, 10.0).v(), EPSILON);
    }

    @Test
    void followsMinecraftsYawAndPitch() {
        // Yaw 90 faces west, towards negative x; pitch 90 faces straight down.
        ScreenProjection west = camera(90.0f, 0.0f, 1.0);
        assertEquals(0.5, west.project(-10.0, 0.0, 0.0).u(), EPSILON);
        assertEquals(10.0, west.project(-10.0, 0.0, 0.0).depth(), EPSILON);
        // Facing west, north (negative z) is to the right.
        assertEquals(1.0, west.project(-10.0, 0.0, -10.0).u(), EPSILON);

        ScreenProjection down = camera(0.0f, 90.0f, 1.0);
        ScreenProjection.Point below = down.project(0.0, -5.0, 0.0);
        assertEquals(0.5, below.u(), EPSILON);
        assertEquals(0.5, below.v(), EPSILON);
        assertEquals(5.0, below.depth(), EPSILON);
    }

    @Test
    void aPositionBehindTheCameraHasNoPlaceInTheImage() {
        ScreenProjection.Point behind = camera(0.0f, 0.0f, 1.0).project(0.0, 0.0, -3.0);

        assertFalse(behind.inFront());
        assertFalse(behind.inImage());
        assertTrue(Double.isNaN(behind.u()));
    }

    @Test
    void aPositionInFrontButOffToTheSideIsOutsideTheImage() {
        ScreenProjection.Point aside = camera(0.0f, 0.0f, 1.0).project(-30.0, 0.0, 10.0);

        assertTrue(aside.inFront());
        assertFalse(aside.inImage());
        assertEquals(2.0, aside.u(), EPSILON);
    }

    @Test
    void theRayThroughAProjectedPointLeadsBackToThePosition() {
        ScreenProjection view = new ScreenProjection();
        view.set(4.0, 70.0, -2.0, 37.0f, -22.0f, 70.0, 16.0 / 9.0);
        double[] target = {1.5, 74.0, 9.0};

        ScreenProjection.Point point = view.project(target[0], target[1], target[2]);
        double[] ray = view.ray(point.u(), point.v());

        double dx = target[0] - view.x();
        double dy = target[1] - view.y();
        double dz = target[2] - view.z();
        double length = Math.sqrt(dx * dx + dy * dy + dz * dz);
        assertEquals(dx / length, ray[0], 1e-9);
        assertEquals(dy / length, ray[1], 1e-9);
        assertEquals(dz / length, ray[2], 1e-9);
    }

    @Test
    void aBoxInViewCoversTheSpanOfItsNearFace() {
        ScreenProjection.Region region = camera(0.0f, 0.0f, 1.0).projectBox(-0.5, -0.5, 9.5, 0.5, 0.5, 10.5);

        assertNotNull(region);
        double half = 0.5 / 9.5 / 2.0;
        assertEquals(0.5 - half, region.left(), EPSILON);
        assertEquals(0.5 - half, region.top(), EPSILON);
        assertEquals(0.5 + half, region.right(), EPSILON);
        assertEquals(0.5 + half, region.bottom(), EPSILON);
        assertEquals(9.5, region.nearest(), EPSILON);
        assertEquals(Math.sqrt(0.25 + 0.25 + 10.5 * 10.5), region.farthest(), EPSILON);
        assertTrue(region.whole());
    }

    @Test
    void theCornersOfABoxMayBeGivenInAnyOrder() {
        ScreenProjection view = camera(0.0f, 0.0f, 1.0);

        assertEquals(view.projectBox(-0.5, -0.5, 9.5, 0.5, 0.5, 10.5), view.projectBox(0.5, 0.5, 10.5, -0.5, -0.5, 9.5));
    }

    @Test
    void aBoxBehindOrBesideTheImageCoversNoneOfIt() {
        ScreenProjection view = camera(0.0f, 0.0f, 1.0);

        assertNull(view.projectBox(-1.0, -1.0, -5.0, 1.0, 1.0, -4.0));
        assertNull(view.projectBox(-41.0, 0.0, 10.0, -40.0, 1.0, 11.0));
    }

    @Test
    void aBoxPartlyOutsideTheImageIsClippedToItAndSaysSo() {
        // Spans from the centre of the image out past its right edge.
        ScreenProjection.Region region = camera(0.0f, 0.0f, 1.0).projectBox(-30.0, -1.0, 10.0, 0.0, 1.0, 11.0);

        assertNotNull(region);
        assertEquals(0.5, region.left(), EPSILON);
        assertEquals(1.0, region.right(), EPSILON);
        assertFalse(region.whole());
    }

    @Test
    void aBoxThatReachesBehindTheCameraIsCutAtTheCameraNotMirrored() {
        // A floor slab under and ahead of the camera: its far end is in view, its near end is behind.
        ScreenProjection.Region region = camera(0.0f, 0.0f, 1.0).projectBox(-1.0, -2.0, -5.0, 1.0, -1.0, 20.0);

        assertNotNull(region);
        assertFalse(region.whole());
        assertEquals(1.0, region.bottom(), EPSILON);
        // The far end of the slab's top, 1 below the camera at 20 ahead, is the highest it reaches.
        assertEquals(0.5 + 1.0 / 20.0 / 2.0, region.top(), EPSILON);
    }

    @Test
    void theBoxTheCameraStandsInCoversTheWholeImage() {
        ScreenProjection.Region region = camera(0.0f, 0.0f, 1.0).projectBox(-3.0, -3.0, -3.0, 3.0, 3.0, 3.0);

        assertNotNull(region);
        assertEquals(0.0, region.left());
        assertEquals(0.0, region.top());
        assertEquals(1.0, region.right());
        assertEquals(1.0, region.bottom());
        assertEquals(0.0, region.nearest(), EPSILON);
        assertFalse(region.whole());
    }

    @Test
    void aRegionIsWrittenAsTheCaptureToolsReadItAndRoundedOutwards() {
        ScreenProjection.Region region = new ScreenProjection.Region(0.4126, 0.3004, 0.5201, 0.4699, 1.0, 2.0, true);

        assertEquals("0.412,0.300,0.521,0.470", region.asArgument());
    }
}
