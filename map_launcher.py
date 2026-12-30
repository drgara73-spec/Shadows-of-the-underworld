import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from map_view import build_state

MAP_COLS = 56
MAP_LINES = 36


def _screen_size():
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    try:
        output = subprocess.check_output(["xrandr"], text=True, stderr=subprocess.DEVNULL)
        match = re.search(r"connected primary (\d+)x(\d+)|\*\s*(\d+)x(\d+)", output)
        if match:
            return int(match.group(1) or match.group(3)), int(match.group(2) or match.group(4))
    except (OSError, subprocess.SubprocessError):
        pass
    return 1280, 800


def _work_area():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    w, h = _screen_size()
    return 0, 0, w, h


def _halves():
    left_x, top_y, area_w, area_h = _work_area()
    half_w = area_w // 2
    left = (left_x, top_y, half_w, area_h)
    right = (left_x + half_w, top_y, area_w - half_w, area_h)
    return left, right


def _side_position():
    _, right = _halves()
    return right[0], right[1]


def _terminal_command(script, state_path, map_title):
    _, right = _halves()
    coords = [str(v) for v in right]
    if os.name == "nt":
        return [sys.executable, script, state_path, map_title] + coords
    x, y = _side_position()
    geometry = f"{MAP_COLS}x{MAP_LINES}+{x}+{y}"
    run = [sys.executable, script, state_path, map_title]
    candidates = [
        ("alacritty", lambda p: [
            p, "-T", map_title,
            "-o", f"window.dimensions.columns={MAP_COLS}",
            "-o", f"window.dimensions.lines={MAP_LINES}",
            "-o", f"window.position.x={x}",
            "-o", f"window.position.y={y}",
            "-e",
        ] + run),
        ("xterm", lambda p: [p, "-title", map_title, "-geometry", geometry, "-e"] + run),
        ("gnome-terminal", lambda p: [p, f"--title={map_title}", f"--geometry={geometry}", "--"] + run),
        ("xfce4-terminal", lambda p: [p, f"--title={map_title}", f"--geometry={geometry}", "--command="] + run),
        ("konsole", lambda p: [p, "--title", map_title, "-e"] + run),
        ("kitty", lambda p: [p, "-T", map_title, "--position", f"{x}x{y}", "-o",
                             f"initial_window_width={MAP_COLS * 9}",
                             f"initial_window_height={MAP_LINES * 17}", "--"] + run),
        ("tilix", lambda p: [p, "-t", map_title, "-e"] + run),
        ("terminator", lambda p: [p, "-T", map_title, "-g", geometry, "-e"] + run),
        ("lxterminal", lambda p: [p, "-t", map_title, f"--geometry={geometry}", "-e"] + run),
        ("qterminal", lambda p: [p, "-t", map_title, f"--geometry={geometry}", "-e"] + run),
    ]
    for name, build in candidates:
        path = shutil.which(name)
        if path:
            return build(path)
    return None


def _run(cmd):
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass


