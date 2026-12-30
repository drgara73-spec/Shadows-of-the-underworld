import json
import os
import re
import sys
import time
import tkinter as tk

from map_view import render_panel

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
FONT_SIZE = 10


def main():
    state_path = sys.argv[1] if len(sys.argv) > 1 else None
    title = sys.argv[2] if len(sys.argv) > 2 else "MAPA"
    geom_args = sys.argv[3:7]

    root = tk.Tk()
    root.title(title)
    root.configure(bg="#0c0f14")
    if len(geom_args) == 4:
        x, y, w, h = (int(v) for v in geom_args)
        win_w = max(420, min(w, int(w * 0.72)))
        win_h = max(360, min(h, int(h * 0.78)))
        win_x = x + max(0, (w - win_w) // 2)
        win_y = y + max(0, (h - win_h) // 2)
        root.geometry(f"{win_w}x{win_h}+{win_x}+{win_y}")
    else:
        root.geometry("560x520")

    text = tk.Text(
        root,
        bg="#0c0f14",
        fg="#d8dee9",
        insertbackground="#d8dee9",
        relief="flat",
        wrap="none",
        state="disabled",
        font=("Consolas", FONT_SIZE),
        padx=10,
        pady=10,
    )
    text.pack(fill="both", expand=True)

    last_rendered = [""]
    last_state = [None]

    def tick():
        state = None
        if state_path and os.path.exists(state_path):
            for _ in range(3):
                try:
                    with open(state_path, encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        state = loaded
                        last_state[0] = loaded
                        break
                except (OSError, json.JSONDecodeError):
                    time.sleep(0.03)

        if state is None:
            state = last_state[0]

        root.update_idletasks()
        char_w = max(7, int(FONT_SIZE * 0.62))
        char_h = max(12, int(FONT_SIZE * 1.32))
        cols = max(44, (text.winfo_width() - 20) // char_w)
        rows = max(28, (text.winfo_height() - 20) // char_h)

        panel = render_panel(state, cols, rows)
        lines = panel.splitlines() if isinstance(panel, str) else list(panel)
        rendered = "\n".join(_ANSI_RE.sub("", line) for line in lines)
        if rendered != last_rendered[0]:
            last_rendered[0] = rendered
            text.config(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", rendered)
            text.config(state="disabled")

        root.after(150, tick)

    tick()
    root.mainloop()


if __name__ == "__main__":
    main()
