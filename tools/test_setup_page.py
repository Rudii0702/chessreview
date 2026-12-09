"""Checks for the chess.com setup page without opening a browser.

    py tools/test_setup_page.py

Verifies that every element the script reaches for exists, that IDs are unique,
that the page offers each supported browser's store, and that the script parses.
The page itself is rendered in a real browser by tools/sim_machines.py.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "app", "assets", "chesscom.html")


def main():
    with open(PAGE, encoding="utf-8") as fh:
        html = fh.read()

    ids = re.findall(r'\bid="([^"]+)"', html)
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    assert not duplicates, "duplicate IDs: %r" % duplicates

    refs = set(re.findall(r"getElementById\('([^']+)'\)", html))
    missing = sorted(refs - set(ids))
    assert not missing, "script uses missing elements: %r" % missing

    for label, needle in [
        ("Chrome store", "dhdgffkkebhmkfjojejmpbldmpobfkfo"),
        ("Edge store", "iikmkjmpaadaobahmlepeloendndfphd"),
        ("Firefox store", "addons.mozilla.org/firefox/addon/tampermonkey/"),
        ("Opera store", "addons.opera.com/extensions/details/tampermonkey-beta/"),
        ("auto banner", 'id="autoNote"'),
        ("install button", "Install the button"),
        ("bookmarklet", "javascript:(function()"),
        ("approval note", "does not let a page press Add"),
    ]:
        assert needle in html, "the page has no %s" % label

    # The link status must have a way to show an error instead of a dead end.
    assert "Try again" in html and "Repair the link" in html

    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1, "expected one inline script, found %d" % len(scripts)

    bun = shutil.which("bun") or os.environ.get("FREEBUFF_BUN")
    assert bun, "bun is needed to parse the page script"
    folder = tempfile.mkdtemp(prefix="cr_page_")
    try:
        js = os.path.join(folder, "page.js")
        with open(js, "w", encoding="utf-8") as fh:
            fh.write(scripts[0])
        runner = os.path.join(folder, "parse.js")
        with open(runner, "w", encoding="utf-8") as fh:
            fh.write("const fs=require('fs');"
                     "new Function(fs.readFileSync(process.argv[2],'utf8'));"
                     "console.log('PARSE_OK');")
        out = subprocess.run([bun, runner, js], capture_output=True, text=True,
                             timeout=60)
        assert out.returncode == 0, out.stderr[-800:]
        assert "PARSE_OK" in out.stdout, out.stdout + out.stderr
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    print("ok  every element exists, IDs are unique, all stores are offered")
    print("ok  the setup page script parses in bun")
    print("all setup page checks passed")


if __name__ == "__main__":
    main()
