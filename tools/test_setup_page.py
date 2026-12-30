"""Checks for the chess.com setup page without opening a browser.

    py tools/test_setup_page.py

Verifies that every element the script reaches for exists, that IDs are unique,
that the page offers each supported browser's store, that the script parses, and
that the real browser detection picks the right store for five user agents. The
page is also rendered in a real browser by tools/sim_machines.py when a
Chromium browser is installed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "app", "assets", "chesscom.html")

STORES = {
    "edge": "iikmkjmpaadaobahmlepeloendndfphd",
    "chrome": "dhdgffkkebhmkfjojejmpbldmpobfkfo",
    "firefox": "addons.mozilla.org/firefox/addon/tampermonkey/",
    "opera": "addons.opera.com/extensions/details/tampermonkey-beta/",
}
CHROME_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
             "AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/131.0.0.0 Safari/537.36")
UA_CASES = [
    (CHROME_UA + " Edg/131.0.0.0", "Microsoft Edge", STORES["edge"]),
    (CHROME_UA, "Chrome", STORES["chrome"]),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) "
     "Gecko/20100101 Firefox/133.0", "Firefox", STORES["firefox"]),
    (CHROME_UA + " OPR/116.0.0.0", "Opera", STORES["opera"]),
    (CHROME_UA + " Vivaldi/6.8.3381.48", "Vivaldi", STORES["chrome"]),
    ("curl/8.0", "your browser", "tampermonkey.net"),
]
RUNNER = r"""
const fs = require('fs');
const code = fs.readFileSync(process.argv[2], 'utf8');
const cases = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));

function run(ua) {
  const els = {};
  function el(id) {
    if (!els[id]) {
      els[id] = { textContent: '', href: '', hidden: false, className: '',
                  disabled: false, dataset: {}, style: {},
                  addEventListener() {}, getAttribute() { return ''; } };
    }
    return els[id];
  }
  globalThis.document = {
    getElementById: el,
    createRange: () => ({ selectNodeContents() {} }),
    querySelectorAll: () => [],
  };
  globalThis.window = {
    getSelection: () => ({ removeAllRanges() {}, addRange() {} }),
    addEventListener() {},
    setTimeout() {},
  };
  globalThis.navigator = { userAgent: ua, clipboard: null };
  globalThis.location = { href: 'http://127.0.0.1:1/chesscom.html?auto=1',
    origin: 'http://127.0.0.1:1', search: '?auto=1' };
  globalThis.fetch = () => new Promise(() => {});
  new Function(code)();
  return { name: els.browserName.textContent, store: els.tampermonkey.href };
}

for (const [ua, name, store] of cases) {
  const got = run(ua);
  if (got.name !== name || !got.store.includes(store)) {
    console.error('FAIL ' + JSON.stringify({ ua, name, store, got }));
    process.exit(1);
  }
}
console.log('UA_OK');
"""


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
        ("lichess bookmarklet", 'id="bookmarkletLichess"'),
        ("session header", "X-ChessReview-Token"),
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

        # Run the page's own detection for each browser, with fake elements.
        runner = os.path.join(folder, "uas.js")
        with open(runner, "w", encoding="utf-8") as fh:
            fh.write(RUNNER)
        cases = os.path.join(folder, "cases.json")
        with open(cases, "w", encoding="utf-8") as fh:
            json.dump(UA_CASES, fh)
        out = subprocess.run([bun, runner, js, cases], capture_output=True,
                             text=True, timeout=60)
        assert out.returncode == 0, out.stderr[-1200:]
        assert "UA_OK" in out.stdout, out.stdout + out.stderr
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    print("ok  every element exists, IDs are unique, all stores are offered")
    print("ok  the setup page script parses in bun")
    print("ok  five browser user agents pick the right store")
    print("all setup page checks passed")


if __name__ == "__main__":
    main()
