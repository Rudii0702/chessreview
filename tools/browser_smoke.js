'use strict';

// Headless browser smoke test, driven through the Chrome DevTools Protocol.
// Started by tools/test_browser.py, which serves the app and seeds a few games.
// Environment: CR_BROWSER_URL, CR_CDP_PORT.

const url = process.env.CR_BROWSER_URL;
const cdpPort = process.env.CR_CDP_PORT;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function main() {
  if (!url || !cdpPort) throw new Error('missing CR_BROWSER_URL or CR_CDP_PORT');
  const listRes = await fetch('http://127.0.0.1:' + cdpPort + '/json/list');
  const targets = await listRes.json();
  const page = targets.find((t) => t.type === 'page');
  if (!page) throw new Error('no page target in the browser');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = () => reject(new Error('could not connect to the browser'));
  });

  let seq = 0;
  const pending = new Map();
  const errors = [];
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(msg.error.message || JSON.stringify(msg.error)));
      else p.resolve(msg.result);
      return;
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = (msg.params && msg.params.exceptionDetails) || {};
      errors.push('exception: ' + ((d.exception && d.exception.description) || d.text || 'unknown'));
    } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      errors.push('console.error: ' + (msg.params.args || [])
        .map((a) => a.value || a.description || '').join(' '));
    }
  };

  function send(method, params) {
    params = params || {};
    return new Promise((resolve, reject) => {
      const id = ++seq;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }

  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', { url });

  async function evalJs(expression) {
    const r = await send('Runtime.evaluate', {
      expression, awaitPromise: true, returnByValue: true,
    });
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      throw new Error('page error: ' + ((d.exception && d.exception.description) || d.text) +
        ' :: ' + expression.slice(0, 160));
    }
    return r.result ? r.result.value : undefined;
  }

  const failures = [];
  function check(cond, label, extra) {
    if (cond) console.log('ok  ' + label);
    else {
      console.log('FAIL ' + label + (extra !== undefined ? ': ' + JSON.stringify(extra) : ''));
      failures.push(label);
    }
  }

  async function waitFor(expression, label, timeoutMs) {
    const deadline = Date.now() + (timeoutMs || 20000);
    while (Date.now() < deadline) {
      let value = false;
      try { value = await evalJs(expression); } catch (e) { value = false; }
      if (value) return value;
      await sleep(120);
    }
    return false;
  }

  // 1. Boot and the default (newest, fully reviewed) game.
  const booted = await waitFor(
    "document.querySelectorAll('#gameList .game-card').length >= 4 && " +
    "!document.querySelector('#accuracyRow').textContent.includes('Analyze this game') && " +
    "!document.querySelector('#gameStory').hidden",
    'boot');
  check(!!booted, 'page boots and loads the newest reviewed game');
  if (!booted) {
    console.log('errors: ' + JSON.stringify(errors.slice(0, 5)));
    ws.close();
    process.exit(1);
  }

  const acc = await evalJs("document.querySelector('#accuracyRow').textContent");
  check(acc.includes('77.0') && acc.includes('66.0'), 'accuracy row shows both players', acc);
  const story = await evalJs("document.querySelector('#gameStory').textContent");
  check(story.includes('Game story') && story.includes('Sicilian Defense') &&
    (story.includes('turning point') || story.includes('blunder')), 'game story is shown', story);
  const timeText = await evalJs("document.querySelector('#timeCheck').textContent");
  check(timeText.includes('Time check') && timeText.includes('under 30 seconds'),
    'time check is shown', timeText);
  const clockCount = await evalJs("document.querySelectorAll('#moveList .move-clock').length");
  check(clockCount === 12, 'move list shows clocks on moves', clockCount);
  const moments = await evalJs("document.querySelectorAll('#keyMoments .moment-row').length");
  check(moments >= 1, 'key moments are listed', moments);
  const phases = await evalJs("document.querySelectorAll('#phaseAccuracy .phase-table tr').length");
  check(phases >= 2, 'phase accuracy table is shown', phases);
  check(await evalJs("document.querySelector('#oldReviewNote').hidden"),
    'old review note is hidden for a current review');
  check(await evalJs("document.querySelector('#retryBtn').hidden"),
    'retry button is hidden at move 0');

  // 2. Try-this-again from a blunder.
  await evalJs("document.querySelector('#keyMoments .moment-row').click()");
  const retryShown = await waitFor("!document.querySelector('#retryBtn').hidden", 'retry shown');
  check(!!retryShown, 'try-this-again button appears on a blunder');
  await evalJs("document.querySelector('#retryBtn').click()");
  const retryOpen = await waitFor(
    "!document.querySelector('#puzzleBar').hidden && " +
    "document.querySelector('#puzzleStatus').textContent.includes('Puzzle 1 of 1')", 'retry puzzle');
  check(!!retryOpen, 'retry opens a one-move puzzle');
  const retryCoach = await evalJs("document.querySelector('#coachText').textContent");
  check(retryCoach.includes('Find the best move for'), 'puzzle coach asks for the best move', retryCoach);
  await evalJs("document.querySelector('#puzzleAnswerBtn').click()");
  const retryAnswer = await waitFor(
    "document.querySelector('#puzzleStatus').textContent.includes('Best move:')", 'retry answer');
  check(!!retryAnswer, 'show answer reveals the best move');
  const retryAnswerText = await evalJs(
    "document.querySelector('#puzzleStatus').textContent + ' ' + document.querySelector('#coachText').textContent");
  check(retryAnswerText.includes('Nf3'), 'answer names the best move', retryAnswerText);
  await evalJs("document.querySelector('#puzzleExitBtn').click()");
  const back = await waitFor(
    "document.querySelector('#puzzleBar').hidden && !document.querySelector('#gameStory').hidden && " +
    "document.querySelector('#accuracyRow').textContent.includes('77.0')", 'back from puzzle');
  check(!!back, 'leaving the puzzle returns to the review');

  // 3. An old review stays visible with a note.
  await evalJs("document.querySelector('#gameList .game-card[data-id=\"import:old1\"]').click()");
  const oldNote = await waitFor("!document.querySelector('#oldReviewNote').hidden", 'old note');
  check(!!oldNote, 'old review shows the refresh note');
  const oldAcc = await evalJs("document.querySelector('#accuracyRow').textContent");
  check(oldAcc.includes('61.0'), 'old review still shows its saved accuracy', oldAcc);
  const oldNoteText = await evalJs("document.querySelector('#oldReviewNote').textContent");
  check(oldNoteText.includes('older version') && oldNoteText.includes('Refresh review'),
    'old note explains the review is from an older version', oldNoteText);

  // 4. Opening trainer from the worst openings.
  await evalJs("document.querySelector('#openingsBtn').click()");
  const openModal = await waitFor(
    "!document.querySelector('#openingsModal').hidden && " +
    "document.querySelectorAll('#openingsBody .opening-row').length >= 1", 'openings modal');
  check(!!openModal, 'openings modal lists your worst openings');
  const openText = await evalJs("document.querySelector('#openingsBody').textContent");
  check(openText.includes('Sicilian Defense'), 'openings modal includes Sicilian Defense', openText.slice(0, 200));
  await evalJs("document.querySelector('#openingsBody .opening-row').click()");
  const openingDrill = await waitFor(
    "!document.querySelector('#puzzleBar').hidden && document.querySelector('#puzzleTag').textContent === 'Opening'",
    'opening drill');
  check(!!openingDrill, 'starting an opening drill shows the Opening tag');
  const openingStatus = await evalJs(
    "document.querySelector('#puzzleStatus').textContent + ' ' + document.querySelector('#coachText').textContent");
  check(openingStatus.includes('Opening drill') && openingStatus.includes('book move'),
    'opening drill asks for a book move', openingStatus.slice(0, 200));
  await evalJs("document.querySelector('#puzzleAnswerBtn').click()");
  const bookAns = await waitFor(
    "document.querySelector('#puzzleStatus').textContent.includes('Book move:')", 'book answer');
  check(!!bookAns, 'opening drill answer marks the book move');
  await evalJs("document.querySelector('#puzzleExitBtn').click()");
  await waitFor("document.querySelector('#puzzleBar').hidden", 'exit opening drill');

  // 5. Progress filters, recent form and opening detail.
  await evalJs("document.querySelector('#progressBtn').click()");
  const prog = await waitFor("!!document.querySelector('#progressBody .stat-grid')", 'progress modal');
  check(!!prog, 'progress modal loads');
  const progText = await evalJs("document.querySelector('#progressBody').textContent");
  check(progText.includes('Sicilian Defense') && progText.includes('Recent form'),
    'progress shows openings and recent form', progText.slice(0, 300));
  const olderNote = await evalJs(
    "(() => { const el = document.querySelector('.older-note'); return el ? el.textContent : ''; })()");
  check(olderNote.includes('Showing'), 'progress notes older reviews in the filter', olderNote);
  await evalJs("document.querySelector('#progressBody .opening-tr .link-btn[data-opening]').click()");
  const detail = await waitFor(
    "!!document.querySelector('#openingDetail') && " +
    "document.querySelectorAll('#openingDetail .game-link').length >= 2", 'opening detail');
  check(!!detail, 'clicking an opening shows its games');
  await evalJs("(() => { const sel = document.querySelector('#progressSite'); sel.value = 'lichess'; " +
    "sel.dispatchEvent(new Event('change', { bubbles: true })); })()");
  const filtered = await waitFor(
    "document.querySelector('#progressBody .empty-state') && " +
    "document.querySelector('#progressBody .empty-state').textContent.includes('No reviews match')",
    'filter empty');
  check(!!filtered, 'site filter with no matches shows an empty message');
  await evalJs("document.querySelector('#closeProgress').click()");
  await waitFor("document.querySelector('#progressModal').hidden", 'progress closed');

  // 6. Bulk import controls.
  await evalJs("document.querySelector('#importBtn').click()");
  const imp = await waitFor("!document.querySelector('#importModal').hidden", 'import modal');
  check(!!imp, 'import modal opens');
  const impInfo = await evalJs(
    "(() => { const f = document.querySelector('#importFiles'); return {" +
    "multiple: f.multiple, drop: !!document.querySelector('#importDrop'), " +
    "folder: !!document.querySelector('#importFolderBtn'), prog: !!document.querySelector('#importProgress')}; })()");
  check(impInfo.multiple && impInfo.drop && impInfo.folder && impInfo.prog,
    'import modal accepts several files, a folder and drops', impInfo);
  await evalJs("document.querySelector('#cancelImport').click()");
  await waitFor("document.querySelector('#importModal').hidden", 'import closed');

  // 7. Settings: high contrast board and data controls.
  await evalJs("document.querySelector('#settingsBtn').click()");
  await waitFor("!document.querySelector('#settingsModal').hidden", 'settings modal');
  const settingsInfo = await evalJs(
    "(() => { const opt = Array.from(document.querySelectorAll('#setBoard option')).map((o) => o.value); " +
    "return {opt, buttons: ['backupBtn', 'restoreBtn', 'cleanupBtn', 'restoreFile']" +
    ".every((id) => !!document.getElementById(id))}; })()");
  check(settingsInfo.opt.includes('contrast'), 'settings offers the high contrast board', settingsInfo.opt);
  check(settingsInfo.buttons, 'settings has backup, restore and cleanup controls');
  await evalJs("document.querySelector('#cancelSettings').click()");
  await waitFor("document.querySelector('#settingsModal').hidden", 'settings closed');

  // 8. Keyboard access to the board.
  // Headless windows can defer native focus events, so fire the same focus
  // event by hand when the page did not get one. Real Tab focus goes through
  // the same handler.
  await evalJs("(() => { const b = document.querySelector('#board'); b.focus(); " +
    "if (!b.classList.contains('kb-focus')) b.dispatchEvent(new FocusEvent('focus')); })()");
  const focused = await evalJs("document.activeElement && document.activeElement.id");
  check(focused === 'board', 'board can take keyboard focus', focused);
  const focusShown = await waitFor(
    "(() => { const c = document.querySelector('#kbCursor'); return !c.hidden && c.style.left !== ''; })()",
    'focus cursor', 2000);
  const cursorBefore = await evalJs(
    "(() => { const c = document.querySelector('#kbCursor'); return {hidden: c.hidden, left: c.style.left, top: c.style.top}; })()");
  check(!!focusShown && !cursorBefore.hidden && cursorBefore.left !== '',
    'focus shows the keyboard cursor', cursorBefore);
  await evalJs("document.querySelector('#board').dispatchEvent(" +
    "new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }))");
  const cursorAfter = await evalJs(
    "(() => { const c = document.querySelector('#kbCursor'); return {hidden: c.hidden, left: c.style.left, top: c.style.top}; })()");
  check(!cursorAfter.hidden && cursorAfter.left !== cursorBefore.left,
    'arrow key moves the keyboard cursor', { cursorBefore, cursorAfter });
  const sr = await evalJs(
    "(() => { const el = document.querySelector('#srStatus'); return {live: el.getAttribute('aria-live'), text: el.textContent}; })()");
  check(sr.live === 'polite', 'spoken status region is announced politely', sr);
  const squareLabel = await evalJs(
    "(() => { const el = document.querySelector('.sq[data-sq=\"52\"]') || document.querySelector('.sq'); " +
    "return el ? el.getAttribute('aria-label') : ''; })()");
  check(typeof squareLabel === 'string' && squareLabel.startsWith('e2,') &&
    squareLabel.includes('pawn'), 'squares have spoken labels', squareLabel);

  await sleep(300);
  check(errors.length === 0, 'no page errors were logged', errors.slice(0, 5));
  ws.close();
  if (failures.length) {
    console.error('FAILED: ' + failures.join('; '));
    process.exit(1);
  }
  console.log('browser smoke passed');
}

main().catch((err) => {
  console.error('BROWSER_SMOKE_ERROR: ' + ((err && err.stack) || err));
  process.exit(1);
});
