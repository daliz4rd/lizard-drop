"""Open and close Lizard Drop from the Start menu (or a launcher that searches it).

"Hi Lizard Drop"  -> pythonw -m app.door hi
"Bye Lizard Drop" -> pythonw -m app.door bye
"""

import ctypes
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psutil

PROJECT_DIR = Path(__file__).resolve().parent.parent
START_FILE = PROJECT_DIR / "start-lizard-drop.cmd"
PORT = 8765
START_SECONDS = 30  # how long "hi" waits for the receiver to answer
STOP_SECONDS = 12  # how long "bye" waits for a tidy stop before forcing it


def say(title: str, detail: str) -> None:
    """Show a small Windows notification."""
    from windows_toasts import Toast, WindowsToaster

    WindowsToaster("Lizard Drop").show_toast(Toast([title, detail]))


def is_ready() -> bool:
    """True if Lizard Drop itself answers on its port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=1) as reply:
            return json.load(reply) == {"status": "ready"}
    except (OSError, ValueError):
        return False


def who_has_the_port() -> psutil.Process | None:
    """The program listening on our port, if any."""
    for connection in psutil.net_connections(kind="tcp"):
        if connection.status == psutil.CONN_LISTEN and connection.laddr.port == PORT:
            if connection.pid:
                return psutil.Process(connection.pid)
    return None


def command_of(process: psutil.Process) -> str:
    try:
        return " ".join(process.cmdline())
    except psutil.Error:
        return ""


def is_lizard_drop(process: psutil.Process) -> bool:
    """Never stop a program that only happens to use the same port."""
    return "app.main:app" in command_of(process)


def open_window_minimised() -> None:
    """Run the same start file as a double-click, in its own window on the taskbar."""
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 7  # minimised, without stealing the keyboard
    subprocess.Popen(  # noqa: S603 (a fixed file from this project, no outside input)
        ["cmd.exe", "/c", str(START_FILE)],  # noqa: S607
        cwd=PROJECT_DIR,
        startupinfo=startup,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )


def press_ctrl_c(process: psutil.Process) -> None:
    """Press Ctrl+C in the receiver's window, so it can finish and tidy up."""
    windows = ctypes.windll.kernel32
    windows.FreeConsole()
    if windows.AttachConsole(process.pid):
        windows.SetConsoleCtrlHandler(None, True)  # so the key press doesn't stop us too
        windows.GenerateConsoleCtrlEvent(0, 0)
        time.sleep(0.5)  # let it be delivered before letting go of the window
        windows.FreeConsole()
        windows.SetConsoleCtrlHandler(None, False)


def hi() -> None:
    if is_ready():
        say("Lizard Drop is already open", "Ready for files from your phone")
        return
    if who_has_the_port():
        say("Lizard Drop can't open", f"Something is already using port {PORT}")
        return
    open_window_minimised()
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        if is_ready():
            say("Lizard Drop is open", "Ready for files from your phone")
            return
        time.sleep(0.5)
    say("Lizard Drop didn't open", "Look at its window on the taskbar for the reason")


def bye() -> None:
    receiver = who_has_the_port()
    if receiver is None:
        say("Lizard Drop is already closed", "Nothing to stop")
        return
    if not is_lizard_drop(receiver):
        say("Nothing was closed", f"Port {PORT} belongs to another program")
        return

    parents = receiver.parents()
    # uv and uvicorn start the receiver through helper programs; they all belong to it
    family = [receiver, *(p for p in parents if is_lizard_drop(p))]
    windows = [p for p in parents if START_FILE.name in command_of(p)]

    press_ctrl_c(receiver)
    _, still_running = psutil.wait_procs(family, timeout=STOP_SECONDS)
    # The start file's window would otherwise stay open, waiting for a key
    for process in [*still_running, *windows]:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
    say("Lizard Drop is closed", "Your phone can't send files until you open it again")


if __name__ == "__main__":
    {"hi": hi, "bye": bye}[sys.argv[1]]()
