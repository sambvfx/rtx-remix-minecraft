/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.gl;

import com.nvidia.rtxremix.core.HostGraphicsIntegration;
import java.nio.FloatBuffer;
import org.lwjgl.BufferUtils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import static org.lwjgl.opengl.GL11.GL_COLOR_BUFFER_BIT;
import static org.lwjgl.opengl.GL11.GL_FLOAT;
import static org.lwjgl.opengl.GL11.GL_LINEAR;
import static org.lwjgl.opengl.GL11.GL_RGBA;
import static org.lwjgl.opengl.GL11.GL_TEXTURE_2D;
import static org.lwjgl.opengl.GL11.glDeleteTextures;
import static org.lwjgl.opengl.GL11.glGetInteger;
import static org.lwjgl.opengl.GL15.glBindBuffer;
import static org.lwjgl.opengl.GL21.GL_PIXEL_PACK_BUFFER;
import static org.lwjgl.opengl.GL21.GL_PIXEL_PACK_BUFFER_BINDING;
import static org.lwjgl.opengl.GL30.GL_COLOR_ATTACHMENT0;
import static org.lwjgl.opengl.GL30.GL_FRAMEBUFFER;
import static org.lwjgl.opengl.GL30.GL_FRAMEBUFFER_COMPLETE;
import static org.lwjgl.opengl.GL30.GL_RGBA16F;
import static org.lwjgl.opengl.GL30.glDeleteFramebuffers;
import static org.lwjgl.opengl.GL45.glBlitNamedFramebuffer;
import static org.lwjgl.opengl.GL45.glCheckNamedFramebufferStatus;
import static org.lwjgl.opengl.GL45.glCreateFramebuffers;
import static org.lwjgl.opengl.GL45.glCreateTextures;
import static org.lwjgl.opengl.GL45.glGenerateTextureMipmap;
import static org.lwjgl.opengl.GL45.glGetTextureImage;
import static org.lwjgl.opengl.GL45.glNamedFramebufferTexture;
import static org.lwjgl.opengl.GL45.glTextureStorage2D;

/**
 * Averages the Remix output down to a small grid of brightness cells.
 *
 * <p>The output is copied at half size into a floating-point texture, so the
 * averages keep more precision than the eight bits of the output, and the
 * texture's mip chain does the averaging on the GPU. Only the small level is
 * read back. The read waits for the GPU, so this runs only while something
 * asks for it, and it allocates nothing after its first use at a given size.
 * Render thread only.</p>
 */
final class OutputImageSampler {
    private static final Logger LOGGER = LoggerFactory.getLogger(OutputImageSampler.class);

    /** Neither side of the grid is longer than this, which keeps it within what the boundary allows. */
    static final int MAX_SIDE = 32;
    /** The most cells a grid can hold. */
    static final int MAX_CELLS = HostGraphicsIntegration.MAX_OUTPUT_SAMPLE_CELLS;

    static {
        if (MAX_SIDE * MAX_SIDE > MAX_CELLS) {
            throw new IllegalStateException("The output grid can outgrow its buffer");
        }
    }

    private final FloatBuffer pixels = BufferUtils.createFloatBuffer(MAX_CELLS * 4);
    private int texture;
    private int framebuffer;
    private int sourceWidth;
    private int sourceHeight;
    private int width;
    private int height;
    private int level;
    private int levelWidth;
    private int levelHeight;
    private boolean failed;

    /**
     * Fills {@code cells} with one brightness per grid cell, row by row.
     *
     * @return the number of cells, zero when Remix has not written this frame,
     *         or -1 when the image cannot be sampled
     */
    int sample(int sourceFramebuffer, int newSourceWidth, int newSourceHeight, float[] cells) {
        if (failed || cells.length < MAX_CELLS) {
            return -1;
        }
        if (sourceFramebuffer == 0 || newSourceWidth <= 0 || newSourceHeight <= 0) {
            return 0;
        }
        if (newSourceWidth != sourceWidth || newSourceHeight != sourceHeight) {
            destroy();
            if (!create(newSourceWidth, newSourceHeight)) {
                failed = true;
                destroy();
                return -1;
            }
        }
        // Exactly half size with a linear filter averages each 2x2 block.
        glBlitNamedFramebuffer(
                sourceFramebuffer, framebuffer,
                0, 0, sourceWidth, sourceHeight,
                0, 0, width, height,
                GL_COLOR_BUFFER_BIT, GL_LINEAR);
        glGenerateTextureMipmap(texture);

        // A bound pack buffer would turn the read's destination into an offset.
        int packBuffer = glGetInteger(GL_PIXEL_PACK_BUFFER_BINDING);
        if (packBuffer != 0) {
            glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
        }
        pixels.clear();
        glGetTextureImage(texture, level, GL_RGBA, GL_FLOAT, pixels);
        if (packBuffer != 0) {
            glBindBuffer(GL_PIXEL_PACK_BUFFER, packBuffer);
        }

        int count = levelWidth * levelHeight;
        float alpha = 0.0f;
        for (int cell = 0; cell < count; cell++) {
            int at = cell * 4;
            cells[cell] = 0.2126f * pixels.get(at) + 0.7152f * pixels.get(at + 1) + 0.0722f * pixels.get(at + 2);
            alpha += pixels.get(at + 3);
        }
        // Zero alpha marks a frame Remix has not written; see GlInterop.copyFromFramebuffer.
        return alpha >= 0.99f * count ? count : 0;
    }

    private boolean create(int newSourceWidth, int newSourceHeight) {
        sourceWidth = newSourceWidth;
        sourceHeight = newSourceHeight;
        width = Math.max(1, (sourceWidth + 1) / 2);
        height = Math.max(1, (sourceHeight + 1) / 2);
        int levels = 32 - Integer.numberOfLeadingZeros(Math.max(width, height));
        level = 0;
        while (Math.max(width >> level, height >> level) > MAX_SIDE) {
            level++;
        }
        levelWidth = Math.max(1, width >> level);
        levelHeight = Math.max(1, height >> level);

        texture = glCreateTextures(GL_TEXTURE_2D);
        glTextureStorage2D(texture, levels, GL_RGBA16F, width, height);
        framebuffer = glCreateFramebuffers();
        glNamedFramebufferTexture(framebuffer, GL_COLOR_ATTACHMENT0, texture, 0);
        int status = glCheckNamedFramebufferStatus(framebuffer, GL_FRAMEBUFFER);
        if (status != GL_FRAMEBUFFER_COMPLETE) {
            LOGGER.warn("Output image sampling is unavailable: framebuffer status 0x{}", Integer.toHexString(status));
            return false;
        }
        return true;
    }

    void destroy() {
        if (framebuffer != 0) {
            glDeleteFramebuffers(framebuffer);
            framebuffer = 0;
        }
        if (texture != 0) {
            glDeleteTextures(texture);
            texture = 0;
        }
        sourceWidth = 0;
        sourceHeight = 0;
    }
}
