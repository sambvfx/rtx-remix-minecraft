/*
 * SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
package com.nvidia.rtxremix.minecraft.settings;

import java.util.Locale;

/**
 * Reads and writes a setting as text, for a command line rather than a
 * widget. A write applies the value as the settings screen would but does not
 * save it, so it lasts for the session unless the settings are saved later.
 */
public final class RtxSettingText {

    private RtxSettingText() {}

    /** The setting's id, value, default, and range on one line. */
    public static String describe(RtxSetting<?> setting) {
        if (setting.kind() == RtxSetting.Kind.BOOL) {
            return setting.id() + " = " + setting.get() + " (default " + setting.defaultValue() + ")";
        }
        return setting.id() + " = " + format(setting, ((Number) setting.get()).doubleValue())
                + " (default " + format(setting, ((Number) setting.defaultValue()).doubleValue())
                + ", range " + format(setting, setting.min()) + " to " + format(setting, setting.max()) + ")";
    }

    /**
     * Applies {@code text} to the setting: a number, {@code true} or
     * {@code false} for a switch, or one of {@code default}, {@code min},
     * and {@code max}.
     *
     * @throws IllegalArgumentException when the text is not a value of the setting's kind or is out of range
     */
    @SuppressWarnings("unchecked")
    public static void apply(RtxSetting<?> setting, String text) {
        String value = text.trim().toLowerCase(Locale.ROOT);
        if (value.equals("default")) {
            setting.reset();
            return;
        }
        switch (setting.kind()) {
            case BOOL -> {
                boolean on = switch (value) {
                    case "true", "on", "max" -> true;
                    case "false", "off", "min" -> false;
                    default -> throw new IllegalArgumentException(
                            setting.id() + " is a switch: use true, false, or default");
                };
                ((RtxSetting<Boolean>) setting).apply(on);
            }
            case INT -> {
                double numeric = number(setting, value);
                if (numeric != Math.rint(numeric)) {
                    throw new IllegalArgumentException(setting.id() + " takes a whole number");
                }
                ((RtxSetting<Integer>) setting).apply((int) numeric);
            }
            case FLOAT -> ((RtxSetting<Double>) setting).apply(number(setting, value));
        }
    }

    private static double number(RtxSetting<?> setting, String value) {
        double numeric;
        if (value.equals("min")) {
            numeric = setting.min();
        } else if (value.equals("max")) {
            numeric = setting.max();
        } else {
            try {
                numeric = Double.parseDouble(value);
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException(
                        setting.id() + " takes a number, default, min, or max; got '" + value + "'");
            }
        }
        if (!setting.inRange(numeric)) {
            throw new IllegalArgumentException(setting.id() + " must be between "
                    + format(setting, setting.min()) + " and " + format(setting, setting.max()));
        }
        return numeric;
    }

    private static String format(RtxSetting<?> setting, double value) {
        if (setting.kind() == RtxSetting.Kind.INT) {
            return Long.toString(Math.round(value));
        }
        return String.format(Locale.ROOT, "%.4g", value);
    }
}
