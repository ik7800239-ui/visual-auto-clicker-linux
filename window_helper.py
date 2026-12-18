"""X11 window focus-preservation and background-window click helpers (Linux/other safe)."""
from __future__ import annotations

import ctypes
import ctypes.util
import shutil
import subprocess
import sys
from typing import Optional, Tuple


class _XButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XClientData(ctypes.Union):
    _fields_ = [
        ("b", ctypes.c_char * 20),
        ("s", ctypes.c_short * 10),
        ("l", ctypes.c_long * 5),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", _XClientData),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xbutton", _XButtonEvent),
        ("xclient", _XClientMessageEvent),
        ("pad", ctypes.c_long * 24),
    ]


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


def _load_x11():
    if not sys.platform.startswith("linux"):
        return None
    path = ctypes.util.find_library("X11") or "libX11.so.6"
    try:
        x11 = ctypes.CDLL(path)
    except OSError:
        return None

    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XCloseDisplay.restype = ctypes.c_int
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XGetInputFocus.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int),
    ]
    x11.XGetInputFocus.restype = ctypes.c_int
    x11.XGetWindowProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
    ]
    x11.XGetWindowProperty.restype = ctypes.c_int
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XFree.restype = ctypes.c_int
    x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
    x11.XFetchName.restype = ctypes.c_int
    x11.XQueryPointer.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x11.XQueryPointer.restype = ctypes.c_int
    x11.XTranslateCoordinates.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
    ]
    x11.XTranslateCoordinates.restype = ctypes.c_int
    x11.XSendEvent.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
        ctypes.c_long, ctypes.POINTER(_XEvent),
    ]
    x11.XSendEvent.restype = ctypes.c_int
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XFlush.restype = ctypes.c_int
    x11.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    x11.XSetInputFocus.restype = ctypes.c_int
    return x11


_X11 = _load_x11()
_XDOTOOL = shutil.which("xdotool")


def get_active_window_id() -> Optional[int]:
    """Return currently focused top-level X11 window ID, or None."""
    if _X11 is None:
        return None
    dpy = _X11.XOpenDisplay(None)
    if not dpy:
        return None
    try:
        root = _X11.XDefaultRootWindow(dpy)
        atom = _X11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 1)
        if atom:
            actual_type = ctypes.c_ulong()
            actual_fmt = ctypes.c_int()
            nitems = ctypes.c_ulong()
            bytes_after = ctypes.c_ulong()
            prop = ctypes.POINTER(ctypes.c_ubyte)()
            rc = _X11.XGetWindowProperty(
                dpy, root, atom, 0, 1, 0, 0,
                ctypes.byref(actual_type), ctypes.byref(actual_fmt),
                ctypes.byref(nitems), ctypes.byref(bytes_after), ctypes.byref(prop),
            )
            if rc == 0 and prop:
                try:
                    if nitems.value >= 1 and actual_fmt.value == 32:
                        wid = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
                        if wid:
                            return int(wid)
                finally:
                    _X11.XFree(prop)

        focus_win = ctypes.c_ulong()
        revert_to = ctypes.c_int()
        _X11.XGetInputFocus(dpy, ctypes.byref(focus_win), ctypes.byref(revert_to))
        return int(focus_win.value) if focus_win.value > 1 else None
    except Exception:
        return None
    finally:
        _X11.XCloseDisplay(dpy)


def activate_window_id(wid: Optional[int]) -> bool:
    """Restore keyboard/window focus back to `wid` (e.g. user's browser)."""
    if not wid or wid <= 1:
        return False
    if _XDOTOOL:
        try:
            subprocess.run(
                [_XDOTOOL, "windowactivate", str(int(wid))],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5, check=False,
            )
            return True
        except Exception:
            pass
    if _X11 is None:
        return False
    dpy = _X11.XOpenDisplay(None)
    if not dpy:
        return False
    try:
        root = _X11.XDefaultRootWindow(dpy)
        atom = _X11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
        if atom:
            ev = _XEvent()
            ev.xclient.type = 33  # ClientMessage
            ev.xclient.window = ctypes.c_ulong(wid)
            ev.xclient.message_type = atom
            ev.xclient.format = 32
            ev.xclient.data.l[0] = 2  # pager/utility request
            ev.xclient.data.l[1] = 0
            ev.xclient.data.l[2] = 0
            # SubstructureRedirectMask (1<<20) | SubstructureNotifyMask (1<<19)
            _X11.XSendEvent(dpy, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
        _X11.XSetInputFocus(dpy, ctypes.c_ulong(wid), 1, 0)
        _X11.XFlush(dpy)
        return True
    except Exception:
        return False
    finally:
        _X11.XCloseDisplay(dpy)


def get_window_at_point(root_x: int, root_y: int) -> Optional[int]:
    """Find deepest visible X11 child window under global screen (root_x, root_y)."""
    if _X11 is None:
        return None
    dpy = _X11.XOpenDisplay(None)
    if not dpy:
        return None
    try:
        cur = _X11.XDefaultRootWindow(dpy)
        sx, sy = int(root_x), int(root_y)
        for _ in range(12):
            dx = ctypes.c_int()
            dy = ctypes.c_int()
            child = ctypes.c_ulong()
            ok = _X11.XTranslateCoordinates(
                dpy, _X11.XDefaultRootWindow(dpy), cur, sx, sy,
                ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child),
            )
            if not ok or not child.value:
                break
            cur = child.value
        return int(cur) if cur else None
    except Exception:
        return None
    finally:
        _X11.XCloseDisplay(dpy)


