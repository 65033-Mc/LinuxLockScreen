"""Programme principal : options, vérifications, signaux, puis verrouillage."""

import argparse
import getpass
import os
import signal
import sys
import time

from . import config
from .auth import AuthError, Authenticator


class Stop:
    """Demande d'arrêt sûre dans un handler de signal (tube lisible par select)."""

    def __init__(self):
        self.r, self.w = os.pipe()
        os.set_blocking(self.r, False)
        os.set_blocking(self.w, False)
        self.requested = False

    def fileno(self):
        return self.r

    def __call__(self, *_):
        self.requested = True
        try:
            os.write(self.w, b"x")
        except OSError:
            pass


def die(msg, code=1):
    print(f"screen-freeze : {msg}", file=sys.stderr)
    sys.exit(code)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Gèle et verrouille l'écran ; Ctrl+L puis mot de passe pour déverrouiller.")
    ap.add_argument("--timeout", type=int, default=config.DEFAULT_TIMEOUT,
                    help="pour les essais : dégel après N secondes SANS mot de passe, "
                         f"0 = jamais (default {config.DEFAULT_TIMEOUT})")
    ap.add_argument("--test-password", action="store_true",
                    help="vérifie dans le terminal que ton mot de passe est accepté, sans rien geler")
    args = ap.parse_args(argv)
    if args.timeout < 0:
        die("--timeout doit être >= 0", 2)

    # Avec sudo, le « compte courant » serait root : son mot de passe serait demandé.
    if os.getuid() == 0 and os.environ.get("SUDO_USER", "root") != "root":
        die("ne lance pas screen-freeze avec sudo : c'est le mot de passe de root qui serait demandé.")

    try:
        auth = Authenticator()
    except AuthError as e:
        die(str(e))
    if args.test_password:
        if auth.check(getpass.getpass(f"Mot de passe de {auth.user} : ")):
            print(f"OK : mot de passe accepté (service PAM « {auth.service} »).")
            return
        die(f"mot de passe refusé (service PAM « {auth.service} ») : ne verrouille pas "
            "tant que ce test échoue.")

    # Sous Wayland, DISPLAY désigne XWayland : on ne gèlerait que les applis X11. On refuse.
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        die("session Wayland détectée. screen-freeze ne marche que sous X11 : "
            "connecte-toi avec une session 'Xorg' / 'X11' (roue dentée sur l'écran de connexion).")
    if not os.environ.get("DISPLAY"):
        die("aucun écran X trouvé ($DISPLAY n'est pas défini).")

    try:
        from .x11_freeze import Freezer, FreezeError
    except ImportError:
        die("python-xlib manque. Installe-le : sudo apt install python3-xlib  (ou : pip install python-xlib)")

    stop = Stop()
    # SIGTERM reste la sortie de secours (pkill). Les autres signaux, par exemple un terminal
    # qui se ferme, ne doivent pas déverrouiller.
    signal.signal(signal.SIGTERM, stop)
    for s in (signal.SIGINT, signal.SIGHUP, signal.SIGQUIT, signal.SIGUSR1,
              signal.SIGUSR2, signal.SIGALRM, signal.SIGPIPE):
        signal.signal(s, signal.SIG_IGN)

    fz = None
    try:
        fz = Freezer(auth)
        fz.freeze()
        deadline = time.monotonic() + args.timeout if args.timeout else None
        fz.wait_unlock(stop, deadline)
    except FreezeError as e:
        fz and fz.release()
        die(str(e))
    finally:
        if fz is not None:
            fz.release()      # toujours rendre clavier et souris
