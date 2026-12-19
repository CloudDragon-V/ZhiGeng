"""Offline Windows regression for a packaged app launched with SW_HIDE."""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import tempfile
import time


def windows(pid):
    """Inspect only the isolated process, even if a production copy is running."""
    found = {}

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def collect(hwnd, _):
        owner = wt.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(owner))
        if owner.value == pid:
            text = ct.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, text, len(text))
            if text.value.startswith("知更简报 · "):
                found["main"] = hwnd
            user.GetClassNameW(hwnd, text, len(text))
            if "TrayIconMessageWindow" in text.value:
                found["tray"] = hwnd
        return True

    user.EnumWindows(collect, 0)
    return found


def wait_for(app, stage, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if app.poll() is not None:
            raise RuntimeError(f"{stage}: primary exited with {app.returncode}")
        handles = windows(app.pid)
        hwnd = handles.get("main")
        visible = bool(hwnd and user.IsWindowVisible(hwnd))
        minimized = bool(hwnd and user.IsIconic(hwnd))
        if stage in {"background", "close_to_tray"}:
            # Qt can defer creating the top-level HWND until the first show.
            ready = "tray" in handles and not visible
        elif stage == "minimized":
            ready = visible and minimized
        else:
            ready = visible and not minimized
        if ready:
            print(f"PASS {stage} pid={app.pid} visible={visible} minimized={minimized}", flush=True)
            return hwnd
        time.sleep(.06)
    raise RuntimeError(f"{stage}: pid={app.pid} windows={handles} visible={visible} minimized={minimized}")


def post(app, hwnd, message, command=0):
    if app.poll() is not None or windows(app.pid).get("main") != hwnd:
        raise RuntimeError("Test window changed")
    if not user.PostMessageW(hwnd, message, command, 0):
        raise ct.WinError()


def verify(exe, folder):
    start = subprocess.STARTUPINFO()
    start.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    start.wShowWindow = subprocess.SW_HIDE
    env = os.environ.copy()
    for name in ("QT_QPA_PLATFORM", "QT_PLUGIN_PATH", "PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    cmd = [exe, "--offline", "--data-dir", folder]
    options = dict(cwd=folder, startupinfo=start, env=env)

    def launch(*args):
        subprocess.run([*cmd, *args], timeout=15, check=True, **options)

    app = subprocess.Popen([*cmd, "--background"], **options)
    try:
        wait_for(app, "background", timeout=35)
        launch()
        hwnd = wait_for(app, "first_wake")
        post(app, hwnd, 0x0010)  # WM_CLOSE
        wait_for(app, "close_to_tray")
        launch()
        hwnd = wait_for(app, "tray_wake")
        post(app, hwnd, 0x0112, 0xF020)  # WM_SYSCOMMAND, SC_MINIMIZE
        wait_for(app, "minimized")
        launch()
        wait_for(app, "minimized_wake")
    finally:
        if app.poll() is None:
            try:
                launch("--quit")
                if app.wait(timeout=10):
                    raise RuntimeError(f"Bad exit code {app.returncode}")
                print("PASS quit", flush=True)
            finally:
                if app.poll() is None:
                    app.kill()
                    app.wait(timeout=5)
    if (Path(folder) / "desktop.lock").exists():
        raise RuntimeError("Lock not released")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    args = parser.parse_args()
    if os.name != "nt" or not args.exe.is_file() or args.exe.name.lower() != "zhigeng.exe":
        parser.error("Provide a packaged ZhiGeng.exe on Windows")
    user = ct.WinDLL("user32", use_last_error=True)
    with tempfile.TemporaryDirectory(prefix="zhigeng-tray-") as folder:
        verify(args.exe.resolve(), folder)
