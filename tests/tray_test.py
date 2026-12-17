# Tray icon images, the tray itself, and "start with Windows" (on a throwaway registry key, removed afterwards).
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "laptop"))
import tray

for c in tray.DOTS:
    im = tray.make_image(c)
    assert im.size == (64, 64) and im.mode == "RGBA"
assert tray.make_image("green").getpixel((50, 50))[:3] == tray.DOTS["green"]   # the dot is where the eye looks for it

t = tray.Tray()
assert t.start(), "tray icon could not start (pystray/Pillow missing?)"
t.set_status("green", "Ready"); assert t.icon.title == "GH Songsmith: Ready"
t.events.put("show"); assert t.events.get_nowait() == "show"
t.stop(); assert t.icon is None

key = r"Software\GHSongsmithTest\Run"
assert not tray.autostart_enabled(key)
tray.set_autostart(True, r'"C:\x\GH-Songsmith.exe" --background', key); assert tray.autostart_enabled(key)
tray.set_autostart(False, "", key); assert not tray.autostart_enabled(key)
import winreg; winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key); winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\GHSongsmithTest")
print("TRAY OK")
