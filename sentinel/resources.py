"""Compute-resource metering for the usage report (FAQ Q78), standard library only.

CPU time is measured per incident (process CPU seconds consumed during the investigation).
Peak memory is the process's peak resident set so far, so in a batch run it is an upper bound
for each incident rather than that incident's own footprint. Any figure the platform cannot
provide is reported as null instead of guessed.
"""
from __future__ import annotations

import os
import sys
import time


def cpu_seconds() -> float:
    return time.process_time()


def peak_memory_mb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / 2**20, 1)
            return None
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (2**20 if sys.platform == "darwin" else 2**10), 1)  # macOS: bytes, Linux: KiB
    except Exception:
        return None


def snapshot() -> dict:
    return {"cpu": cpu_seconds(), "t": time.monotonic()}


def report(start: dict) -> dict:
    return {"cpu_seconds": round(cpu_seconds() - start["cpu"], 2),
            "process_peak_memory_mb": peak_memory_mb(),
            "cpu_count": os.cpu_count(),
            "python": sys.version.split()[0],
            "platform": sys.platform}
