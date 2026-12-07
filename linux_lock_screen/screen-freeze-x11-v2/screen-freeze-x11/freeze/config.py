"""Réglages (modifie ici si besoin)."""

UNLOCK_KEY = "l"          # touche qui ouvre la demande de mot de passe, avec Ctrl  (Ctrl+L)
DEFAULT_TIMEOUT = 0       # dégel auto SANS mot de passe après N secondes (0 = jamais)
GRAB_RETRIES = 30         # tentatives pour obtenir clavier/souris (30 x 0,1 s)
PROMPT_IDLE = 30          # secondes sans frappe avant de refermer la demande de mot de passe
MAX_PASSWORD = 512        # longueur maximale (limite de PAM)
# Services PAM essayés dans l'ordre (le premier présent dans /etc/pam.d est utilisé)
PAM_SERVICES = ("screen-freeze", "common-auth", "system-auth", "login")
