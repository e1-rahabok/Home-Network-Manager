"""What this computer knows about itself: make, model, system, processor and memory. Read locally, nothing is sent."""
from __future__ import annotations

import ctypes
import os
import platform
from pathlib import Path


def windows_name(product: str, build: int) -> str:
    """The registry still says "Windows 10" on Windows 11; the build number tells them apart."""
    return product.replace("Windows 10", "Windows 11") if build >= 22000 else product


def _windows() -> dict:
    import winreg

    def read(path: str, name: str) -> str:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
                return str(winreg.QueryValueEx(k, name)[0]).strip()
        except OSError:
            return ""

    class Mem(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                    ("rest", ctypes.c_uint64 * 6)]

    bios, nt = r"HARDWARE\DESCRIPTION\System\BIOS", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    build = read(nt, "CurrentBuild")
    name = windows_name(read(nt, "ProductName"), int(build) if build.isdigit() else 0)
    mem = Mem(size=ctypes.sizeof(Mem))
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    return {"maker": read(bios, "SystemManufacturer"), "model": read(bios, "SystemProductName"),
            "os": " ".join(x for x in (name, read(nt, "DisplayVersion"), f"(build {build})" if build else "") if x),
            "cpu": read(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"),
            "ram_gb": round(mem.total / 2**30) if ok else None}


def _linux() -> dict:
    def read(p: str) -> str:
        try:
            return Path(p).read_text(errors="replace").strip("\0\n ")
        except OSError:
            return ""

    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME", "")
        ram = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
    except (OSError, ValueError, AttributeError):
        name, ram = "", None
    return {"maker": read("/sys/class/dmi/id/sys_vendor"), "os": name, "ram_gb": ram,
            "model": read("/sys/class/dmi/id/product_name") or read("/proc/device-tree/model")}


def own_details() -> dict:
    try:
        d = _windows() if os.name == "nt" else _linux()
    except Exception:  # noqa: BLE001  a missing detail must never stop the monitor
        return {}
    return {k: v for k, v in d.items() if v}
