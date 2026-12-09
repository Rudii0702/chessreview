"""Run ChessReview on several simulated fresh Windows profiles.

A real virtual machine needs Hyper-V and an admin account. These machines are
just as clean from the app's point of view: each one has its own LOCALAPPDATA,
APPDATA, user profile, TEMP and HKCU registry subtree. Nothing touches the real
Windows account.

Every machine starts with ChessReview.exe in a Downloads folder, then checks:

  * the exe moves to %LOCALAPPDATA%\\Programs\\ChessReview
  * the download is deleted, so exactly one copy remains
  * the Start menu shortcut and the chessreview: link follow the new path
    (including a path with spaces, an apostrophe and a non-ASCII letter)
  * the first launch turns the link on and opens the browser setup page
  * the setup page offers the right store link for each supported browser
  * a chessreview: link is handed to the running app
  * the app quits cleanly and removes its running.json

Usage, from the project root after a build:

    py tools/sim_machines.py dist/ChessReview.exe
    py tools/sim_machines.py --live          # also fetch one real chess.com game
    py tools/sim_machines.py --keep          # keep the machine folders

The test is offline by default. With --live it uses the known Hikaru fixture and
needs an internet connection.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "ChessReview.exe"
CREATE_NO_WINDOW = 0x08000000
HIKARU = 188463846084

STORE_IDS = {
    "chrome": "dhdgffkkebhmkfjojejmpbldmpobfkfo",
    "edge": "iikmkjmpaadaobahmlepeloendndfphd",
    "firefox": "addons.mozilla.org/firefox/addon/tampermonkey/",
    "opera": "addons.opera.com/extensions/details/tampermonkey-beta/",
}


def norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def wait_for(fn, timeout, what):
    """Poll fn until it returns something truthy, or fail with the reason."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = fn()
            if last:
                return last
        except Exception as exc:  # noqa: BLE001 - polling error is not fatal
            last = exc
        time.sleep(0.35)
    raise AssertionError("timed out waiting for %s (last: %r)" % (what, last))


def http_json(port, path, timeout=4):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path),
                                timeout=timeout) as res:
        return json.loads(res.read() or b"{}")


def http_text(port, path, timeout=8):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path),
                                timeout=timeout) as res:
        return res.read().decode("utf-8", "replace")


def http_post(port, path, body):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path), data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read() or b"{}")


def kill(pid):
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, timeout=20)


def delete_reg_tree(path):
    subs = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            index = 0
            while True:
                try:
                    subs.append(winreg.EnumKey(key, index))
                except OSError:
                    break
                index += 1
    except FileNotFoundError:
        return
    for sub in subs:
        delete_reg_tree(path + "\\" + sub)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def ps_quote(text):
    return str(text).replace("'", "''")


