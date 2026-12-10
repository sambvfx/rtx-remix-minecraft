# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Dedicated GPU memory in use, read from the Windows performance counters Task Manager shows.

`GPU Process Memory` has one instance per process and adapter and `GPU Adapter Memory` one per adapter; both
report bytes of dedicated memory in use now. The counters are asked for by their English names, so the reading
does not depend on the language Windows is set to. A reading is None when the counters are missing or the
process holds no GPU memory, never zero.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

_PDH_FMT_LARGE = 0x00000400
_PDH_MORE_DATA = 0x800007D2


class _CounterValue(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("large", ctypes.c_longlong)]


class _CounterItem(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("value", _CounterValue)]


def _sum_counter(path: str) -> int | None:
    """The sum over every instance a wildcard counter path matches, or None when it matches nothing."""
    if os.name != "nt":
        return None
    try:
        pdh = ctypes.WinDLL("pdh")
    except OSError:
        return None
    handle = wintypes.HANDLE
    pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(handle)]
    pdh.PdhAddEnglishCounterW.argtypes = [handle, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(handle)]
    pdh.PdhCollectQueryData.argtypes = [handle]
    pdh.PdhGetFormattedCounterArrayW.argtypes = [
        handle,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    pdh.PdhCloseQuery.argtypes = [handle]
    for function in (
        pdh.PdhOpenQueryW,
        pdh.PdhAddEnglishCounterW,
        pdh.PdhCollectQueryData,
        pdh.PdhGetFormattedCounterArrayW,
        pdh.PdhCloseQuery,
    ):
        function.restype = wintypes.DWORD

    query = handle()
    if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0:
        return None
    try:
        counter = handle()
        if pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)) != 0:
            return None
        if pdh.PdhCollectQueryData(query) != 0:
            return None
        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        status = pdh.PdhGetFormattedCounterArrayW(
            counter, _PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), None
        )
        if status != _PDH_MORE_DATA or size.value == 0:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(counter, _PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), buffer):
            return None
        items = ctypes.cast(buffer, ctypes.POINTER(_CounterItem))
        if count.value == 0:
            return None
        return sum(items[index].value.large for index in range(count.value))
    finally:
        pdh.PdhCloseQuery(query)


def process_dedicated_bytes(pid: int) -> int | None:
    """Dedicated GPU memory one process holds, over every adapter."""
    return _sum_counter(rf"\GPU Process Memory(pid_{pid}_*)\Dedicated Usage")


def machine_dedicated_bytes() -> int | None:
    """Dedicated GPU memory in use by every process, over every adapter."""
    return _sum_counter(r"\GPU Adapter Memory(*)\Dedicated Usage")


def mebibytes(value: int | None) -> int | None:
    return None if value is None else round(value / (1024 * 1024))
