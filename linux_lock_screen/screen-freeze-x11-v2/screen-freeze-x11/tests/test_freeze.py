"""Integration tests on a private Xvfb. Need Xvfb and xdotool."""
import os, shutil, signal, subprocess, sys, time
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "screen-freeze")
DISPLAY = ":96"
PASSWORD = "s3cret"
# Le vrai programme, avec PAM remplacé par une comparaison (uniquement dans les tests).
FAKE = f"""
import sys; sys.path.insert(0, {ROOT!r})
from freeze import auth, main
auth.Authenticator.check = lambda self, p: p == {PASSWORD!r}
main.main()
"""
pytestmark = pytest.mark.skipif(not (shutil.which("Xvfb") and shutil.which("xdotool")),
                                reason="needs Xvfb and xdotool")


@pytest.fixture(scope="module")
def xserver():
    p = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "800x600x24"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    yield
    p.terminate(); p.wait()


def env(**extra):
    e = dict(os.environ)
    e.pop("XDG_SESSION_TYPE", None)
    e.pop("WAYLAND_DISPLAY", None)
    e.update(DISPLAY=DISPLAY, **extra)
    return e


def start(*args, **extra):
    p = subprocess.Popen([sys.executable, "-c", FAKE, *args], env=env(**extra), stderr=subprocess.PIPE)
    time.sleep(1.5)
    return p


def grabs():
    from Xlib import X, display
    d = display.Display(DISPLAY); r = d.screen().root
    k = r.grab_keyboard(True, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)
    m = r.grab_pointer(True, 0, X.GrabModeAsync, X.GrabModeAsync, X.NONE, X.NONE, X.CurrentTime)
    d.ungrab_keyboard(X.CurrentTime); d.ungrab_pointer(X.CurrentTime); d.sync(); d.close()
    return k, m   # 0 = free, 1 = held by someone else


def key(combo):
    subprocess.run(["xdotool", "key", combo], env=env(), check=True)
    time.sleep(0.4)


def type_text(text):
    subprocess.run(["xdotool", "type", "--delay", "30", text], env=env(), check=True)
    time.sleep(0.3)


def unlock(password=PASSWORD):
    key("ctrl+l")
    type_text(password)
    key("Return")


def test_freeze_and_ctrl_l(xserver):
    p = start()
    try:
        assert p.poll() is None
        assert grabs() == (1, 1)
        key("a"); key("ctrl+shift+l"); key("alt+l")
        assert p.poll() is None
        key("ctrl+l")
        assert p.poll() is None                      # Ctrl+L seul ne déverrouille plus
        assert grabs() == (1, 1)
        type_text(PASSWORD); key("Return")
        assert p.wait(timeout=3) == 0
        assert grabs() == (0, 0)
    finally:
        if p.poll() is None: p.kill()


def test_screenshot_is_frozen(xserver):
    from Xlib import X, display
    d = display.Display(DISPLAY); s = d.screen()
    red = s.root.create_window(100, 100, 300, 300, 0, s.root_depth, background_pixel=0xFF0000)
    red.map(); d.sync(); time.sleep(0.3)
    p = start()
    try:
        px = s.root.get_image(150, 150, 1, 1, X.ZPixmap, 0xFFFFFFFF).data
        assert list(px[:3]) == [0, 0, 255]          # BGR: still shows the red window
        red.destroy(); d.sync()                      # window disappears behind the overlay...
        px = s.root.get_image(150, 150, 1, 1, X.ZPixmap, 0xFFFFFFFF).data
        assert list(px[:3]) == [0, 0, 255]          # ...but the frozen picture stays
        unlock(); assert p.wait(timeout=3) == 0
    finally:
        if p.poll() is None: p.kill()
        d.close()


def test_numlock_ok(xserver):
    p = start()
    try:
        subprocess.run(["xdotool", "key", "Num_Lock"], env=env())
        unlock(); assert p.wait(timeout=3) == 0
    finally:
        if p.poll() is None: p.kill()


@pytest.mark.parametrize("sig", [signal.SIGTERM])
def test_signals_release(xserver, sig):
    p = start()
    assert grabs() == (1, 1)
    p.send_signal(sig)
    assert p.wait(timeout=3) == 0
    assert grabs() == (0, 0)


def test_timeout(xserver):
    p = start("--timeout", "2")
    assert p.wait(timeout=5) == 0
    assert grabs() == (0, 0)


def test_default_timeout_is_off(xserver):
    out = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True).stdout
    assert "default 0" in out


def test_sigkill_releases(xserver):
    p = start(); p.kill(); p.wait(); time.sleep(0.5)
    assert grabs() == (0, 0)


