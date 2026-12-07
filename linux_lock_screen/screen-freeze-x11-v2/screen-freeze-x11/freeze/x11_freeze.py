"""Partie X11 : capture, fenêtre plein écran, clavier/souris, demande de mot de passe."""

import select
import sys
import time

from Xlib import X, XK, display, error

from . import config
from .keyboard import KeyboardError, KeyTranslator


class FreezeError(RuntimeError):
    """Impossible de geler l'écran (message lisible pour l'utilisateur)."""


class Freezer:
    def __init__(self, auth):
        self.auth = auth
        try:
            self.d = display.Display()
        except Exception as e:
            raise FreezeError(f"impossible d'ouvrir l'écran X : {e}")
        self.win = self.pix = self.cursor = None
        self.keys = self.gc = self.font = None
        self.kb = self.ptr = False
        self.codes = set()
        self.typed = None         # None : pas de demande affichée ; sinon liste de caractères
        self.message = ""
        self.typed_at = 0.0
        self.lost = False         # fenêtre ou grab perdus : à reprendre

    # --- geler -------------------------------------------------------------
    def freeze(self):
        d = self.d
        screen = d.screen()
        root = screen.root
        g = root.get_geometry()
        width, height, depth = g.width, g.height, screen.root_depth

        self._find_unlock_codes()
        if not self.codes:
            raise FreezeError(f"la touche '{config.UNLOCK_KEY}' n'existe pas sur ce clavier.")

        self.pix = self._screenshot(root, width, height, depth)
        self.root, self.size = root, (width, height)
        blank = root.create_pixmap(1, 1, 1)                   # curseur invisible
        self.cursor = blank.create_cursor(blank, (0, 0, 0), (0, 0, 0), 0, 0)
        blank.free()
        self.font = d.open_font("10x20") or d.open_font("fixed")
        root.change_attributes(event_mask=X.StructureNotifyMask)     # changements d'écran
        self._create_window()

        self._grab("le clavier", self._grab_keyboard)
        self.kb = True
        self._grab("la souris", self._grab_pointer)
        self.ptr = True
        d.sync()

    def _find_unlock_codes(self):
        keysym = XK.string_to_keysym(config.UNLOCK_KEY)
        codes = {c for c, _ in self.d.keysym_to_keycodes(keysym)}
        if codes:
            self.codes = codes       # sinon (disposition sans « l ») on garde les anciens
        elif not self.codes:
            raise FreezeError(f"la touche '{config.UNLOCK_KEY}' n'existe pas sur ce clavier.")

    def _create_window(self):
        d, screen = self.d, self.d.screen()
        self.win = self.root.create_window(
            0, 0, *self.size, 0, screen.root_depth, X.InputOutput, X.CopyFromParent,
            override_redirect=True, background_pixmap=self.pix,
            event_mask=(X.KeyPressMask | X.ExposureMask | X.VisibilityChangeMask
                        | X.StructureNotifyMask))
        self.win.change_attributes(cursor=self.cursor)
        self.gc = self.win.create_gc(font=self.font, foreground=screen.white_pixel,
                                     background=screen.black_pixel)
        self.white, self.black = screen.white_pixel, screen.black_pixel
        self.win.map()
        self.win.configure(stack_mode=X.Above)
        d.sync()
        if self.keys is not None:
            self.keys.close()
            self.keys = None
        try:      # avant de geler : sans saisie clavier, on ne pourrait plus déverrouiller
            self.keys = KeyTranslator(self.win.id)
        except KeyboardError as e:
            raise FreezeError(str(e))

    def _grab_keyboard(self):
        return self.win.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)

    def _grab_pointer(self):
        return self.win.grab_pointer(
            False, X.ButtonPressMask | X.ButtonReleaseMask | X.PointerMotionMask,
            X.GrabModeAsync, X.GrabModeAsync, self.win, self.cursor, X.CurrentTime)

    def _restore(self):
        """Un autre client a touché à la fenêtre : la remettre et reprendre clavier et souris."""
        self.lost = True                     # reste vrai (donc réessai) tant que tout n'est pas repris
        try:
            attrs = self.win.get_attributes()
        except (error.BadWindow, error.BadDrawable):
            self._create_window()            # fenêtre détruite
            attrs = self.win.get_attributes()
        if attrs.map_state != X.IsViewable:
            self.win.map()
        self.win.configure(x=0, y=0, width=self.size[0], height=self.size[1],
                           stack_mode=X.Above)
        self.lost = not (self._grab_keyboard() == X.GrabSuccess
                         and self._grab_pointer() == X.GrabSuccess)
        self.d.flush()

    def _screenshot(self, root, width, height, depth):
        """Capture par bandes, pour rester sous la taille max d'une requête X."""
        pix = root.create_pixmap(width, height, depth)
        gc = pix.create_gc()
        max_bytes = max(self.d.display.info.max_request_length * 4 - 1024, 65536)
        band = max(1, min(height, max_bytes // (width * 4)))
        for y in range(0, height, band):
            h = min(band, height - y)
            img = root.get_image(0, y, width, h, X.ZPixmap, 0xFFFFFFFF)
            pix.put_image(gc, 0, y, width, h, X.ZPixmap, depth, 0, img.data)
        gc.free()
        return pix

    def _grab(self, label, fn):
        for _ in range(config.GRAB_RETRIES):      # un menu ouvert peut tenir le grab un instant
            if fn() == X.GrabSuccess:
                return
            time.sleep(0.1)
        raise FreezeError(f"impossible de prendre {label} : un autre programme le tient "
                          "(ferme les menus ouverts et réessaie).")

    # --- attendre Ctrl+L puis le mot de passe --------------------------------
    def wait_unlock(self, stop, deadline):
        """Bloque jusqu'au bon mot de passe, un signal (stop.requested) ou le délai."""
        idle = None                        # moment où la demande se referme faute de frappe
        while not stop.requested:
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                return "timeout"
            if idle is not None and now >= idle:
                self._close_prompt()
                idle = None
            try:
                while self.d.pending_events():
                    if self._handle(self.d.next_event()):
                        return "unlocked"
                    if self.typed is None:
                        idle = None
                    elif idle is None or self.typed_at > idle - config.PROMPT_IDLE:
                        idle = self.typed_at + config.PROMPT_IDLE
                if self.lost:
                    self._restore()
                self.d.flush()
            except error.ConnectionClosedError:
                raise                        # le serveur X n'existe plus
            except Exception as e:           # une erreur ne doit jamais déverrouiller
                self._warn(f"erreur ignorée : {e!r}")
                self.lost = True
                time.sleep(0.1)
            waits = [t - time.monotonic() for t in (deadline, idle) if t is not None]
            if self.lost:
                waits.append(0.1)
            select.select([self.d.fileno(), stop.fileno()], [], [],
                          max(0, min(waits)) if waits else None)
        return "signal"

    def _handle(self, ev):
        """Traite un événement X. True si la session doit être déverrouillée."""
        if ev.type == X.KeyPress:
            self.typed_at = time.monotonic()
            return self._key(ev)
        if ev.type == X.Expose and ev.count == 0:
            self._draw()
        elif ev.type == X.VisibilityNotify and ev.state != X.VisibilityUnobscured:
            self.win.configure(stack_mode=X.Above)     # rien ne doit passer devant
        elif ev.type == X.MappingNotify:               # disposition ou clavier changé
            self.d.refresh_keyboard_mapping(ev)
            self._find_unlock_codes()
        elif ev.type in (X.UnmapNotify, X.DestroyNotify) and ev.window.id == self.win.id:
            self.lost = True
        elif ev.type == X.ConfigureNotify:
            if ev.window.id == self.root.id:           # écran redimensionné / branché
                self.size = (ev.width, ev.height)
                self.lost = True
            elif ev.window.id == self.win.id and (ev.x, ev.y, ev.width, ev.height) != (0, 0, *self.size):
                self.lost = True                       # déplacée ou réduite
        return False

    @staticmethod
    def _warn(msg):
        try:
            print(f"screen-freeze : {msg}", file=sys.stderr, flush=True)
        except OSError:
            pass

    def _key(self, ev):
        """Traite un appui. True si le bon mot de passe vient d'être validé."""
        # Ctrl seul (NumLock et CapsLock ignorés)
        ctrl_only = (ev.state & 0xFF & ~(X.LockMask | X.Mod2Mask)) == X.ControlMask
        if self.typed is None:
            if ctrl_only and ev.detail in self.codes:
                self.typed, self.message = [], ""
                self.keys.reset()
                self._draw()
            return False

        sym = self.d.keycode_to_keysym(ev.detail, 0)
        if sym == XK.XK_Escape:
            self._close_prompt()
            return False
        if sym in (XK.XK_Return, XK.XK_KP_Enter):
            return self._submit()
        if sym == XK.XK_BackSpace:
            self.keys.reset()
            del self.typed[-1:]
        elif ctrl_only:
            if sym == XK.XK_u:                    # Ctrl+U : tout effacer
                self.keys.reset()
                self.typed.clear()
        else:
            text = self.keys.text(ev.detail, ev.state)
            self.typed.extend(c for c in text if c.isprintable())
            del self.typed[config.MAX_PASSWORD:]
            if text:
                self.message = ""
        self._draw()
        return False

    def _submit(self):
        if not self.typed:
            return False
        password = "".join(self.typed)
        self.typed.clear()
        self.message = "Vérification..."
        self._draw()
        self.d.sync()
        try:
            ok = self.auth.check(password)
        except Exception as e:          # en cas de panne on reste verrouillé
            self._warn(f"erreur PAM : {e}")
            ok = False
        if ok:
            return True
        # ce qui a été tapé pendant la vérification est jeté (les autres événements sont traités)
        self.d.sync()
        while self.d.pending_events():
            ev = self.d.next_event()
            if ev.type != X.KeyPress:
                self._handle(ev)
        self.message = "Mot de passe incorrect"
        self._draw()
        return False

    # --- la demande de mot de passe -----------------------------------------
    def _monitor(self):
        """(x, y, largeur, hauteur) de l'écran physique sous la souris."""
        root = self.d.screen().root
        if self.d.has_extension("XINERAMA"):
            p = root.query_pointer()
            for s in self.d.xinerama_query_screens().screens:
                if s.x <= p.root_x < s.x + s.width and s.y <= p.root_y < s.y + s.height:
                    return s.x, s.y, s.width, s.height
        g = root.get_geometry()
        return 0, 0, g.width, g.height

    def _draw(self):
        if self.typed is None:
            return
        mx, my, mw, mh = self._monitor()
        w, h = 420, 140
        x, y = mx + (mw - w) // 2, my + (mh - h) // 2
        self.gc.change(foreground=self.black)
        self.win.fill_rectangle(self.gc, x, y, w, h)
        self.gc.change(foreground=self.white)
        self.win.rectangle(self.gc, x + 4, y + 4, w - 9, h - 9)
        lines = (f"Session verrouillée : {self.auth.user}"[:38],
                 "Mot de passe : " + "*" * min(len(self.typed), 22),
                 self.message or "Entrée : valider   Échap : annuler")
        for i, line in enumerate(lines):
            self.win.image_text(self.gc, x + 20, y + 40 + 36 * i, line.encode("latin-1", "replace"))
        self.d.flush()

    def _close_prompt(self):
        self.typed, self.message = None, ""
        self.win.clear_area()            # réaffiche la capture figée
        self.d.flush()

    # --- tout rendre -------------------------------------------------------
    def release(self):
        """Rend clavier et souris et supprime la fenêtre. Sûr à appeler plusieurs fois."""
        for fn, held in ((self.d.ungrab_keyboard, self.kb), (self.d.ungrab_pointer, self.ptr)):
            if held:
                try:
                    fn(X.CurrentTime)
                except Exception:
                    pass
        self.kb = self.ptr = False
        self.typed = None
        if self.keys is not None:
            self.keys.close()
            self.keys = None
        try:
            if self.win is not None:
                self.win.destroy()
            if self.pix is not None:
                self.pix.free()
            if self.cursor is not None:
                self.cursor.free()
            self.win = self.pix = self.cursor = None
            self.d.sync()
            self.d.close()
        except Exception:
            pass