def _kwin_place(left, right, game_title, map_title):
    dbus = shutil.which("qdbus6") or shutil.which("qdbus")
    if not dbus:
        return False
    try:
        subprocess.run(
            [dbus, "org.kde.KWin", "/Scripting", "isScriptLoaded", ""],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    js = f"""
var wins = workspace.windowList();
for (var i = 0; i < wins.length; i++) {{
    var w = wins[i];
    if (w.caption.indexOf('{game_title}') !== -1) {{
        w.frameGeometry = {{x: {left[0]}, y: {left[1]}, width: {left[2]}, height: {left[3]}}};
    }} else if (w.caption.indexOf('{map_title}') !== -1) {{
        w.frameGeometry = {{x: {right[0]}, y: {right[1]}, width: {right[2]}, height: {right[3]}}};
    }}
}}
"""
    fd, path = tempfile.mkstemp(prefix="igra_pozicija_", suffix=".js")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(js)
    try:
        _run([dbus, "org.kde.KWin", "/Scripting", "loadScript", path])
        _run([dbus, "org.kde.KWin", "/Scripting", "start"])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return True


def _xdotool_place(left, right, map_pid, game_title):
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return
    wid = None
    try:
        found = subprocess.check_output([xdotool, "search", "--name", game_title],
                                        text=True, stderr=subprocess.DEVNULL).strip().split()
        wid = found[-1] if found else None
    except (OSError, subprocess.SubprocessError):
        wid = os.environ.get("WINDOWID")
    if wid and wid.isdigit():
        _run([xdotool, "windowmove", wid, str(left[0]), str(left[1])])
        _run([xdotool, "windowsize", wid, str(left[2]), str(left[3])])
    if map_pid:
        try:
            wins = subprocess.check_output([xdotool, "search", "--pid", str(map_pid)],
                                           text=True, stderr=subprocess.DEVNULL).strip().split()
        except (OSError, subprocess.SubprocessError):
            wins = []
        for win in wins:
            _run([xdotool, "windowmove", win, str(right[0]), str(right[1])])
            _run([xdotool, "windowsize", win, str(right[2]), str(right[3])])


def position_windows(map_pid=None, game_title=None, map_title=None):
    left, right = _halves()
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        ctypes.windll.user32.SetWindowPos(
            kernel32.GetConsoleWindow(), 0, left[0], left[1], left[2], left[3], 0x0004
        )
        return
    if _kwin_place(left, right, game_title, map_title):
        return
    if os.environ.get("DISPLAY"):
        _xdotool_place(left, right, map_pid, game_title)


class MapWindow:
    def __init__(self, start_room, current_room, player, game_title):
        fd, self.path = tempfile.mkstemp(prefix="igra_mapa_", suffix=".json")
        os.close(fd)
        self.proc = None
        self.err_file = None
        self.err_path = None
        self.game_title = game_title
        self.map_title = f"MAPA_{os.getpid()}"
        self.update(start_room, current_room, player)
        script_dir = os.path.dirname(os.path.abspath(__file__))

        if os.name == "nt":
            script = os.path.join(script_dir, "map_window_tk.py")
            if not os.path.exists(script):
                print("Napomena: nedostaje map_window_tk.py.")
                return
            _, right = _halves()
            cmd = [sys.executable, script, self.path, self.map_title] + [str(v) for v in right]
            err_fd, self.err_path = tempfile.mkstemp(prefix="igra_mapa_err_", suffix=".log")
            self.err_file = os.fdopen(err_fd, "w", encoding="utf-8")
            try:
                self.proc = subprocess.Popen(
                    cmd,
                    cwd=script_dir,
                    stdout=subprocess.DEVNULL,
                    stderr=self.err_file,
                )
            except OSError:
                self.proc = None
            threading.Thread(target=self._position_loop, daemon=True).start()
            return

        has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        if not has_display:
            print("Napomena: nema grafickog display-a, prozor sa mapom nije otvoren.")
            return
        script = os.path.join(script_dir, "map_window.py")
        cmd = _terminal_command(script, self.path, self.map_title)
        if cmd is None:
            print("Napomena: nisam pronasao terminal emulator za prozor sa mapom.")
            return
        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=script_dir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            self.proc = None
        threading.Thread(target=self._position_loop, daemon=True).start()

    def _position_loop(self):
        pid = self.proc.pid if self.proc else None
        for attempt in range(8):
            position_windows(pid, self.game_title, self.map_title)
            if attempt < 7:
                time.sleep(0.35)

    def update(self, start_room, current_room, player):
        state = build_state(start_room, current_room, player)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        if getattr(self, "err_file", None):
            try:
                self.err_file.flush()
                self.err_file.close()
            except OSError:
                pass
        if getattr(self, "err_path", None):
            try:
                with open(self.err_path, encoding="utf-8", errors="replace") as f:
                    err = f.read().strip()
                if err:
                    print(f"[map error]\n{err}")
                os.remove(self.err_path)
            except OSError:
                pass
        try:
            os.remove(self.path)
        except OSError:
            pass
