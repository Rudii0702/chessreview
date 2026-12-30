// ==UserScript==
// @name         ChessReview — review chess.com games
// @namespace    https://github.com/Rudii0702/chessreview
// @version      1.3.0
// @description  Adds an "Open in ChessReview" button on chess.com and lichess game pages.
// @match        https://www.chess.com/*
// @match        https://chess.com/*
// @match        https://lichess.org/*
// @noframes
// @run-at       document-idle
// @grant        none
// @updateURL    https://raw.githubusercontent.com/Rudii0702/chessreview/main/app/assets/chessreview.user.js
// @downloadURL  https://raw.githubusercontent.com/Rudii0702/chessreview/main/app/assets/chessreview.user.js
// ==/UserScript==

(function () {
  'use strict';

  var GAME = /\/(?:game|analysis\/game)\/(live|daily)\/(\d+)/;
  var REVIEW = /game review/i;
  var LABEL = 'Open in ChessReview';
  var HINT = 'ChessReview did not open. In the browser prompt choose Open. ' +
    'If there was no prompt, open ChessReview, click \u201cAccounts & settings\u201d, ' +
    'then \u201cSet up the chess.com button\u201d.';
  var pill = null;
  var inline = null;
  var hint = null;

  function currentGame() {
    var m = location.pathname.match(GAME);
    return m ? location.origin + '/game/' + m[1] + '/' + m[2] : null;
  }

  function anchorGame(anchor) {
    var href = anchor && typeof anchor.getAttribute === 'function'
      ? anchor.getAttribute('href') : '';
    var m = (href || '').match(/\/analysis\/game\/(live|daily)\/(\d+)/);
    return m ? location.origin + '/game/' + m[1] + '/' + m[2] : null;
  }

  function showHint() {
    if (!hint || !hint.isConnected) {
      hint = document.createElement('div');
      hint.id = 'cr-open-review-hint';
      hint.style.cssText = [
        'position:fixed', 'left:50%', 'bottom:82px', 'transform:translateX(-50%)',
        'z-index:2147483001', 'max-width:440px', 'padding:10px 14px',
        'border-radius:8px', 'background:#312e2b', 'color:#f2f1ef',
        'font:13px/1.45 "Segoe UI",system-ui,sans-serif',
        'box-shadow:0 6px 24px rgba(0,0,0,.35)'
      ].join(';');
      document.body.appendChild(hint);
    }
    hint.textContent = HINT;
    hint.style.display = 'block';
    window.clearTimeout(showHint.timer);
    showHint.timer = window.setTimeout(function () {
      if (hint) hint.style.display = 'none';
    }, 20000);
  }

  function openLink(url, button) {
    if (!url || button.disabled) return;
    button.textContent = 'Opening ChessReview\u2026';
    button.style.opacity = '.7';
    button.disabled = true;
    window.location.href = 'chessreview://open?url=' + encodeURIComponent(url);
    // A cold app launch can take a few seconds. If the tab still has focus
    // after that, nothing took over: say how to fix it instead of silently
    // resetting the button.
    window.setTimeout(function () {
      if (document.visibilityState === 'visible' && document.hasFocus()) {
        showHint();
      }
    }, 12000);
    window.setTimeout(function () {
      button.textContent = button.dataset.label;
      button.style.opacity = '1';
      button.disabled = false;
    }, 15000);
  }

  function styleButton(el) {
    el.type = 'button';
    el.dataset.label = LABEL;
    el.textContent = LABEL;
    el.title = 'Open this game in ChessReview';
    el.style.cssText = [
      'display:inline-flex', 'align-items:center', 'justify-content:center',
      'border:1px solid #81b64c', 'border-radius:6px',
      'background:#312e2b', 'color:#f2f1ef', 'font-family:inherit',
      'font-weight:700', 'font-size:14px', 'line-height:1.2',
      'white-space:nowrap', 'cursor:pointer', 'vertical-align:middle',
      'box-shadow:0 2px 8px rgba(0,0,0,.25)'
    ].join(';');
    el.addEventListener('mouseenter', function () { el.style.background = '#3d3a36'; });
    el.addEventListener('mouseleave', function () { el.style.background = '#312e2b'; });
  }

  function makeInline(control) {
    var el = document.createElement('button');
    el.id = 'cr-open-review-inline';
    styleButton(el);
    // Match the Game Review control's box, so the pair reads as one button
    // group: same height, margins, padding and type size.
    var cs = getComputedStyle(control);
    el.style.margin = cs.margin;
    el.style.height = cs.height;
    el.style.padding = cs.padding;
    el.style.boxSizing = 'border-box';
    el.style.fontSize = cs.fontSize;
    el.style.fontWeight = cs.fontWeight;
    el.style.borderRadius = cs.borderRadius;
    el.addEventListener('click', function (event) {
      // The button lives inside chess.com's game-over modal; do not let the
      // click bubble into its handlers.
      event.preventDefault();
      event.stopPropagation();
      // Read the control at click time: chess.com can reuse the same node for
      // a new game without replacing it.
      openLink(anchorGame(el.__control) || currentGame(), el);
    });
    el.__control = control;
    return el;
  }

  function makePill(getUrl) {
    var el = document.createElement('button');
    el.id = 'cr-open-review';
    // styleButton writes cssText, so the geometry has to come after it.
    styleButton(el);
    el.style.position = 'fixed';
    el.style.right = '18px';
    el.style.bottom = '18px';
    el.style.zIndex = '2147483000';
    el.style.padding = '9px 14px';
    el.style.fontSize = '13px';
    el.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      openLink((getUrl && getUrl()) || currentGame(), el);
    });
    return el;
  }

  var onLichess = /(^|\.)lichess\.org$/i.test(location.hostname);
  var lichessPill = null;

  function lichessGame() {
    var m = location.pathname.match(/^\/([A-Za-z0-9]{8})(?:\/(?:white|black))?\/?$/);
    if (!m) return null;
    if (/^(analysis|training|practice|learn|broadcast|swiss|streamer)$/i.test(m[1])) return null;
    return 'https://lichess.org/' + m[1];
  }

  function syncLichess() {
    var url = lichessGame();
    if (!url) {
      if (lichessPill) { lichessPill.remove(); lichessPill = null; }
      return;
    }
    if (lichessPill && lichessPill.isConnected) return;
    lichessPill = makePill(lichessGame);
    document.body.appendChild(lichessPill);
  }

  function reviewControl() {
    var anchors = document.querySelectorAll('a[href*="/analysis/game/"]');
    for (var i = 0; i < anchors.length; i++) {
      if (REVIEW.test(anchors[i].textContent || '') && anchors[i].offsetParent !== null) {
        return anchors[i];
      }
    }
    // Some chess.com layouts render this control as a button instead of an
    // anchor, with the game id only in the page URL.
    var buttons = document.querySelectorAll('button, [role="button"]');
    for (var j = 0; j < buttons.length; j++) {
      if (buttons[j].id.indexOf('cr-open-review') === 0) continue;
      if (REVIEW.test(buttons[j].textContent || '') && buttons[j].offsetParent !== null) {
        return buttons[j];
      }
    }
    return null;
  }

  function finishedPage() {
    if (/\/analysis\/game\//.test(location.pathname)) return true;
    // Without a review control, only offer the fallback where chess.com is
    // showing a result. An in-progress game would only produce an error.
    var marks = document.querySelectorAll('[class*="game-over"], [class*="game-result"]');
    for (var i = 0; i < marks.length; i++) {
      if (marks[i].offsetParent !== null) return true;
    }
    return false;
  }

  function sync() {
    if (onLichess) { syncLichess(); return; }
    // A leftover from a previous injection must not become a duplicate ID.
    var stale = document.getElementById('cr-open-review-inline');
    if (stale && stale !== inline) stale.remove();
    var url = currentGame();
    var control = url ? reviewControl() : null;

    // Drop an inline button whose control was re-rendered or hidden.
    if (inline && (!inline.isConnected || inline.__control !== control)) {
      inline.remove();
      inline = null;
    }

    if (control && control.parentElement) {
      if (!inline) {
        inline = makeInline(control);
        control.parentElement.insertBefore(inline, control.nextSibling);
      }
      if (pill) { pill.remove(); pill = null; }
      return;
    }

    if (inline) { inline.remove(); inline = null; }
    if (!url || !finishedPage()) {
      if (pill) { pill.remove(); pill = null; }
      return;
    }
    if (!pill || !pill.isConnected) {
      pill = makePill();
      document.body.appendChild(pill);
    }
  }

  sync();
  window.setInterval(sync, 1200);
})();
