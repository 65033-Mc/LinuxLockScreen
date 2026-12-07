"""Touches -> texte, selon la disposition active (AZERTY, AltGr, touches mortes).

python-xlib ne sait pas le faire : on passe par libX11 (Xutf8LookupString).
"""

import ctypes
import ctypes.util
import locale
from ctypes import CFUNCTYPE, POINTER, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

KEY_PRESS = 2
XIM_PREEDIT_NOTHING = 0x0008
XIM_STATUS_NOTHING = 0x0400


# Le gestionnaire d'erreurs par défaut de libX11 quitte le programme (= déverrouillage).
_IGNORE_ERRORS = CFUNCTYPE(c_int, c_void_p, c_void_p)(lambda _display, _event: 0)


class KeyboardError(RuntimeError):
    pass


class _KeyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int),
                ("display", c_void_p), ("window", c_ulong), ("root", c_ulong),
                ("subwindow", c_ulong), ("time", c_ulong), ("x", c_int), ("y", c_int),
                ("x_root", c_int), ("y_root", c_int), ("state", c_uint),
                ("keycode", c_uint), ("same_screen", c_int)]


class _Event(ctypes.Union):
    _fields_ = [("type", c_int), ("key", _KeyEvent), ("pad", c_long * 24)]


class KeyTranslator:
    def __init__(self, window_id):
        try:
            x = self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        except OSError as e:
            raise KeyboardError(f"libX11 introuvable : {e}")

        def declare(name, restype, *argtypes):
            fn = getattr(x, name)
            fn.restype, fn.argtypes = restype, list(argtypes) or None

        declare("XOpenDisplay", c_void_p, c_char_p)
        declare("XSetErrorHandler", c_void_p, c_void_p)
        declare("XmbResetIC", c_void_p, c_void_p)
        declare("XFree", c_int, c_void_p)
        x.XSetErrorHandler(_IGNORE_ERRORS)
        declare("XCloseDisplay", c_int, c_void_p)
        declare("XSetLocaleModifiers", c_char_p, c_char_p)
        declare("XOpenIM", c_void_p, c_void_p, c_void_p, c_char_p, c_char_p)
        declare("XCloseIM", c_int, c_void_p)
        x.XCreateIC.restype = c_void_p          # variadique : pas d'argtypes
        declare("XDestroyIC", None, c_void_p)
        declare("XSetICFocus", None, c_void_p)
        declare("XPending", c_int, c_void_p)
        declare("XNextEvent", c_int, c_void_p, POINTER(_Event))
        declare("XFilterEvent", c_int, POINTER(_Event), c_ulong)
        declare("Xutf8LookupString", c_int, c_void_p, POINTER(_KeyEvent), c_char_p, c_int,
                POINTER(c_ulong), POINTER(c_int))

        # Locale de l'utilisateur ; à défaut C.UTF-8, pour que les accents passent quand même.
        for name in ("", "C.UTF-8"):
            try:
                locale.setlocale(locale.LC_CTYPE, name)
            except locale.Error:
                continue
            if locale.nl_langinfo(locale.CODESET) == "UTF-8":
                break

        self.window = window_id
        self.im = self.ic = None
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise KeyboardError("impossible d'ouvrir l'écran X pour lire le clavier.")
        x.XSetLocaleModifiers(b"@im=none")      # composition locale, sans serveur IBus/fcitx
        self.im = x.XOpenIM(self.d, None, None, None)
        if self.im:
            self.ic = x.XCreateIC(
                c_void_p(self.im),
                c_char_p(b"inputStyle"), c_long(XIM_PREEDIT_NOTHING | XIM_STATUS_NOTHING),
                c_char_p(b"clientWindow"), c_ulong(window_id),
                c_char_p(b"focusWindow"), c_ulong(window_id),
                c_void_p(None))
        if not self.ic:
            self.close()
            raise KeyboardError("impossible d'initialiser la saisie clavier (XIM).")
        x.XSetICFocus(self.ic)

    def text(self, keycode, state):
        """Texte produit par cet appui ('' pour Maj, une touche morte en attente, etc.)."""
        ev = _Event()
        while self.x.XPending(self.d):          # prend en compte un changement de disposition
            self.x.XNextEvent(self.d, ctypes.byref(ev))
            self.x.XFilterEvent(ctypes.byref(ev), 0)
        ev = _Event()
        k = ev.key
        k.type, k.display, k.window = KEY_PRESS, self.d, self.window
        k.keycode, k.state, k.same_screen = keycode, state, 1
        if not self.x.XFilterEvent(ctypes.byref(ev), self.window):
            return self._lookup(k)
        # Fin d'une composition (^ puis e) : Xlib remet en file un KeyPress de keycode 0
        # qui porte le caractère composé.
        result = ""
        while self.x.XPending(self.d):
            self.x.XNextEvent(self.d, ctypes.byref(ev))
            if (not self.x.XFilterEvent(ctypes.byref(ev), 0)
                    and ev.type == KEY_PRESS and ev.key.keycode == 0):
                result += self._lookup(ev.key)
        return result

    def reset(self):
        """Abandonne une composition en cours (touche morte restée en attente)."""
        pending = self.x.XmbResetIC(self.ic)
        if pending:
            self.x.XFree(pending)

    def _lookup(self, key_event):
        buf = ctypes.create_string_buffer(64)
        keysym, status = c_ulong(), c_int()
        n = self.x.Xutf8LookupString(self.ic, ctypes.byref(key_event), buf, len(buf),
                                     ctypes.byref(keysym), ctypes.byref(status))
        # status 2 = XLookupChars, 4 = XLookupBoth : les seuls cas avec du texte
        if status.value not in (2, 4):
            return ""
        return buf.raw[:n].decode("utf-8", "ignore")

    def close(self):
        if self.ic:
            self.x.XDestroyIC(self.ic)
        if self.im:
            self.x.XCloseIM(self.im)
        if self.d:
            self.x.XCloseDisplay(self.d)
        self.d = self.im = self.ic = None