def get_window_title(wid: Optional[int]) -> str:
    if not wid or _X11 is None:
        return ""
    dpy = _X11.XOpenDisplay(None)
    if not dpy:
        return ""
    try:
        name_ptr = ctypes.c_char_p()
        if _X11.XFetchName(dpy, ctypes.c_ulong(wid), ctypes.byref(name_ptr)) and name_ptr.value:
            val = name_ptr.value.decode("utf-8", errors="replace")
            _X11.XFree(name_ptr)
            return val
        return f"0x{int(wid):x}"
    except Exception:
        return ""
    finally:
        _X11.XCloseDisplay(dpy)


def send_background_click(
    root_x: int,
    root_y: int,
    click_type: str = "left",
    target_wid: Optional[int] = None,
) -> bool:
    """Click (root_x, root_y) on a background X11 window without moving mouse cursor."""
    if _X11 is None:
        return False
    wid = target_wid or get_window_at_point(root_x, root_y)
    if not wid:
        return False

    button = 3 if click_type == "right" else 1
    clicks = 2 if click_type == "double" else 1

    if _XDOTOOL:
        try:
            dpy = _X11.XOpenDisplay(None)
            lx, ly = int(root_x), int(root_y)
            if dpy:
                try:
                    root = _X11.XDefaultRootWindow(dpy)
                    dx, dy, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
                    if _X11.XTranslateCoordinates(
                        dpy, root, ctypes.c_ulong(wid),
                        int(root_x), int(root_y),
                        ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child),
                    ):
                        lx, ly = int(dx.value), int(dy.value)
                finally:
                    _X11.XCloseDisplay(dpy)
            cmd = [_XDOTOOL, "mousemove", "--window", str(int(wid)), str(lx), str(ly),
                   "click", "--window", str(int(wid))]
            if clicks == 2:
                cmd.extend(["--repeat", "2", "--delay", "60"])
            cmd.append(str(button))
            rc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5, check=False)
            if rc.returncode == 0:
                return True
        except Exception:
            pass

    dpy = _X11.XOpenDisplay(None)
    if not dpy:
        return False
    try:
        root = _X11.XDefaultRootWindow(dpy)
        dx, dy, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        _X11.XTranslateCoordinates(
            dpy, root, ctypes.c_ulong(wid), int(root_x), int(root_y),
            ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child),
        )
        lx, ly = int(dx.value), int(dy.value)
        state_mask = (1 << 8) if button == 1 else (1 << 10)  # Button1Mask / Button3Mask

        for _ in range(clicks):
            for etype, mask, st in (
                (4, 1 << 2, 0),            # ButtonPress, ButtonPressMask
                (5, 1 << 3, state_mask),   # ButtonRelease, ButtonReleaseMask
            ):
                ev = _XEvent()
                ev.xbutton.type = etype
                ev.xbutton.send_event = 1
                ev.xbutton.display = dpy
                ev.xbutton.window = ctypes.c_ulong(wid)
                ev.xbutton.root = root
                ev.xbutton.subwindow = 0
                ev.xbutton.time = 0
                ev.xbutton.x = lx
                ev.xbutton.y = ly
                ev.xbutton.x_root = int(root_x)
                ev.xbutton.y_root = int(root_y)
                ev.xbutton.state = st
                ev.xbutton.button = button
                ev.xbutton.same_screen = 1
                _X11.XSendEvent(dpy, ctypes.c_ulong(wid), 1, mask, ctypes.byref(ev))
        _X11.XFlush(dpy)
        return True
    except Exception:
        return False
    finally:
        _X11.XCloseDisplay(dpy)
