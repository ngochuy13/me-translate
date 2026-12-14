"""Open the UI in its own app window (Chrome/Edge --app) with a private profile.

A separate profile means a separate browser process: the window does not share
memory with the user's other tabs, and if it ever grows you can see it in Task
Manager as its own chrome.exe/msedge.exe tree.
"""
import logging
import os
import subprocess
import webbrowser
from pathlib import Path

log = logging.getLogger("me-translate.window")


def _candidates():
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    for base in (pf, pf86, local):
        yield Path(base) / "Google/Chrome/Application/chrome.exe"
    for base in (pf86, pf):
        yield Path(base) / "Microsoft/Edge/Application/msedge.exe"


def find_browser():
    return next((p for p in _candidates() if p.is_file()), None)


def open_app_window(url, profile_dir, size=(1100, 800)):
    """Open url as an app window. Falls back to the default browser."""
    exe = find_browser()
    if not exe:
        log.info("No Chrome/Edge found, opening the default browser")
        webbrowser.open(url)
        return False
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    args = [str(exe), f"--app={url}", f"--user-data-dir={profile_dir}",
            "--no-first-run", "--no-default-browser-check",
            f"--window-size={size[0]},{size[1]}"]
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    subprocess.Popen(args, creationflags=flags, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log.info("Opened app window with %s", exe.name)
    return True