def test_refuses_wayland_session(xserver):
    p = subprocess.run([sys.executable, SCRIPT], env=env(XDG_SESSION_TYPE="wayland"),
                       capture_output=True, text=True, timeout=5)
    assert p.returncode == 1 and "Wayland" in p.stderr
    assert grabs() == (0, 0)


@pytest.mark.parametrize("attempt", ["wrong", "", "s3cre", "s3crett"])
def test_bad_password_stays_locked(xserver, attempt):
    p = start()
    try:
        key("ctrl+l")
        if attempt:
            type_text(attempt)
        key("Return")
        assert p.poll() is None and grabs() == (1, 1)
    finally:
        p.kill(); p.wait()


def test_editing_and_escape(xserver):
    p = start()
    try:
        type_text(PASSWORD); key("Return")            # sans Ctrl+L : ignoré
        assert p.poll() is None
        key("ctrl+l"); type_text("junk"); key("Escape")
        key("ctrl+l"); type_text("junk"); key("ctrl+u")
        type_text("s3creX"); key("BackSpace"); type_text("t"); key("Return")
        assert p.wait(timeout=3) == 0
    finally:
        if p.poll() is None: p.kill()


@pytest.mark.skipif(not shutil.which("setxkbmap"), reason="needs setxkbmap")
def test_belgian_layout_dead_key():
    display = ":97"
    x = subprocess.Popen(["Xvfb", display, "-screen", "0", "800x600x24", "-noreset"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    e = env(LC_ALL="C.UTF-8")
    e["DISPLAY"] = display
    p = None
    try:
        time.sleep(1)
        subprocess.run(["setxkbmap", "be"], env=e, check=True)
        code = FAKE.replace(repr(PASSWORD), repr("é@ê1"))
        p = subprocess.Popen([sys.executable, "-c", code, "--timeout", "30"], env=e)
        time.sleep(1.5)
        for args in (["key", "ctrl+l"], ["type", "é@"], ["key", "dead_circumflex", "e"],
                     ["type", "1"], ["key", "Return"]):
            subprocess.run(["xdotool", args[0], "--delay", "100", *args[1:]], env=e, check=True)
            time.sleep(0.4)
        assert p.wait(timeout=3) == 0
    finally:
        if p and p.poll() is None: p.kill()
        x.terminate(); x.wait()


@pytest.mark.parametrize("sig", ["SIGINT", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGALRM"])
def test_other_signals_stay_locked(xserver, sig):
    p = start()
    try:
        p.send_signal(getattr(signal, sig)); time.sleep(0.5)
        assert p.poll() is None and grabs() == (1, 1)
    finally:
        p.kill(); p.wait()


@pytest.mark.parametrize("attack", ["unmap", "destroy", "move"])
def test_window_tampering(xserver, attack):
    from Xlib import X, display
    p = start()
    d = display.Display(DISPLAY); root = d.screen().root

    def overlay():
        return [w for w in root.query_tree().children
                if w.get_attributes().override_redirect
                and w.get_attributes().map_state == X.IsViewable]

    try:
        w = overlay()[-1]
        if attack == "move":
            w.configure(x=700, y=500, width=10, height=10)
        else:
            getattr(w, attack)()
        d.sync(); time.sleep(0.8)
        assert p.poll() is None and grabs() == (1, 1)
        g = overlay()[-1].get_geometry()
        assert (g.x, g.y, g.width, g.height) == (0, 0, 800, 600)
        unlock(); assert p.wait(timeout=3) == 0      # la saisie marche toujours
    finally:
        if p.poll() is None: p.kill()
        d.close()


def test_error_does_not_unlock(xserver):
    code = FAKE.replace("main.main()", """
from freeze import x11_freeze
def boom(self): raise RuntimeError("boom")
x11_freeze.Freezer._monitor = boom
main.main()
""")
    p = subprocess.Popen([sys.executable, "-c", code], env=env(), stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5); key("ctrl+l"); time.sleep(0.5)
        assert p.poll() is None and grabs() == (1, 1)
    finally:
        p.kill(); p.wait()


def test_abandoned_dead_key(xserver):
    p = start(LC_ALL="C.UTF-8")
    try:
        key("ctrl+l"); key("dead_circumflex"); key("Escape")
        unlock(); assert p.wait(timeout=3) == 0
    finally:
        if p.poll() is None: p.kill()


def test_refuses_sudo(xserver):
    if os.getuid() != 0:
        pytest.skip("needs root")
    p = subprocess.run([sys.executable, SCRIPT], env=env(SUDO_USER="someone"),
                       capture_output=True, text=True, timeout=5)
    assert p.returncode == 1 and "sudo" in p.stderr