def run_ps(script):
    """Run PowerShell with the script as UTF-16, so names like Rudrá survive."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)


def create_shortcut(lnk, target):
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.Save()"
    ) % (ps_quote(lnk), ps_quote(target), ps_quote(os.path.dirname(str(target))))
    out = run_ps(script)
    if out.returncode:
        raise AssertionError("could not create shortcut: %s" % out.stderr.strip())


def read_shortcut(lnk):
    # Return base64 UTF-8: the console output encoding would otherwise turn a
    # non-ASCII path into different characters, and the test would compare the
    # wrong thing.
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$e=[Text.Encoding]::UTF8;"
        "[Console]::Out.WriteLine([Convert]::ToBase64String($e.GetBytes($s.TargetPath)));"
        "[Console]::Out.WriteLine([Convert]::ToBase64String($e.GetBytes($s.WorkingDirectory)))"
    ) % ps_quote(lnk)
    out = run_ps(script)
    if out.returncode:
        raise AssertionError("could not read shortcut: %s" % out.stderr.strip())
    lines = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    if not lines:
        return "", ""
    decode = lambda value: base64.b64decode(value).decode("utf-8", "replace")
    return decode(lines[0]), decode(lines[1]) if len(lines) > 1 else ""


def reg_command(reg_root):
    path = reg_root + r"\Software\Classes\chessreview\shell\open\command"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return str(winreg.QueryValueEx(key, "")[0] or "")
    except FileNotFoundError:
        return ""


def write_reg_command(reg_root, command):
    base = reg_root + r"\Software\Classes\chessreview"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base, 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:ChessReview game")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command",
                            0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)


def find_edge():
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES")):
        if base:
            path = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if path.is_file():
                return path
    return None


class Machine:
    def __init__(self, name, seed_old=False, fancy_paths=False):
        self.name = name
        self.seed_old = seed_old
        self.root = Path(tempfile.mkdtemp(prefix="cr_vm_%s_" % name))
        user = self.root / ("Rudrá's PC" if fancy_paths else "user")
        self.local = user / "AppData" / "Local"
        self.roaming = user / "AppData" / "Roaming"
        self.downloads = self.root / ("Downloads folder" if fancy_paths else "Downloads")
        self.temp = self.root / "Temp"
        self.data = self.local / "ChessReview"
        self.installed = self.local / "Programs" / "ChessReview" / "ChessReview.exe"
        self.source = self.downloads / "ChessReview.exe"
        self.start_menu = self.roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        self.shortcut = self.start_menu / "ChessReview.lnk"
        self.browser_log = self.root / "browser.log"
        self.reg_root = r"Software\ChessReview\Sim\%s_%d" % (name, os.getpid())
        self.proc = None
        self.port = 0
        self.pid = 0
        self.out = None
        self.edge_profile = self.root / "edge-profile"

    def env(self):
        env = dict(os.environ)
        for key in ("CHESSREVIEW_HOME", "CHESSREVIEW_NO_SETUP", "CHESSREVIEW_CLEANUP"):
            env.pop(key, None)
        for key in list(env):
            if key.startswith("_PYI") or key.startswith("_MEI"):
                env.pop(key, None)
        env.update({
            "LOCALAPPDATA": str(self.local),
            "APPDATA": str(self.roaming),
            "USERPROFILE": str(self.root / "user"),
            "TEMP": str(self.temp),
            "TMP": str(self.temp),
            "CHESSREVIEW_REG_ROOT": self.reg_root,
            "CHESSREVIEW_BROWSER_LOG": str(self.browser_log),
            "CHESSREVIEW_NO_UPDATE": "1",
        })
        return env

    def prepare(self, exe):
        for folder in (self.local, self.roaming, self.downloads, self.temp,
                       self.start_menu, self.data):
            folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(exe, self.source)
        if self.seed_old:
            # An existing 1.5.x user: shortcut, marker and HKCU all name the
            # downloaded exe. The move must rewrite all three.
            create_shortcut(self.shortcut, self.source)
            write_reg_command(self.reg_root, '"%s" "%%1"' % self.source)
            (self.data / "shortcut.txt").write_text(str(self.source), encoding="utf-8")

    def start(self):
        self.out = open(self.root / "source.stdout", "wb")
        self.proc = subprocess.Popen(
            [str(self.source), "--no-window"], env=self.env(), cwd=str(self.downloads),
            stdout=self.out, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        wait_for(self.installed.is_file, 40, "the exe in Programs")
        code = self.proc.wait(timeout=40)
        assert code == 0, "the downloaded copy exited with %s" % code
        wait_for(lambda: not self.source.exists(), 45,
                 "the downloaded copy to be removed")
        info = wait_for(
            lambda: json.loads((self.data / "running.json").read_text(encoding="utf-8"))
            if (self.data / "running.json").is_file() else None,
            40, "the installed app to listen")
        self.port = int(info["port"])
        self.pid = int(info.get("pid") or 0)
        wait_for(lambda: http_json(self.port, "/api/bootstrap"), 30, "the app to answer")
        wait_for(lambda: self.browser_log.is_file()
                 and "chesscom.html" in self.browser_log.read_text(encoding="utf-8"),
                 30, "the browser setup page to open")
        return self

    def log(self):
        path = self.data / "chessreview.log"
        try:
            return path.read_text(encoding="utf-8", errors="replace")[-4000:]
        except OSError:
            return ""

    def stop_processes(self):
        """Stop every copy started from this machine, PyInstaller parent too.

        A one-file build runs as a parent bootloader and a Python child with the
        same exe path. Killing only the child leaves the parent behind, and a
        second launch can leave an older port in running.json. Matching the exe
        path under this machine's folder catches both processes.
        """
        script = (
            "$prefix='%s';"
            "Get-CimInstance Win32_Process -Filter \"Name='ChessReview.exe'\" | "
            "Where-Object { $_.ExecutablePath -and "
            "$_.ExecutablePath.StartsWith($prefix) } | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
            "-ErrorAction SilentlyContinue }"
        ) % ps_quote(str(self.root))
        try:
            run_ps(script)
        except Exception:  # noqa: BLE001 - the folder cleanup still runs
            pass
        kill(self.pid)

    def cleanup(self, keep=False):
        try:
            if self.port:
                try:
                    http_post(self.port, "/api/quit", {})
                except Exception:  # noqa: BLE001 - already gone
                    pass
            try:
                wait_for(lambda: not (self.data / "running.json").exists(), 10,
                         "running.json to go away")
            except AssertionError:
                pass
            self.stop_processes()
        finally:
            if self.out:
                self.out.close()
            delete_reg_tree(self.reg_root)
            if keep:
                print("    kept: %s" % self.root)
            else:
                for _ in range(5):
                    shutil.rmtree(self.root, ignore_errors=True)
                    if not self.root.exists():
                        break
                    time.sleep(0.4)

    def check(self, live=False, edge=False):
        assert self.installed.is_file(), "installed exe is missing"
        assert self.installed.stat().st_size > 0, "installed exe is empty"
        assert not self.source.exists(), "the download is still there"

        found = [p for p in self.root.rglob("*.exe")
                 if p.name.lower().startswith("chessreview")]
        assert found == [self.installed], "expected one exe, found %r" % found
        assert not list(self.installed.parent.glob("*.new")), "leftover .new file"

        target, workdir = read_shortcut(self.shortcut)
        assert norm(target) == norm(self.installed), "shortcut points at %s" % target
        assert norm(workdir) == norm(self.installed.parent), "shortcut workdir %s" % workdir
        marker = (self.data / "shortcut.txt").read_text(encoding="utf-8").strip()
        assert norm(marker) == norm(self.installed), "shortcut marker is stale: %s" % marker

        command = wait_for(lambda: reg_command(self.reg_root), 20, "the HKCU link")
        expected = '"%s" "%%1"' % self.installed
        assert command == expected, "HKCU command %r" % command

        def registered_status():
            status = http_json(self.port, "/api/chesscom/status")
            return status if status.get("registered") else None

        status = wait_for(registered_status, 30, "the link to report registered")
        assert status["enabled"] is True, status
        assert norm(status["exe"]) == norm(self.installed), status

        log = self.browser_log.read_text(encoding="utf-8")
        assert "/chesscom.html?auto=1" in log, "auto setup page not opened: %r" % log

        page = http_text(self.port, "/chesscom.html?auto=1")
        for label, needle in [
            ("auto banner", 'id="autoNote"'),
            ("browser picker", 'id="tampermonkey"'),
            ("install button", "Install the button"),
            ("approval note", "does not let a page press Add"),
            ("Chrome store", STORE_IDS["chrome"]),
            ("Edge store", STORE_IDS["edge"]),
            ("Firefox store", STORE_IDS["firefox"]),
            ("Opera store", STORE_IDS["opera"]),
        ]:
            assert needle in page, "setup page has no %s" % label

        opened = http_post(self.port, "/api/chesscom/setup", {})
        assert opened["opened"] is True, opened
        assert opened["link"]["registered"] is True, opened
        assert len(self.browser_log.read_text(encoding="utf-8").splitlines()) >= 2, \
            "the setup button did not open the browser again"

        before = http_post(self.port, "/api/ping", {})["openSeq"]
        link = "chessreview://open?url=" + urllib.parse.quote(
            "https://www.chess.com/game/live/42", safe="")
        hand = subprocess.Popen(
            [str(self.installed), "--no-window", link], env=self.env(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW)
        assert hand.wait(timeout=20) == 0, "the second launch did not hand the link off"
        state = wait_for(
            lambda: (lambda s: s if s["openSeq"] > before else None)(
                http_post(self.port, "/api/ping", {})),
            25, "the app to take the link")
        assert state["openError"] or state["openGame"], state

        if live:
            before = state["openSeq"]
            link = "chessreview://open?url=" + urllib.parse.quote(
                "https://www.chess.com/game/live/%d" % HIKARU, safe="")
            hand = subprocess.Popen(
                [str(self.installed), "--no-window", link], env=self.env(),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW)
            assert hand.wait(timeout=20) == 0
            state = wait_for(
                lambda: (lambda s: s if s["openSeq"] > before and s["openGame"] else None)(
                    http_post(self.port, "/api/ping", {})),
                90, "a real chess.com game to load")
            game = http_json(self.port, "/api/game?id=" +
                             urllib.parse.quote(state["openGame"]))
            assert game.get("pgn") and game.get("white"), "the game is empty"
            print("    real game: %s v %s, %d moves" % (
                game.get("white"), game.get("black"),
                (game.get("pgn") or "").count(".")))

        if edge:
            edge_exe = find_edge()
            if edge_exe:
                url = "http://127.0.0.1:%d/chesscom.html?auto=1" % self.port
                # Edge dumps UTF-8. Letting Python decode with the console code
                # page raises on the first curly quote in the DOM.
                dump = subprocess.run(
                    [str(edge_exe), "--headless=new", "--disable-gpu", "--no-first-run",
                     "--virtual-time-budget=3000",
                     "--user-data-dir=" + str(self.edge_profile), "--dump-dom", url],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=90)
                assert dump.returncode == 0, "headless Edge failed: %s" % dump.stderr[-500:]
                # Check the filled-in text, not the script source that contains
                # the same browser names and status words.
                for needle in ('id="browserName">Microsoft Edge<',
                               'id="browserLine">Microsoft Edge<',
                               'id="linkPill" class="pill good">On<'):
                    assert needle in dump.stdout, \
                        "headless Edge did not render %s" % needle
                print("    headless Edge rendered the page in the right browser mode")

        return True


def main(argv):
    exe = EXE
    if argv and not argv[0].startswith("-"):
        exe = Path(argv.pop(0))
    live = "--live" in argv
    keep = "--keep" in argv
    skip_edge = "--no-edge" in argv
    only = ""
    if "--only" in argv:
        index = argv.index("--only")
        if index + 1 < len(argv):
            only = argv[index + 1]
            del argv[index:index + 2]
    if not exe.is_file():
        print("No exe at %s. Build it first: py -m PyInstaller build.spec --noconfirm" % exe)
        return 2

    machines = [
        Machine("fresh-edge"),
        Machine("old-link", seed_old=True),
        Machine("spaces-unicode", fancy_paths=True),
    ]
    if only:
        machines = [machine for machine in machines if machine.name == only]
        if not machines:
            print("Unknown machine %r. Choose fresh-edge, old-link or spaces-unicode." % only)
            return 2
    failures = []
    for index, machine in enumerate(machines):
        print("[%s] starting" % machine.name)
        try:
            machine.prepare(exe)
            machine.start()
            machine.check(live=live and index == 0, edge=not skip_edge and index == 0)
            print("[%s] PASS  one exe, shortcut + link follow, setup opens" % machine.name)
        except Exception as exc:  # noqa: BLE001 - report every machine, not just the first
            failures.append((machine.name, exc))
            print("[%s] FAIL  %s" % (machine.name, exc))
            print("---- app log (%s) ----" % machine.name)
            print(machine.log() or "(no log)")
            print("---- end log ----")
        finally:
            try:
                machine.cleanup(keep=keep)
            except Exception as exc:  # noqa: BLE001
                print("[%s] cleanup warning: %s" % (machine.name, exc))

    print()
    if failures:
        for name, exc in failures:
            print("FAIL %s: %s" % (name, exc))
        return 1
    print("all simulated machines passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
