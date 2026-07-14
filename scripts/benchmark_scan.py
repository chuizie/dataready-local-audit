"""Generate a deterministic CSV and measure DataReady scan and report latency."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import tempfile
import time
from pathlib import Path

import yaml

from dataready.application import scan_project
from dataready.models import ScanMode
from dataready.reporting import render_scan_product

TARGET_SECONDS = {
    ("quick", 10): 15.0,
    ("standard", 10): 30.0,
    ("standard", 50): 180.0,
}


def _peak_rss_mib() -> float | None:
    if os.name == "nt":
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_current_process = ctypes.windll.kernel32.GetCurrentProcess
        get_current_process.restype = wintypes.HANDLE
        get_process_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        get_process_memory_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        get_process_memory_info.restype = wintypes.BOOL
        process = get_current_process()
        if not get_process_memory_info(process, ctypes.byref(counters), counters.cb):
            return None
        return counters.PeakWorkingSetSize / 1024 / 1024
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024 if os.uname().sysname != "Darwin" else 1024 * 1024
        return value / divisor
    except (AttributeError, ImportError):
        return None


def _generate_csv(path: Path, target_mib: int) -> int:
    target_bytes = target_mib * 1024 * 1024
    rows = 0
    with path.open("w", encoding="utf-8", newline="") as stream:
        stream.write("id,feature_a,feature_b,category,note,target\n")
        finished = False
        while not finished:
            for _ in range(10_000):
                line = (
                    f"SYN-{rows:09d},{rows % 997},{(rows * 17) % 1009},"
                    f"C-{rows % 23:02d},{'x' * 94}{rows % 23:02d},{rows % 2}\n"
                )
                if stream.tell() + len(line.encode("utf-8")) > target_bytes:
                    finished = True
                    break
                stream.write(line)
                rows += 1
    return rows


def benchmark(target_mib: int, mode: ScanMode, workspace: Path) -> dict[str, object]:
    workspace.mkdir(parents=True, exist_ok=True)
    data = workspace / f"benchmark-{target_mib}mib.csv"
    rows = _generate_csv(data, target_mib)
    config = workspace / "dataready.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.0",
                "project_name": "performance-benchmark",
                "project_slug": "performance-benchmark",
                "task_type": "classification",
                "dataset_mode": "single",
                "scan_mode": mode.value,
                "output_dir": str(workspace / "output"),
                "datasets": {
                    "primary": {
                        "role": "primary",
                        "path": str(data),
                        "format": "csv",
                        "encoding": "utf-8",
                        "delimiter": ",",
                    }
                },
                "column_roles": {"target": "target", "ids": ["id"]},
                "report": {"include_charts": False},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    started = time.perf_counter()
    product = scan_project(config)
    scan_seconds = time.perf_counter() - started
    render_started = time.perf_counter()
    run_dir = render_scan_product(product)
    render_seconds = time.perf_counter() - render_started
    peak_rss_mib = _peak_rss_mib()
    budget = TARGET_SECONDS.get((mode.value, target_mib))
    return {
        "ok": budget is None or scan_seconds <= budget,
        "mode": mode.value,
        "target_mib": target_mib,
        "actual_mib": round(data.stat().st_size / 1024 / 1024, 3),
        "rows": rows,
        "scan_seconds": round(scan_seconds, 3),
        "render_seconds": round(render_seconds, 3),
        "process_peak_rss_mib": round(peak_rss_mib, 3) if peak_rss_mib is not None else None,
        "target_scan_seconds": budget,
        "run_dir": str(run_dir),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, choices=[1, 10, 50], default=10)
    parser.add_argument("--mode", choices=["quick", "standard"], default="standard")
    parser.add_argument("--workspace", type=Path)
    arguments = parser.parse_args()
    if arguments.workspace is not None:
        result = benchmark(
            arguments.size_mib,
            ScanMode(arguments.mode),
            arguments.workspace.resolve(strict=False),
        )
    else:
        with tempfile.TemporaryDirectory(prefix="dataready-benchmark-") as temporary:
            result = benchmark(arguments.size_mib, ScanMode(arguments.mode), Path(temporary))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
