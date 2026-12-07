# screen-freeze (X11)

Gèle et verrouille l'écran : une capture de ton bureau reste affichée.
**Ctrl+L** ouvre une demande de mot de passe ; seul celui du **compte courant** (vérifié par PAM)
rend la main. Rien n'est fermé ni suspendu. La capture reste lisible par quiconque passe devant.

## Installation

```bash
sudo apt install python3-xlib        # Debian/Ubuntu   (Fedora: python3-xlib, Arch: python-xlib)
./screen-freeze
```

(Alternative sans paquet système : `pip install python-xlib`.)

## Utilisation

```bash
./screen-freeze --test-password  # à faire une fois : ton mot de passe est-il accepté ?
./screen-freeze --timeout 30     # premier essai : dégel de secours après 30 s
./screen-freeze                  # verrouille ; Ctrl+L, mot de passe, Entrée
```

Dans la demande : Entrée valide, Retour arrière corrige, Ctrl+U efface, Échap annule.
Elle se referme seule après 30 s sans frappe.

Le dégel automatique est **désactivé par défaut**. `--timeout N` déverrouille **sans mot de passe** :
réservé aux essais.

En cas de blocage : `Ctrl+Alt+F3`, connecte-toi, puis `pkill -f screen-freeze`.

La seule sortie sans mot de passe est `pkill -f screen-freeze` (SIGTERM) depuis le même compte.
Ctrl+C, la fermeture du terminal et les autres signaux courants sont ignorés. Ne le lance pas avec `sudo`.

## Limites de sécurité

Pour protéger des données sensibles, préfère le verrou de ta session (`loginctl lock-session`).

- Si le programme plante ou est tué, le bureau redevient accessible (un vrai verrou resterait fermé).
- `Ctrl+Alt+F1..F12` reste possible. Si la session X a été lancée par `startx` depuis une console
  restée ouverte, quelqu'un peut y arrêter le programme.
- Une notification ou une autre fenêtre peut apparaître brièvement par-dessus.
- Le verrou du système (mise en veille, inactivité) peut ne pas pouvoir s'afficher tant que
  screen-freeze tient le clavier.
- Selon la configuration PAM (`pam_faillock`), plusieurs erreurs peuvent bloquer le compte un moment.
- Un compte sans mot de passe ne peut pas déverrouiller : vérifie avec `--test-password`.

## À savoir

- **X11 uniquement.** Sur une session Wayland, le programme refuse de démarrer avec un message
  (sous Wayland il ne gèlerait que les applications XWayland, pas le bureau). À l'écran de
  connexion, choisis la session « Xorg » / « X11 » (roue dentée).
- Si un menu ou un autre programme tient déjà le clavier/la souris, il faut le fermer et réessayer.

## Testé / non testé

Testé (Xvfb, Debian/Ubuntu, Python 3.13, sans gestionnaire de fenêtres) : Ctrl+L seul ne déverrouille
pas, mauvais mot de passe refusé, vrai PAM (`common-auth`) avec un utilisateur non root, clavier belge
(accents, AltGr, touche morte), Échap / Retour arrière / Ctrl+U, signaux, timeout, refus sous Wayland.

**Non testé :** un vrai bureau (GNOME/KDE/XFCE sous Xorg), plusieurs écrans, un vrai clavier,
Fedora/Arch (`system-auth`), méthodes de saisie IBus/fcitx, comptes LDAP ou empreinte digitale.

## Organisation

```
screen-freeze        lanceur (./screen-freeze)
freeze/config.py     réglages : touche (l), délais, services PAM
freeze/auth.py       vérification du mot de passe (PAM)
freeze/keyboard.py   frappe -> texte selon la disposition (libX11)
freeze/x11_freeze.py X11 : capture, fenêtre plein écran, clavier/souris, tout rendre
freeze/main.py       options, vérifications (Wayland refusé), signaux
tests/               tests (Xvfb)
```

## Tests

```bash
sudo apt install xvfb xdotool x11-xkb-utils && pip install pytest python-xlib
python3 -m pytest tests
```
