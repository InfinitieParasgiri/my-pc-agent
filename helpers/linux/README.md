# Linux Optional System Packages

`my-pc-agent` works out-of-the-box with `pyautogui` on X11, and automatically unlocks native Linux features when these OS packages are installed:

## Ubuntu / Debian (X11)
```bash
sudo apt install python3-tk python3-dev scrot wmctrl xdotool imagemagick gir1.2-atspi-2.0
```

## Ubuntu / Debian (Wayland)
```bash
sudo apt install grim ydotool gir1.2-atspi-2.0
```
