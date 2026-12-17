"""Tray icon with a status dot, and "start with Windows". The tray needs pystray + Pillow; without them the app still works."""
import queue
import sys
import time

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "GH Songsmith"
DOTS = {"green": (63, 185, 80), "amber": (217, 164, 65), "red": (240, 120, 107), "grey": (140, 140, 136)}


def make_image(dot="grey", size=64):
    """The app icon (teal tile, brass note) with a status dot in the corner."""
    from PIL import Image, ImageDraw
    k = 4  # draw big, then shrink, for smooth edges
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = S / 40.0
    d.rounded_rectangle([1 * u, 1 * u, 39 * u, 39 * u], radius=10 * u, fill=(15, 118, 110, 255))
    d.ellipse([15 * u, 21 * u, 22 * u, 28 * u], fill=(233, 179, 95, 255))          # note head
    d.rectangle([20.5 * u, 8 * u, 22.5 * u, 25 * u], fill=(233, 179, 95, 255))      # stem
    d.polygon([(22 * u, 8 * u), (28 * u, 10 * u), (28 * u, 14 * u), (22 * u, 12 * u)], fill=(233, 179, 95, 255))  # flag
    d.rounded_rectangle([8 * u, 30 * u, 32 * u, 33 * u], radius=1.5 * u, fill=(247, 243, 234, 255))  # base line
    cx, cy, r = 31 * u, 31 * u, 8.5 * u
    d.ellipse([cx - r - 2 * u, cy - r - 2 * u, cx + r + 2 * u, cy + r + 2 * u], fill=(17, 18, 20, 255))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=DOTS.get(dot, DOTS["grey"]) + (255,))
    return im.resize((size, size), Image.LANCZOS)


class Tray:
    """Events (what the user chose in the menu) arrive on self.events as 'show', 'pause' or 'quit'."""

    def __init__(self, paused=lambda: False):
        self.events = queue.Queue()
        self.paused = paused
        self.icon = None
        self.status = "Starting"
        self.dot = "amber"

    def start(self):
        try:
            import pystray
            from pystray import Menu, MenuItem as Item
            self.icon = pystray.Icon(
                "gh-songsmith", make_image(self.dot), "GH Songsmith: " + self.status,
                Menu(Item("Open GH Songsmith", lambda i, it: self.events.put("show"), default=True),
                     Item(lambda it: "Status: " + self.status, None, enabled=False),
                     Item(lambda it: "Resume" if self.paused() else "Pause", lambda i, it: self.events.put("pause")),
                     Menu.SEPARATOR,
                     Item("Quit", lambda i, it: self.events.put("quit"))))
            self.icon.run_detached()
            for _ in range(60):          # stopping an icon that is not up yet leaves its thread running forever
                if self.icon.visible:
                    break
                time.sleep(0.05)
            return True
        except Exception:
            self.icon = None
            return False

    def set_status(self, dot, text):
        if not self.icon or (dot, text) == (self.dot, self.status):
            return
        self.dot, self.status = dot, text
        try:
            self.icon.icon = make_image(dot)
            self.icon.title = "GH Songsmith: " + text
            self.icon.update_menu()
        except Exception:
            pass

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None


# ---- start with Windows ----

def autostart_enabled(key=RUN_KEY):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on, command, key=RUN_KEY):
    """Add or remove this program in the current user's Run list (no admin needed)."""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


def autostart_command():
    return '"%s" --background' % sys.executable
