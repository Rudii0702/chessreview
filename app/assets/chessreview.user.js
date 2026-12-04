// ==UserScript==
// @name         ChessReview — review chess.com games
// @namespace    https://github.com/Rudii0702/chessreview
// @version      1.2.1
// @description  Adds an "Open in ChessReview" button beside chess.com's Game Review.
// @match        https://www.chess.com/*
// @match        https://chess.com/*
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
  var pill = null;
  var inline = null;

  function currentGame() {
    var m = location.pathname.match(GAME);
    return m ? location.origin + '/game/' + m[1] + '/' + m[2] : null;
  }

  function anchorGame(anchor) {
    var m = (anchor.getAttribute('href') || '').match(/\/analysis\/game\/(live|daily)\/(\d+)/);
    return m ? location.origin + '/game/' + m[1] + '/' + m[2] : null;
  }

  function openLink(url, button) {
    if (!url || button.disabled) return;
    button.textContent = 'Opening ChessReview\u2026';
    button.style.opacity = '.7';
    button.disabled = true;
    window.location.href = 'chessreview://open?url=' + encodeURIComponent(url);
    // A cold app launch can take a few seconds before the browser hands over.
    window.setTimeout(function () {
      button.textContent = button.dataset.label;
      button.style.opacity = '1';
      button.disabled = false;
    }, 10000);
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

  function makeInline(anchor) {
    var el = document.createElement('button');
    el.id = 'cr-open-review-inline';
    styleButton(el);
    // Match the Game Review button's box, so the pair reads as one button
    // group: same height, margins, padding and type size.
    var cs = getComputedStyle(anchor);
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
      // Read the anchor at click time: chess.com can reuse the same anchor
      // node for a new game without replacing it.
      openLink(anchorGame(el.__anchor) || currentGame(), el);
    });
    el.__anchor = anchor;
    return el;
  }

  function makePill() {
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
      openLink(currentGame(), el);
    });
    return el;
  }

  function reviewAnchor() {
    var anchors = document.querySelectorAll('a[href*="/analysis/game/"]');
    for (var i = 0; i < anchors.length; i++) {
      if (REVIEW.test(anchors[i].textContent || '') && anchors[i].offsetParent !== null) {
        return anchors[i];
      }
    }
    return null;
  }

  function finishedPage() {
    if (/\/analysis\/game\//.test(location.pathname)) return true;
    // Without a review anchor, only offer the fallback where chess.com is
    // showing a result. An in-progress game would only produce an error.
    var marks = document.querySelectorAll('[class*="game-over"], [class*="game-result"]');
    for (var i = 0; i < marks.length; i++) {
      if (marks[i].offsetParent !== null) return true;
    }
    return false;
  }

  function sync() {
    // A leftover from a previous injection must not become a duplicate ID.
    var stale = document.getElementById('cr-open-review-inline');
    if (stale && stale !== inline) stale.remove();
    var url = currentGame();
    var anchor = url ? reviewAnchor() : null;

    // Drop an inline button whose anchor was re-rendered or hidden.
    if (inline && (!inline.isConnected || inline.__anchor !== anchor)) {
      inline.remove();
      inline = null;
    }

    if (anchor && anchor.parentElement) {
      if (!inline) {
        inline = makeInline(anchor);
        anchor.parentElement.insertBefore(inline, anchor.nextSibling);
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
