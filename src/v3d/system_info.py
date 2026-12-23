"""Lightweight system inspection helper shared by CLI and GUI."""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
from typing import Any, Dict, Optional

from .reconstruct import _find_openmvs_bin, has_nvidia_gpu


def get_system_ram_gb() -> Optional[float]:
    """Return total physical RAM in GiB without requiring psutil."""
    try:
        if platform.system() == "Linux":
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024 * 1024), 1)
        elif platform.system() == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024**3), 1)
    except Exception:
        return None
    return None


def get_available_ram_gb() -> Optional[float]:
    """Return currently available physical RAM in GiB without requiring psutil."""
    try:
        if platform.system() == "Linux":
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024 * 1024), 1)
        elif platform.system() == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullAvailPhys / (1024**3), 1)
    except Exception:
        return None
    return get_system_ram_gb()


def inspect_environment() -> Dict[str, Any]:
    """Return a JSON-serializable summary of hardware and installed tools."""
    return {
        "os": platform.system(),
        "cpu_threads": os.cpu_count() or 1,
        "ram_gb": get_system_ram_gb(),
        "ram_avail_gb": get_available_ram_gb(),
        "nvidia_gpu": has_nvidia_gpu(),
        "system_tools": {
            "ffmpeg": shutil.which("ffmpeg"),
            "ffprobe": shutil.which("ffprobe"),
            "colmap": shutil.which("colmap"),
            "blender": shutil.which("blender"),
            "meshlab": shutil.which("meshlab"),
            "openmvs_InterfaceCOLMAP": _find_openmvs_bin("InterfaceCOLMAP"),
            "openmvs_DensifyPointCloud": _find_openmvs_bin("DensifyPointCloud"),
            "openmvs_ReconstructMesh": _find_openmvs_bin("ReconstructMesh"),
            "openmvs_TextureMesh": _find_openmvs_bin("TextureMesh"),
        },
        "python_optional": {
            "cv2": importlib.util.find_spec("cv2") is not None,
            "trimesh": importlib.util.find_spec("trimesh") is not None,
            "cadquery_OCP": importlib.util.find_spec("OCP") is not None,
            "pymeshlab": importlib.util.find_spec("pymeshlab") is not None,
        },
    }
