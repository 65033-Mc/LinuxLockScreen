"""Vérification du mot de passe du compte courant via PAM (ctypes, aucune dépendance)."""

import ctypes
import ctypes.util
import os
import pwd
from ctypes import CFUNCTYPE, POINTER, c_char_p, c_int, c_size_t, c_void_p

from . import config

PAM_SUCCESS = 0
PAM_BUF_ERR = 5
PAM_CONV_ERR = 19
PAM_PROMPT_ECHO_OFF = 1


class AuthError(RuntimeError):
    """PAM inutilisable (message lisible pour l'utilisateur)."""


class _Message(ctypes.Structure):
    _fields_ = [("style", c_int), ("msg", c_char_p)]


class _Response(ctypes.Structure):
    _fields_ = [("resp", c_void_p), ("retcode", c_int)]


_CONV = CFUNCTYPE(c_int, c_int, POINTER(POINTER(_Message)), POINTER(POINTER(_Response)), c_void_p)


class _Conv(ctypes.Structure):
    _fields_ = [("conv", _CONV), ("appdata", c_void_p)]


def current_user():
    """Nom du compte qui lance le programme (d'après l'uid, pas d'après $USER)."""
    return pwd.getpwuid(os.getuid()).pw_name


class Authenticator:
    def __init__(self):
        try:
            self.pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
            self.libc = ctypes.CDLL(None)
        except OSError as e:
            raise AuthError(f"bibliothèque PAM introuvable : {e}")
        self.pam.pam_start.argtypes = [c_char_p, c_char_p, POINTER(_Conv), POINTER(c_void_p)]
        self.pam.pam_authenticate.argtypes = [c_void_p, c_int]
        self.pam.pam_end.argtypes = [c_void_p, c_int]
        # PAM libère lui-même les réponses : elles doivent venir de malloc.
        self.libc.calloc.argtypes = [c_size_t, c_size_t]
        self.libc.calloc.restype = c_void_p
        self.libc.strdup.argtypes = [c_char_p]
        self.libc.strdup.restype = c_void_p

        self.user = current_user()
        # Jamais de repli sur le service « other » : il refuse tout, on resterait bloqué.
        self.service = next((s for s in config.PAM_SERVICES
                             if os.path.exists(os.path.join("/etc/pam.d", s))), None)
        if self.service is None:
            raise AuthError("aucun service PAM utilisable dans /etc/pam.d "
                            f"(cherché : {', '.join(config.PAM_SERVICES)}).")

    def check(self, password):
        """True seulement si PAM accepte le mot de passe. Toute autre issue : False."""
        if not password or "\0" in password:
            return False
        secret = password.encode("utf-8")

        def conv(n, messages, responses, _data):
            mem = self.libc.calloc(n, ctypes.sizeof(_Response))
            if not mem:
                return PAM_BUF_ERR
            array = ctypes.cast(mem, POINTER(_Response))
            for i in range(n):
                if messages[i].contents.style == PAM_PROMPT_ECHO_OFF:
                    array[i].resp = self.libc.strdup(secret)
            responses[0] = array
            return PAM_SUCCESS

        callback = _Conv(_CONV(conv), None)
        handle = c_void_p()
        if self.pam.pam_start(self.service.encode(), self.user.encode(),
                              ctypes.byref(callback), ctypes.byref(handle)) != PAM_SUCCESS:
            return False
        status = PAM_CONV_ERR
        try:
            status = self.pam.pam_authenticate(handle, 0)
        finally:
            self.pam.pam_end(handle, status)
        return status == PAM_SUCCESS
