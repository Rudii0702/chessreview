'use strict';

const $ = (sel) => document.querySelector(sel);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CR_TOOLS = window.ChessReviewTools;
// The first page URL carries this launch's session code. Sending it as a header
// proves a request came from this window, not from another website.
const SESSION_TOKEN = (() => {
  try { return new URLSearchParams(location.search).get('token') || ''; } catch (e) { return ''; }
})();

const GLYPH = {
  brilliant: '!!', great: '!', best: '\u2605', excellent: '\u2713', good: '\u2713',
  book: '\u25a4', inaccuracy: '?!', mistake: '?', miss: '\u2717', blunder: '??', forced: '\u2192',
};
const LABEL = {
  brilliant: 'Brilliant', great: 'Great', best: 'Best', excellent: 'Excellent', good: 'Good',
  book: 'Book', inaccuracy: 'Inaccuracy', mistake: 'Mistake', miss: 'Miss', blunder: 'Blunder',
  forced: 'Forced',
};
const REPORT_CLASSES = ['brilliant', 'great', 'best', 'excellent', 'good', 'book',
  'inaccuracy', 'mistake', 'miss', 'blunder'];
// chess.com's classification colours, mirrored from the CSS variables.
const CLASS_COLOR = {
  brilliant: '#1baca6', great: '#5b8bb0', best: '#81b64c', excellent: '#96bc4b',
  good: '#7fa650', book: '#a88865', inaccuracy: '#f7c631', mistake: '#ffa459',
  miss: '#ff7769', blunder: '#fa412d',
};

const state = {
  settings: {}, games: [], game: null, moves: [], fens: [], report: null,
  ply: 0, flipped: false, site: 'all', query: '',
  showBest: false, showDetail: false, step: null, lineFens: null,
  pieceEls: new Map(), sqEls: {}, busy: false, syncSeq: null, openSeq: null, pendingOpen: null,
  opening: null,
  variation: null, variationBusy: false, variationSeq: 0,
  selectedSq: null, legal: null, press: null, pendingPromotion: null,
  gamesTotal: 0, hasMore: false, resumable: false, cancelling: false,
  puzzle: null, puzzles: [], puzzleIndex: 0, returnGameId: null, puzzleKind: 'mistake',
  oldAnalysis: false, queue: null, queueSeq: null, progressData: null, kbSq: null,
};

let pendingImportFiles = [];
const PIECE_WORDS = { p: 'pawn', n: 'knight', b: 'bishop', r: 'rook', q: 'queen', k: 'king' };
const BOARD_LABEL = 'Chess board. Use the arrow keys to move the cursor and Enter to select a square.';

const legalCache = new Map();
const legalPending = new Map();

// ------------------------------------------------------------------ api

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (SESSION_TOKEN) headers['X-ChessReview-Token'] = SESSION_TOKEN;
  return headers;
}

async function api(path, body) {
  const opts = body === undefined ? { headers: authHeaders() } : {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) throw new Error(data.error || ('Request failed (' + res.status + ')'));
  return data;
}

async function apiText(path) {
  const res = await fetch(path, { headers: authHeaders() });
  const text = await res.text();
  if (!res.ok) {
    let message = '';
    try { message = JSON.parse(text).error; } catch (e) { /* not JSON */ }
    throw new Error(message || ('Request failed (' + res.status + ')'));
  }
  return text;
}

let toastTimer = null;
function toast(message, kind) {
  const el = $('#toast');
  el.textContent = message;
  el.className = 'toast' + (kind === 'ok' ? ' ok' : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4200);
}

// ------------------------------------------------------------------ board geometry

function parseFen(fen) {
  const rows = (fen || '').split(' ')[0].split('/');
  const board = new Array(64).fill(null);
  for (let r = 0; r < 8 && r < rows.length; r++) {
    let f = 0;
    for (const ch of rows[r]) {
      if (ch >= '1' && ch <= '8') { f += parseInt(ch, 10); continue; }
      if (f > 7) break;
      board[r * 8 + f] = { type: ch.toLowerCase(), color: ch === ch.toUpperCase() ? 'w' : 'b' };
      f++;
    }
  }
  return board;
}

function sqFromName(name) {
  if (!name || name.length < 2) return 0;
  const file = name.charCodeAt(0) - 97;
  const rank = parseInt(name[1], 10);
  return (8 - rank) * 8 + file;
}

function sqName(sq) {
  return 'abcdefgh'[sq % 8] + String(8 - Math.floor(sq / 8));
}

function displayToSq(col, row) {
  return state.flipped ? (7 - row) * 8 + (7 - col) : row * 8 + col;
}

function sqToDisplay(sq) {
  const file = sq % 8;
  const rank = Math.floor(sq / 8);
  return state.flipped ? { col: 7 - file, row: 7 - rank } : { col: file, row: rank };
}

const PIECE_FILES = { k: 'K', q: 'Q', r: 'R', b: 'B', n: 'N', p: 'P' };

function pieceUrl(p) {
  // The bundled set is the original two-tone naming; the alternatives use the
  // usual wK/bK piece-set layout.
  const set = state.settings.pieceSet || 'chessnut';
  if (set === 'classic') return '/pieces/' + p.type + (p.color === 'w' ? 'lt' : 'dt') + '.svg';
  return '/pieces/' + set + '/' + p.color + PIECE_FILES[p.type] + '.svg';
}

function pieceKey(p) { return p.color + p.type; }

// A captured piece shrinks away instead of vanishing mid-animation.
function fadeOutPiece(el) {
  el.classList.add('gone');
  setTimeout(() => el.remove(), 150);
}

function placeEl(el, sq) {
  const { col, row } = sqToDisplay(sq);
  el.style.transform = 'translate(' + (col * 100) + '%,' + (row * 100) + '%)';
}

// ------------------------------------------------------------------ rendering: board

function renderSquares() {
  const wrap = $('#squares');
  wrap.innerHTML = '';
  const frag = document.createDocumentFragment();
  state.sqEls = {};
  for (let row = 0; row < 8; row++) {
    for (let col = 0; col < 8; col++) {
      const sq = displayToSq(col, row);
      const file = sq % 8;
      const rank = Math.floor(sq / 8);
      const div = document.createElement('div');
      div.className = 'sq ' + ((file + rank) % 2 === 0 ? 'light' : 'dark');
      div.dataset.sq = String(sq);
      div.setAttribute('role', 'img');
      div.setAttribute('aria-label', sqName(sq) + ', empty');
      if (row === 7) {
        const s = document.createElement('span');
        s.className = 'coord file';
        s.textContent = 'abcdefgh'[file];
        div.appendChild(s);
      }
      if (col === 0) {
        const s = document.createElement('span');
        s.className = 'coord rank';
        s.textContent = String(8 - rank);
        div.appendChild(s);
      }
      frag.appendChild(div);
      state.sqEls[sq] = div;
    }
  }
  wrap.appendChild(frag);
}

function renderPieces(fen, animFrom, animTo) {
  const target = parseFen(fen);
  const layer = $('#pieces');

  if (animFrom !== undefined && animFrom !== null && state.pieceEls.size) {
    const el = state.pieceEls.get(animFrom);
    if (el) {
      const cap = state.pieceEls.get(animTo);
      if (cap && cap !== el) { fadeOutPiece(cap); state.pieceEls.delete(animTo); }
      state.pieceEls.delete(animFrom);
      state.pieceEls.set(animTo, el);
      placeEl(el, animTo);
    }
  }

  for (let sq = 0; sq < 64; sq++) {
    const want = target[sq];
    const el = state.pieceEls.get(sq);
    if (!want) {
      if (el) { el.remove(); state.pieceEls.delete(sq); }
      continue;
    }
    if (el && el.dataset.piece === pieceKey(want)) continue;
    if (el) { el.remove(); state.pieceEls.delete(sq); }
    const node = document.createElement('div');
    node.className = 'piece';
    node.dataset.piece = pieceKey(want);
    node.style.backgroundImage = 'url("' + pieceUrl(want) + '")';
    placeEl(node, sq);
    layer.appendChild(node);
    state.pieceEls.set(sq, node);
  }
  // Keep each square's spoken label in step with the pieces on it.
  for (let sq = 0; sq < 64; sq++) {
    const cell = state.sqEls[sq];
    if (!cell) continue;
    const piece = target[sq];
    cell.setAttribute('aria-label', sqName(sq) + ', ' + (piece
      ? (piece.color === 'w' ? 'white ' : 'black ') + PIECE_WORDS[piece.type]
      : 'empty'));
  }
}

function paintSelection() {
  if (state.selectedSq === null || !state.legal) return;
  if (state.legal.fen !== currentPositionFen()) return;
  if (state.sqEls[state.selectedSq]) state.sqEls[state.selectedSq].classList.add('selected');
  const seen = new Set();
  state.legal.moves.forEach((m) => {
    if (sqFromName(m.from) !== state.selectedSq) return;
    const to = sqFromName(m.to);
    if (seen.has(to)) return;
    seen.add(to);
    if (state.sqEls[to]) state.sqEls[to].classList.add(m.capture ? 'capture' : 'target');
  });
}

function highlight() {
  Object.values(state.sqEls).forEach((el) =>
    el.classList.remove('last', 'best', 'step', 'selected', 'target', 'capture'));
  if (state.variation) {
    const moves = state.variation.moves;
    const res = moves[moves.length - 1];
    if (res) {
      const from = sqFromName(res.uci.slice(0, 2));
      const to = sqFromName(res.uci.slice(2, 4));
      [from, to].forEach((sq) => { if (state.sqEls[sq]) state.sqEls[sq].classList.add('last'); });
    }
    paintSelection();
    return;
  }
  if (state.puzzle) {
    const pz = state.puzzle;
    if (pz.wrongUci && !pz.solved && !pz.revealed) {
      const from = sqFromName(pz.wrongUci.slice(0, 2));
      const to = sqFromName(pz.wrongUci.slice(2, 4));
      [from, to].forEach((sq) => { if (state.sqEls[sq]) state.sqEls[sq].classList.add('last'); });
    }
    paintSelection();
    return;
  }
  const step = currentStep();
  if (step && step.uci) {
    // Walking the engine line: the board shows that position, so only the
    // line's own move is marked.
    const sFrom = sqFromName(step.uci.slice(0, 2));
    const sTo = sqFromName(step.uci.slice(2, 4));
    [sFrom, sTo].forEach((sq) => { if (state.sqEls[sq]) state.sqEls[sq].classList.add('step'); });
    return;
  }
  if (state.ply === 0) { paintSelection(); return; }
  const mv = state.moves[state.ply - 1];
  if (!mv) { paintSelection(); return; }
  const from = sqFromName(mv.uci.slice(0, 2));
  const to = sqFromName(mv.uci.slice(2, 4));
  [from, to].forEach((sq) => { if (state.sqEls[sq]) state.sqEls[sq].classList.add('last'); });
  if (state.report && state.showBest) {
    const best = state.report.moves[state.ply - 1].bestUci;
    if (best) {
      const bTo = sqFromName(best.slice(2, 4));
      if (state.sqEls[bTo]) state.sqEls[bTo].classList.add('best');
    }
  }
  paintSelection();
}

// chess.com's arrow: a thick rounded shaft with a wide triangular head.
function addArrow(svg, uci, colour, opacity) {
  const from = sqFromName(uci.slice(0, 2));
  const to = sqFromName(uci.slice(2, 4));
  if (from === undefined || to === undefined) return;
  const a = center(from);
  const b = center(to);
  let dx = b.x - a.x;
  let dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  if (!len) return;
  dx /= len; dy /= len;
  const px = -dy;
  const py = dx;

  const headLen = Math.min(0.46, len * 0.5);
  const headHalf = 0.30;
  const start = { x: a.x + dx * 0.30, y: a.y + dy * 0.30 };
  const tip = { x: b.x - dx * 0.08, y: b.y - dy * 0.08 };
  const base = { x: tip.x - dx * headLen, y: tip.y - dy * headLen };

  const ns = 'http://www.w3.org/2000/svg';
  const shaft = document.createElementNS(ns, 'line');
  shaft.setAttribute('x1', start.x); shaft.setAttribute('y1', start.y);
  shaft.setAttribute('x2', base.x); shaft.setAttribute('y2', base.y);
  shaft.setAttribute('stroke', colour);
  shaft.setAttribute('stroke-width', '0.155');
  shaft.setAttribute('stroke-linecap', 'round');

  const head = document.createElementNS(ns, 'polygon');
  head.setAttribute('points', [
    tip.x + ',' + tip.y,
    (base.x + px * headHalf) + ',' + (base.y + py * headHalf),
    (base.x - px * headHalf) + ',' + (base.y - py * headHalf),
  ].join(' '));
  head.setAttribute('fill', colour);

  const group = document.createElementNS(ns, 'g');
  group.setAttribute('opacity', opacity);
  group.setAttribute('class', 'arrow');
  group.appendChild(shaft);
  group.appendChild(head);
  svg.appendChild(group);
}

// Book moves have no engine line: theory is not an engine pick, so there is no
// "best move" to walk through or draw. Older stored reviews still carry one.
function lineOf(mv) {
  if (!mv || mv.class === 'book') return null;
  return (mv.coach && mv.coach.notes && mv.coach.notes.line) || null;
}

function currentStep() {
  if (state.step === null || !state.report || state.ply === 0) return null;
  const line = lineOf(state.report.moves[state.ply - 1]);
  return line && line[state.step] ? line[state.step] : null;
}

// The line's positions, so the walkthrough can play the moves on the board
// instead of only drawing an arrow over the position you played.
async function ensureLineFens() {
  const mv = state.report && state.ply > 0 ? state.report.moves[state.ply - 1] : null;
  const line = lineOf(mv);
  if (!line || !line.length || !state.game) { state.lineFens = null; return; }
  if (state.lineFens && state.lineFens.ply === state.ply) return;
  try {
    const data = await api('/api/line?id=' + encodeURIComponent(state.game.id) + '&ply=' + state.ply);
    state.lineFens = { ply: state.ply, fens: data.fens || [] };
  } catch (e) {
    state.lineFens = null;
  }
}

function stepFen() {
  if (state.step === null || !state.lineFens || state.lineFens.ply !== state.ply) return null;
  return state.lineFens.fens[state.step + 1] || null;
}

// Repaints whatever the coach is currently talking about: the line position
// while walking through it, otherwise the game position.
async function paintWalkthrough(mv) {
  await ensureLineFens();
  const step = currentStep();
  const fen = stepFen();
  if (step && step.uci && fen) {
    renderPieces(fen, step.uci.slice(0, 2), step.uci.slice(2, 4));
  } else {
    renderPieces(state.fens[state.ply]);
  }
  highlight();
  drawArrows();
  if (mv) renderNotes(mv);
}

function drawArrows() {
  const svg = $('#overlayArrows');
  svg.innerHTML = '';
  if (state.variation) return;
  if (state.puzzle) {
    const pz = state.puzzle;
    if (pz.solved || pz.revealed) addArrow(svg, pz.item.bestUci, '#81b64c', 0.95);
    else if (pz.wrongUci) addArrow(svg, pz.wrongUci, '#d9503f', 0.65);
    return;
  }
  if (!state.report || state.ply === 0) return;

  const step = currentStep();
  if (step && step.uci) {
    // Once the board is showing the move, the arrow is a faded trail rather
    // than a shaft laid over the piece that just landed.
    addArrow(svg, step.uci, '#81b64c', stepFen() ? 0.35 : 0.95);
    return;
  }
  if (!state.showBest) return;

  const mv = state.report.moves[state.ply - 1];
  if (!mv || mv.class === 'book' || !mv.bestUci) return;
  addArrow(svg, mv.bestUci, mv.bestUci === mv.uci ? '#81b64c' : '#7fa7d0', 0.9);
}

function center(sq) {
  const { col, row } = sqToDisplay(sq);
  return { x: col + 0.5, y: row + 0.5 };
}

function showBadgeAt(uci, cls) {
  const holder = $('#boardBadge');
  if (!uci || !cls) { holder.style.display = 'none'; return; }
  const sq = sqFromName(uci.slice(2, 4));
  const { col, row } = sqToDisplay(sq);
  holder.style.display = 'flex';
  holder.style.left = (col * 12.5 - 1.1) + '%';
  holder.style.top = (row * 12.5 - 1.1) + '%';
  holder.innerHTML = '<span class="cls-badge ' + cls + '">' + (GLYPH[cls] || '') + '</span>';
}

function renderBadge() {
  if (state.variation) {
    const moves = state.variation.moves;
    const res = moves[moves.length - 1];
    if (res) { showBadgeAt(res.uci, res.class); return; }
  }
  const holder = $('#boardBadge');
  if (!state.report || state.ply === 0) { holder.style.display = 'none'; return; }
  const mv = state.report.moves[state.ply - 1];
  if (!mv) { holder.style.display = 'none'; return; }
  showBadgeAt(mv.uci, mv.class);
}

// ------------------------------------------------------------------ rendering: eval

function evalPercent(cp, mate) {
  if (mate !== null && mate !== undefined) return mate > 0 ? 100 : 0;
  const c = Math.max(-1000, Math.min(1000, cp || 0));
  const pct = 50 + 50 * (2 / (1 + Math.exp(-0.004 * c)) - 1);
  return Math.max(3, Math.min(97, pct));
}

function evalText(cp, mate) {
  if (mate !== null && mate !== undefined) return 'M' + Math.abs(mate);
  const v = (cp || 0) / 100;
  if (Math.abs(v) >= 10) return (v > 0 ? '+' : '') + v.toFixed(0);
  return (v > 0 ? '+' : '') + v.toFixed(1);
}

function paintEval(cp, mate) {
  const white = $('#evalWhite');
  const black = $('#evalBlack');
  const label = $('#evalLabel');
  const pct = evalPercent(cp, mate);
  white.style.height = pct + '%';
  black.style.height = (100 - pct) + '%';
  label.textContent = evalText(cp, mate);
  label.className = 'evalbar-label' + (pct >= 50 ? '' : ' neg');
}

function renderEval() {
  if (state.variation) {
    const moves = state.variation.moves;
    const res = moves[moves.length - 1];
    if (res) { paintEval(res.whiteCpAfter, res.mateWhiteAfter); return; }
  }
  const white = $('#evalWhite');
  const black = $('#evalBlack');
  const label = $('#evalLabel');
  if (!state.report || state.ply >= state.report.graph.length) {
    white.style.height = '50%';
    black.style.height = '50%';
    label.textContent = '\u2013';
    label.className = 'evalbar-label';
    return;
  }
  const g = state.report.graph[state.ply];
  paintEval(g.cp, g.mate);
}

function renderGraph() {
  const svg = $('#evalGraph');
  svg.innerHTML = '';
  const legend = $('#graphLegend');

  const empty = $('#graphEmpty');
  if (empty) empty.hidden = !!(state.report && state.report.graph.length);

  if (!state.report || !state.report.graph.length) {
    legend.textContent = '';
    return;
  }

  const pts = state.report.graph.map((g, i) => {
    const x = (i / Math.max(1, state.report.graph.length - 1)) * 1000;
    const pct = evalPercent(g.cp, g.mate);
    let y = 132 - (pct / 100) * 132;
    y = Math.max(3, Math.min(129, y));
    return [x, y];
  });

  const linePath = pts.map((p, i) => (i === 0 ? 'M' : 'L') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
  const whiteArea = 'M0 0 L' + pts.map((p) => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' L') +
    ' L1000 0 Z';
  const blackArea = 'M0 132 L' + pts.map((p) => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' L') +
    ' L1000 132 Z';

  let html = '';
  html += '<rect x="0" y="0" width="1000" height="132" fill="#26241f"/>';
  html += '<path d="' + whiteArea + '" fill="#e9e9d8" opacity="0.92"/>';
  html += '<path d="' + blackArea + '" fill="#2f2d29"/>';
  html += '<line x1="0" y1="66" x2="1000" y2="66" stroke="#6b665c" stroke-width="1" ' +
    'stroke-dasharray="4 6" opacity="0.6" vector-effect="non-scaling-stroke"/>';
  html += '<path d="' + linePath + '" fill="none" stroke="#4a473f" stroke-width="1.5" ' +
    'vector-effect="non-scaling-stroke" opacity="0.7"/>';

  state.report.moves.forEach((mv, i) => {
    if (!['mistake', 'blunder', 'miss', 'inaccuracy'].includes(mv.class)) return;
    const p = pts[i + 1];
    if (!p) return;
    const color = { mistake: '#ffa459', blunder: '#fa412d', miss: '#ff7769', inaccuracy: '#f7c631' }[mv.class];
    html += '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="3.4" fill="' + color +
      '" stroke="#1c1b19" stroke-width="1"/>';
  });

  const cx = pts[state.ply] ? pts[state.ply][0] : 0;
  html += '<line x1="' + cx.toFixed(1) + '" y1="0" x2="' + cx.toFixed(1) + '" y2="132" ' +
    'stroke="#81b64c" stroke-width="1.5" opacity="0.85" vector-effect="non-scaling-stroke"/>';

  svg.innerHTML = html;
  legend.textContent = state.report.graph.length + ' positions';
}

// ------------------------------------------------------------------ rendering: panels

function renderPlayers() {
  const g = state.game;
  const top = $('#playerTop');
  const bottom = $('#playerBottom');
  if (state.puzzle) {
    const p = state.puzzle.item;
    const white = { name: p.white || 'White', color: 'white' };
    const black = { name: p.black || 'Black', color: 'black' };
    const bottomP = state.flipped ? black : white;
    const topP = state.flipped ? white : black;
    const mkP = (pl) => '<span class="player-dot ' + pl.color + '"></span>' +
      '<span class="pname">' + esc(pl.name) + '</span><span class="spacer"></span>';
    top.innerHTML = mkP(topP);
    bottom.innerHTML = mkP(bottomP);
    return;
  }
  if (!g) { top.innerHTML = ''; bottom.innerHTML = ''; return; }

  const white = { name: g.white, elo: g.white_elo, color: 'white' };
  const black = { name: g.black, elo: g.black_elo, color: 'black' };
  const bottomP = state.flipped ? black : white;
  const topP = state.flipped ? white : black;

  const r = state.report;
  const accFor = (color) => (r ? r.accuracy[color].toFixed(1) + '%' : '');

  const mk = (p) => (
    '<span class="player-dot ' + p.color + '"></span>' +
    '<span class="pname">' + esc(p.name) + '</span>' +
    (p.elo ? '<span class="prating">(' + p.elo + ')</span>' : '') +
    '<span class="spacer"></span>' +
    (r ? '<span class="game-acc">' + accFor(p.color) + '</span>' : '')
  );
  top.innerHTML = mk(topP);
  bottom.innerHTML = mk(bottomP);
}

function esc(s) {
  return String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function cellName(color) {
  const r = state.report;
  const h = (r && r.headers) || {};
  return h[color] || (color === 'white' ? 'White' : 'Black');
}

function renderReport() {
  const r = state.report;
  const accRow = $('#accuracyRow');
  const table = $('#classTable');
  const sub = $('#reportSub');

  const verdict = $('#reviewVerdict');

  const momentsEl = $('#keyMoments');
  const phaseEl = $('#phaseAccuracy');
  const exportBtn = $('#exportPgnBtn');
  const oldNote = $('#oldReviewNote');
  const storyEl = $('#gameStory');
  const timeEl = $('#timeCheck');
  if (!r) {
    accRow.innerHTML = '<div class="acc empty">Analyze this game to see your accuracy</div>';
    table.innerHTML = '';
    verdict.hidden = true;
    sub.textContent = '';
    momentsEl.hidden = true;
    momentsEl.innerHTML = '';
    phaseEl.hidden = true;
    phaseEl.innerHTML = '';
    if (oldNote) oldNote.hidden = true;
    if (storyEl) { storyEl.hidden = true; storyEl.innerHTML = ''; }
    if (timeEl) { timeEl.hidden = true; timeEl.innerHTML = ''; }
    if (exportBtn) exportBtn.hidden = true;
    updateAnalyzeButton();
    renderControls();
    return;
  }

  const mine = state.game && state.game.user_color === 'black' ? 'black' : 'white';
  const mkAcc = (color) => {
    const value = r.accuracy[color];
    const name = cellName(color);
    const elo = r.headers[color + 'Elo'];
    const better = r.accuracy[color] >= r.accuracy[color === 'white' ? 'black' : 'white'];
    return '<div class="acc' + (better ? ' better' : '') + '">' +
      '<div class="acc-label"><span class="player-dot ' + color + '"></span>' +
      esc(name) + (color === mine ? ' <i class="you-tag">you</i>' : '') + '</div>' +
      '<div class="acc-value">' + value.toFixed(1) + '<span>%</span></div>' +
      '<div class="acc-bar"><i style="width:' + Math.max(2, value) + '%"></i></div>' +
      '<div class="acc-acpl">' + (elo ? esc(elo) + ' \u00b7 ' : '') +
      'avg loss ' + r.acpl[color] + ' cp</div></div>';
  };
  accRow.innerHTML = mkAcc('white') + mkAcc('black');

  // The one-line verdict chess.com opens a review with.
  const PLURAL = { inaccuracy: 'inaccuracies', mistake: 'mistakes', blunder: 'blunders', miss: 'missed wins' };
  const slips = ['blunder', 'miss', 'mistake', 'inaccuracy']
    .map((cls) => [cls, r.counts[mine][cls] || 0])
    .filter(([, n]) => n > 0)
    .map(([cls, n]) => n + ' ' + (n > 1 ? PLURAL[cls] : LABEL[cls].toLowerCase()));
  verdict.textContent = slips.length
    ? 'Your game: ' + slips.join(' \u00b7 ') + '.'
    : 'Your game: nothing worse than a good move.';
  verdict.hidden = false;
  renderReviewSummary(r);
  if (oldNote) oldNote.hidden = !state.oldAnalysis;
  if (storyEl) {
    const text = CR_TOOLS ? CR_TOOLS.story(r, { you: mine }) : '';
    storyEl.hidden = !text;
    storyEl.innerHTML = text
      ? '<div class="summary-head">Game story</div><p>' + esc(text) + '</p>' : '';
  }
  renderTimeCheck(r, mine);
  if (exportBtn) exportBtn.hidden = false;

  let html = '<div class="class-row head"><span>Move type</span><span class="num">White</span>' +
    '<span class="num">Black</span></div>';
  REPORT_CLASSES.forEach((cls) => {
    const w = r.counts.white[cls] || 0;
    const b = r.counts.black[cls] || 0;
    html += '<div class="class-row">' +
      '<span class="cls-label"><span class="cls-badge ' + cls + '">' + GLYPH[cls] + '</span>' +
      '<span class="text-' + cls + '">' + LABEL[cls] + '</span></span>' +
      '<span class="num' + (w ? '' : ' zero') + '">' + w + '</span>' +
      '<span class="num' + (b ? '' : ' zero') + '">' + b + '</span></div>';
  });
  table.innerHTML = html;

  const opening = r.opening && r.opening.name ? r.opening.name : '';
  const engine = r.engine || {};
  const reduced = engine.minDepth && engine.minDepth < engine.depth;
  // Shallow searches move the labels around (measured: depth 12-14 games agree
  // with a depth-24 reference only 62-77% of the time), so say so.
  sub.textContent = (opening ? opening + ' \u00b7 ' : '') + 'depth ' + engine.depth +
    (reduced ? ' \u00b7 long game, reduced search' : '') +
    (engine.depth < 16 ? ' \u00b7 shallow, labels can shift' : '');
  updateAnalyzeButton();
  renderControls();
}

function updateAnalyzeButton() {
  const btn = $('#analyzeBtn');
  if (!btn || state.busy) return;
  if (state.puzzle) {
    btn.disabled = true;
    btn.textContent = 'Puzzle mode';
    return;
  }
  btn.disabled = false;
  btn.textContent = state.resumable ? 'Resume review' : (state.report ? 'Re-analyze' : 'Analyze game');
}

// The 3-4 turning points and accuracy by opening, middlegame and endgame.
function renderReviewSummary(r) {
  const momentsEl = $('#keyMoments');
  const phaseEl = $('#phaseAccuracy');
  if (!momentsEl || !phaseEl || !CR_TOOLS) return;
  const summary = CR_TOOLS.summarize(r);
  if (summary.moments.length) {
    momentsEl.hidden = false;
    momentsEl.innerHTML = '<div class="summary-head">Key moments</div>' + summary.moments.map((m) => {
      const side = m.color === 'black' ? 'Black' : 'White';
      const pawns = (Math.max(0, m.cpLoss) / 100).toFixed(1).replace(/\.0$/, '');
      const detail = (m.class === 'brilliant' || m.class === 'great')
        ? 'turning point'
        : 'lost ' + pawns + ' pawn' + (pawns === '1' ? '' : 's');
      return '<button type="button" class="moment-row" data-ply="' + m.ply + '" title="Jump to this move">' +
        '<span class="moment-move">' + esc(m.num) + (m.color === 'white' ? '.' : '...') + ' ' + esc(m.san) + '</span>' +
        '<span class="cls-badge ' + m.class + '">' + (GLYPH[m.class] || '') + '</span>' +
        '<span class="moment-tag text-' + m.class + '">' + esc(LABEL[m.class] || m.class) + '</span>' +
        '<span class="moment-note">' + esc(side) + ' ' + detail + '</span></button>';
    }).join('');
  } else {
    momentsEl.hidden = true;
    momentsEl.innerHTML = '';
  }
  if (summary.phases.length) {
    const cell = (v) => (v === null || v === undefined ? '\u2013' : v.toFixed(1) + '%');
    phaseEl.hidden = false;
    phaseEl.innerHTML = '<div class="summary-head">Accuracy by phase</div>' +
      '<table class="phase-table"><tr><th>Phase</th><th>White</th><th>Black</th></tr>' +
      summary.phases.map((p) => '<tr><td>' + esc(p.name) + '</td><td>' + cell(p.white) +
        '</td><td>' + cell(p.black) + '</td></tr>').join('') + '</table>';
  } else {
    phaseEl.hidden = true;
    phaseEl.innerHTML = '';
  }
}

function formatClock(sec) {
  const total = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return m + ':' + (s < 10 ? '0' : '') + s;
}

// One line about the time left on your moves, when the game has clocks.
function renderTimeCheck(r, mine) {
  const el = $('#timeCheck');
  if (!el || !CR_TOOLS) return;
  const tc = CR_TOOLS.timeCheck(r, state.moves, mine);
  if (!tc.hasData) { el.hidden = true; el.innerHTML = ''; return; }
  let text;
  if (tc.lowMoves === 0) {
    text = 'You had at least 30 seconds left on each of your ' + tc.moves + ' timed moves.';
  } else {
    text = 'You played ' + tc.lowMoves + ' of your ' + tc.moves +
      ' timed moves with under 30 seconds left.';
    if (tc.lowSlips > 0) {
      text += ' ' + tc.lowSlips + ' of those ' + (tc.lowSlips === 1
        ? 'was a mistake, miss or blunder' : 'were mistakes, misses or blunders') +
        (tc.lowBlunders ? ' (' + tc.lowBlunders + ' blunder' + (tc.lowBlunders === 1 ? '' : 's') + ')' : '') + '.';
    } else {
      text += ' None of them were mistakes, misses or blunders.';
    }
  }
  el.hidden = false;
  el.innerHTML = '<div class="summary-head">Time check</div><p>' + esc(text) + '</p>';
}

function renderMoves() {
  const list = $('#moveList');
  const moves = state.moves;
  if (state.puzzle) {
    list.innerHTML = '<div class="empty-state">Puzzle mode \u2014 find the best move on the board.</div>';
    return;
  }
  if (!moves.length) {
    list.innerHTML = '<div class="empty-state">No moves</div>';
    return;
  }
  const r = state.report;
  let html = '';
  for (let i = 0; i < moves.length; i += 2) {
    html += '<div class="move-row"><div class="move-no">' + (i / 2 + 1) + '.</div>';
    html += moveCell(moves[i], i, r);
    html += moves[i + 1] ? moveCell(moves[i + 1], i + 1, r) : '<div class="move-cell blank"></div>';
    html += '</div>';
  }
  list.innerHTML = html;
}

function moveCell(mv, index, report) {
  const cls = report && report.moves[index] ? report.moves[index].class : null;
  const active = state.ply === index + 1 ? ' active' : '';
  const clock = typeof mv.clock === 'number'
    ? '<span class="move-clock" title="Time left after this move">' + formatClock(mv.clock) + '</span>'
    : '';
  return '<div class="move-cell' + active + '" data-ply="' + (index + 1) + '">' +
    (cls ? '<span class="cls-badge ' + cls + '">' + (GLYPH[cls] || '') + '</span>' : '') +
    '<span class="san">' + esc(mv.san) + '</span>' + clock + '</div>';
}

function noteBullets(items) {
  return '<ul class="note-list">' + items.map((n) => '<li>' + esc(n) + '</li>').join('') + '</ul>';
}

function sacrificeWord(points) {
  if (points >= 8) return 'your queen';
  if (points >= 4.5) return 'a rook';
  if (points >= 2.5) return 'a piece';
  if (points >= 1.5) return 'the exchange';
  return 'a pawn';
}

// Why the move earned its label, in the coach's own words.
function classReason(mv) {
  const pawns = mv.cpLoss ? (mv.cpLoss / 100).toFixed(1) + ' pawns' : 'a little evaluation';
  switch (mv.class) {
    case 'brilliant':
      return 'A real sacrifice: you hand over ' + sacrificeWord(mv.sacrifice || 0) +
        ' and the engine still rates this the best move on the board — so the follow-up has to win it back.';
    case 'great':
      return 'This is the move that mattered: everything else gives the advantage away.';
    case 'best':
      return 'The engine\u2019s top move — nothing else is stronger here.';
    case 'excellent':
      return 'Practically the best move; the evaluation barely moves.';
    case 'good':
      return 'A solid move. The engine had something slightly sharper.';
    case 'book':
      return 'Opening theory — a known line rather than a new idea of yours.';
    case 'inaccuracy':
      return 'A small slip: it gives back part of the advantage, about ' + pawns + '.';
    case 'mistake':
      return 'This is where the position starts to go wrong — it costs about ' + pawns + '.';
    case 'miss':
      return 'You had a winning move and played this instead, so the win slipped away.';
    case 'blunder':
      return 'This is the kind that loses material or the game, so the engine marks it a blunder.';
    default:
      return '';
  }
}

// What the opponent does about it, when the move gave something away.
function problemSentence(mv) {
  if (!mv.punishSan) return '';
  if (['inaccuracy', 'mistake', 'miss', 'blunder'].indexOf(mv.class) < 0) return '';
  const loss = mv.materialLoss || 0;
  if (loss >= 1.5) {
    const points = (Math.round(loss * 10) / 10).toString().replace(/\.0$/, '');
    return 'The reply it allows is ' + mv.punishSan + ' — it wins about ' + points + ' points of material.';
  }
  if (mv.class === 'miss') return '';
  return 'The reply it allows is ' + mv.punishSan + '.';
}

// The engine's continuation, said as a sentence rather than a bare move list.
function followupSentence(line, startsWithPlayed) {
  if (!line || !line.length) return '';
  // "a quiet pawn move" / "repositions the rook" add nothing here.
  const noise = /^(a quiet|repositions)/i;
  const parts = line.slice(0, 4).map((s) =>
    (s.why && !noise.test(s.why) ? s.san + ' (' + s.why + ')' : s.san));
  const lead = startsWithPlayed ? 'The engine sees it going ' : 'The engine wanted ';
  return lead + parts.join(', then ') + (line.length > 4 ? ', and so on.' : '.');
}

// One move of the engine line at a time, with a Continue button (chess.com's
// "explain the best move" walkthrough).
function stepHtml(line, index) {
  const item = line[index] || line[0];
  const last = index >= line.length - 1;
  return '<div class="step-head">Engine line ' +
    '<span class="step-count">' + (index + 1) + ' / ' + line.length + '</span></div>' +
    '<div class="step-row"><span class="step-num">' + (index + 1) + '.</span>' +
    '<span class="step-san">' + esc(item.san) + '</span>' +
    '<span class="step-why">' + esc(item.why || '') + '</span></div>' +
    '<div class="step-actions"><button class="btn ' + (last ? 'ghost' : 'primary') +
    ' small" data-step="' + (last ? 'restart' : 'next') + '">' +
    (last ? 'Restart' : 'Continue') + '</button></div>';
}

// The Explain panel: what the played move actually does, or (with "Show best
// move" on) the engine's line with a reason for each move in it.
function renderNotes(mv) {
  const box = $('#coachDetail');
  const coach = (mv && mv.coach) || {};
  const notes = coach.notes;
  if (!notes) { box.textContent = coach.detail || ''; return; }

  const bookMove = !!mv && mv.class === 'book';
  if (!bookMove && state.step !== null && notes.line && notes.line.length) {
    box.innerHTML = stepHtml(notes.line, state.step);
    return;
  }

  if (!bookMove && state.showBest && notes.line && notes.line.length) {
    const first = notes.line[0];
    const rest = notes.line.slice(1);
    let html = '<div class="note-head">Engine\u2019s pick: <b>' + esc(first.san) + '</b>' +
      (first.why ? ' \u2014 ' + esc(first.why) : '') + '</div>';
    if (rest.length) {
      html += '<div class="note-head subtle">Why it works</div><div class="note-line">' +
        rest.map((m, i) => '<div class="note-row"><span class="note-num">' + (i + 2) + '.</span>' +
          '<span class="note-san">' + esc(m.san) + '</span>' +
          '<span class="note-why">' + esc(m.why) + '</span></div>').join('') + '</div>';
    }
    box.innerHTML = html;
    return;
  }

  // Explain on its own: why this move got the label it did, what it did on the
  // board, and how the engine saw it continuing (or what it wanted instead).
  const played = notes.played || [];
  // Book moves: no engine continuation, even if an older review stored one.
  const line = bookMove ? [] : (notes.line || []);
  const label = LABEL[mv.class] || coach.title || 'this move';
  let html = '<div class="note-head">Why it\u2019s ' + esc(label) + '</div>';
  const reason = classReason(mv);
  if (reason) html += '<div class="note-reason">' + esc(reason) + '</div>';
  if (played.length) {
    html += '<div class="note-head subtle">What the move did</div>' + noteBullets(played);
  }
  const problem = problemSentence(mv);
  if (problem) {
    html += '<div class="note-head subtle">What went wrong</div><div class="note-reason">' +
      esc(problem) + '</div>';
  }
  const sameMove = line.length && line[0].uci && line[0].uci === mv.uci;
  const followup = followupSentence(line, sameMove);
  if (followup) {
    html += '<div class="note-head subtle">' +
      (sameMove ? 'What the engine expects' : 'What it should have been') +
      '</div><div class="note-reason">' + esc(followup) + '</div>';
  }
  box.innerHTML = html;
}

function renderCoach() {
  const text = $('#coachText');
  const title = $('#coachTitle');
  const detail = $('#coachDetail');
  const actions = $('#coachActions');
  const r = state.report;

  if (state.puzzle) {
    renderPuzzleCoach();
    return;
  }
  const retryBtn = $('#retryBtn');
  if (actions) actions.hidden = false;
  if (retryBtn) retryBtn.hidden = true;
  if (state.variation) {
    renderVariationCoach();
    return;
  }

  if (!r || state.ply === 0) {
    title.textContent = r ? 'game review' : 'waiting for a review';
    if (!r) {
      text.innerHTML = 'Pick a game on the left and press <b>Analyze game</b>. I go through ' +
        'every move, tell you what was best, and why.';
    } else {
      const side = state.game && state.game.user_color === 'black' ? 'Black' : 'White';
      text.innerHTML = 'You played <b>' + side + '</b> against <b>' +
        esc(state.game ? (state.game.user_color === 'black' ? state.game.white : state.game.black) : '') +
        '</b>. Step through the moves, or drag a piece on the board (or click it, then its square) to try a different move.';
    }
    detail.hidden = true;
    $('#coachCard').style.borderTopColor = '';
    $('#showBestBtn').style.display = '';
    return;
  }

  const mv = r.moves[state.ply - 1];
  if (!mv) return;
  // The card picks up the colour of the move being reviewed.
  $('#coachCard').style.borderTopColor = CLASS_COLOR[mv.class] || '';
  // A book move has no "best move" to offer: take the button out of the row
  // entirely (Explain stretches to fill it) and put it back on the next move
  // that is not theory.
  announce('Move ' + state.ply + ': ' + mv.san + (mv.class && mv.class !== 'book' && mv.class !== 'best' ? ', ' + (LABEL[mv.class] || mv.class) : '') + '.');
  const bookMove = mv.class === 'book';
  const bestBtn = $('#showBestBtn');
  bestBtn.style.display = bookMove ? 'none' : '';
  bestBtn.textContent = state.showBest ? 'Hide best move' : 'Show best move';
  if (retryBtn) {
    retryBtn.hidden = !(mv.bestUci && mv.fenBefore &&
      ['blunder', 'miss', 'mistake'].includes(mv.class));
  }
  title.innerHTML = '<span class="text-' + mv.class + '">' + (LABEL[mv.class] || '') + '</span>' +
    ' &middot; ' + esc(mv.num) + (mv.color === 'white' ? '.' : '...') + ' ' + esc(mv.san);
  text.textContent = mv.coach.text;
  renderNotes(mv);
  detail.hidden = !state.showDetail;
}

// ------------------------------------------------------------------ try another move

function currentPositionFen() {
  if (state.variation) return state.variation.fen;
  return state.fens[state.ply] || '';
}

function displayedFen() {
  const step = currentStep();
  if (step && state.step !== null) return stepFen() || currentPositionFen();
  return currentPositionFen();
}

function variationSequence(v) {
  return v.moves.map((m, i) => {
    const p = v.basePly + i;
    const num = Math.floor(p / 2) + 1;
    if (p % 2 === 0) return num + '. ' + m.san;
    return (i === 0 ? num + '... ' : '') + m.san;
  }).join(' ');
}

function renderControls() {
  const bar = $('#variationBar');
  const gameControls = $('#gameControls');
  const board = $('#board');
  if (!bar || !gameControls) return;
  const active = !!(state.variation || state.variationBusy);
  const puzzleActive = !!state.puzzle;
  bar.hidden = !active;
  gameControls.hidden = active || puzzleActive;
  if (board) {
    const puzzleOpen = puzzleActive && !state.puzzle.solved && !state.puzzle.revealed;
    const canMove = ((state.report && !puzzleActive) || puzzleOpen) && !state.busy && !state.variationBusy;
    board.classList.toggle('can-move', !!canMove);
    board.title = puzzleActive
      ? (puzzleOpen ? (state.puzzle.item.kind === 'opening' ? 'Find a book move for ' : 'Find the best move for ') +
        (state.puzzle.item.color === 'black' ? 'Black' : 'White') + '. Arrow keys move the cursor; Enter selects.' : '')
      : (state.report ? 'Drag a piece, or click it and then its square, to try another move. When the board has focus, arrow keys move the cursor and Enter selects.' : '');
  }
  renderPuzzleControls();
  if (!active) return;
  const movesEl = $('#variationMoves');
  const undoBtn = $('#undoVariationBtn');
  const exitBtn = $('#exitVariationBtn');
  const v = state.variation;
  if (state.variationBusy) {
    if (v) {
      const seq = variationSequence(v);
      movesEl.textContent = seq + ' \u2026';
      movesEl.title = seq;
    } else {
      movesEl.textContent = 'Evaluating move\u2026';
      movesEl.title = '';
    }
    undoBtn.disabled = true;
    exitBtn.textContent = v ? 'Back to game' : 'Cancel';
  } else if (v) {
    const seq = variationSequence(v);
    movesEl.textContent = seq;
    movesEl.title = seq;
    undoBtn.disabled = !v.moves.length;
    exitBtn.textContent = 'Back to game';
  }
}

function hidePromotionPicker() {
  const picker = $('#promotionPicker');
  if (picker) {
    picker.hidden = true;
    picker.innerHTML = '';
  }
  state.pendingPromotion = null;
}

function cancelVariationState() {
  if (state.press) stopDragVisual(state.press);
  state.variationSeq += 1;
  state.variation = null;
  state.variationBusy = false;
  state.selectedSq = null;
  state.legal = null;
  state.press = null;
  hidePromotionPicker();
  const board = $('#board');
  if (board) board.classList.remove('dragging');
}

function exitVariation() {
  if (!state.variation && !state.variationBusy) return;
  cancelVariationState();
  goTo(state.ply);
}

function undoVariationMove() {
  if (!state.variation || state.variationBusy) return;
  if (state.variation.moves.length <= 1) { exitVariation(); return; }
  state.variation.moves.pop();
  const last = state.variation.moves[state.variation.moves.length - 1];
  state.variation.fen = last.fenAfter;
  state.selectedSq = null;
  state.legal = null;
  renderPieces(state.variation.fen);
  highlight();
  drawArrows();
  renderBadge();
  renderEval();
  renderCoach();
  renderControls();
}

function clearStepForInteraction() {
  if (state.step === null) return;
  state.step = null;
  state.lineFens = null;
  renderPieces(displayedFen());
  highlight();
  drawArrows();
  renderBadge();
  if (state.report) renderCoach();
}

function fetchLegal(fen) {
  if (legalCache.has(fen)) return Promise.resolve(legalCache.get(fen));
  if (legalPending.has(fen)) return legalPending.get(fen);
  const pending = api('/api/legal?fen=' + encodeURIComponent(fen)).then((data) => {
    const moves = data.moves || [];
    legalCache.set(fen, moves);
    legalPending.delete(fen);
    return moves;
  }).catch((err) => {
    legalPending.delete(fen);
    throw err;
  });
  legalPending.set(fen, pending);
  return pending;
}

async function ensureLegal(fen) {
  const moves = await fetchLegal(fen);
  if (currentPositionFen() === fen) {
    state.legal = { fen, moves };
    paintSelection();
  }
  return moves;
}

function movesFromSquare(moves, sq) {
  return (moves || []).filter((m) => sqFromName(m.from) === sq);
}

function movesToSquare(moves, fromSq, toSq) {
  return (moves || []).filter((m) =>
    sqFromName(m.from) === fromSq && sqFromName(m.to) === toSq);
}

function positionSq(e) {
  const board = $('#board');
  const rect = board.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const x = e.clientX - rect.left;
  const y = e.clientY - rect.top;
  if (x < 0 || y < 0 || x >= rect.width || y >= rect.height) return null;
  const col = Math.max(0, Math.min(7, Math.floor((x / rect.width) * 8)));
  const row = Math.max(0, Math.min(7, Math.floor((y / rect.height) * 8)));
  return displayToSq(col, row);
}

function paintDragPosition(press) {
  if (!press.el) return;
  const rect = $('#board').getBoundingClientRect();
  const size = rect.width / 8;
  const x = press.lastX - rect.left - size / 2;
  const y = press.lastY - rect.top - size / 2;
  press.el.style.transform = 'translate(' + x + 'px,' + y + 'px)';
}

function startDragVisual(press) {
  if (press.dragging) return;
  press.dragging = true;
  state.selectedSq = press.from;
  paintSelection();
  const el = state.pieceEls.get(press.from);
  if (el) {
    el.classList.add('dragging');
    el.style.transition = 'none';
    press.el = el;
  }
  $('#board').classList.add('dragging');
  paintDragPosition(press);
}

function stopDragVisual(press) {
  const board = $('#board');
  if (board) board.classList.remove('dragging');
  if (press && press.el) {
    const el = press.el;
    el.classList.remove('dragging');
    el.style.transition = '';
    placeEl(el, press.from);
    press.el = null;
  }
}

async function beginBoardPress(e) {
  if (e.button !== undefined && e.button !== 0) return;
  if (e.target && e.target.closest && e.target.closest('#promotionPicker')) return;
  const puzzleOpen = state.puzzle && !state.puzzle.solved && !state.puzzle.revealed;
  if (!state.report && !puzzleOpen) {
    if (state.puzzle) return;
    if (state.game) toast('Analyze this game first, then you can try another move.');
    return;
  }
  if (state.busy || state.variationBusy) return;
  if (state.puzzle && state.puzzle.wrongUci) {
    state.puzzle.wrongUci = '';
    highlight();
    drawArrows();
  }
  if (state.step !== null) clearStepForInteraction();
  const sq = positionSq(e);
  if (sq === null) return;
  e.preventDefault();
  try { $('#board').setPointerCapture(e.pointerId); } catch (err) { /* synthetic events */ }
  if (state.press) {
    stopDragVisual(state.press);
    state.press = null;
  }
  const fen = currentPositionFen();
  const press = {
    fen, from: sq, startX: e.clientX, startY: e.clientY,
    lastX: e.clientX, lastY: e.clientY, moved: false,
    wasSelected: state.selectedSq === sq, movable: false, dragging: false, el: null,
    pointerId: e.pointerId,
  };
  state.press = press;
  try {
    const moves = await ensureLegal(fen);
    if (state.press !== press) return;
    if (currentPositionFen() !== fen) { state.press = null; return; }
    press.movable = movesFromSquare(moves, sq).length > 0;
    if (press.movable && press.moved) startDragVisual(press);
  } catch (err) {
    if (state.press === press) state.press = null;
    toast(err.message);
  }
}

function boardPointerMove(e) {
  const press = state.press;
  if (!press) return;
  press.lastX = e.clientX;
  press.lastY = e.clientY;
  if (!press.moved && Math.hypot(e.clientX - press.startX, e.clientY - press.startY) > 4) {
    press.moved = true;
  }
  if (press.moved && press.movable) {
    if (!press.dragging) startDragVisual(press);
    if (press.dragging) paintDragPosition(press);
  }
}

async function boardPointerUp(e) {
  const press = state.press;
  if (!press) return;
  if (e.pointerId !== undefined && press.pointerId !== undefined && e.pointerId !== press.pointerId) return;
  state.press = null;
  press.lastX = e.clientX;
  press.lastY = e.clientY;
  if (!press.moved && Math.hypot(e.clientX - press.startX, e.clientY - press.startY) > 4) {
    press.moved = true;
  }
  stopDragVisual(press);
  const target = positionSq(e);
  let moves = null;
  try {
    moves = await ensureLegal(press.fen);
  } catch (err) {
    toast(err.message);
  }
  if (state.press) return;
  if (!moves || currentPositionFen() !== press.fen) {
    highlight();
    return;
  }
  if (state.busy || state.variationBusy) { highlight(); return; }
  // The legal-move request can finish after the pointer is already released;
  // decide movability here too, not only in the pointerdown handler.
  press.movable = movesFromSquare(moves, press.from).length > 0;
  if (press.movable && target !== null && target !== press.from) {
    const options = movesToSquare(moves, press.from, target);
    if (options.length) { chooseAndPlay(press.fen, press.from, target, options); return; }
  }
  if (state.selectedSq !== null && target !== null) {
    const options = movesToSquare(moves, state.selectedSq, target);
    if (options.length) { chooseAndPlay(press.fen, state.selectedSq, target, options); return; }
  }
  if (press.movable) {
    state.selectedSq = (!press.moved && press.wasSelected) ? null : press.from;
  } else if (state.selectedSq !== null) {
    state.selectedSq = null;
  }
  highlight();
}

const PROMO_NAMES = { q: 'Queen', r: 'Rook', b: 'Bishop', n: 'Knight' };

function showPromotionPicker(fen, options, color) {
  const picker = $('#promotionPicker');
  state.pendingPromotion = { fen };
  picker.innerHTML = options.map((m) => {
    const p = (m.promotion || 'q').toLowerCase();
    const name = PROMO_NAMES[p] || 'Queen';
    return '<button type="button" class="promo-btn" data-uci="' + esc(m.uci) +
      '" title="' + name + '"><img alt="' + name + '" src="' +
      pieceUrl({ type: p, color: color }) + '"></button>';
  }).join('');
  picker.hidden = false;
}

function chooseAndPlay(fen, fromSq, toSq, options) {
  state.selectedSq = null;
  highlight();
  if (options.length > 1) {
    const piece = parseFen(fen)[fromSq];
    showPromotionPicker(fen, options, piece ? piece.color : 'w');
    return;
  }
  if (state.puzzle) { playPuzzleMove(fen, options[0]); return; }
  playVariationMove(fen, options[0].uci);
}

async function playVariationMove(fen, uci) {
  if (!state.report || state.variationBusy) return;
  if (currentPositionFen() !== fen) return;
  const depth = (state.report.engine && state.report.engine.depth) ||
    Number($('#depthSelect').value) || 18;
  const nodeCap = state.report.engine && Number(state.report.engine.nodeBudget);
  const body = { fen, uci, depth };
  if (Number.isFinite(nodeCap) && nodeCap > 0) body.nodes = nodeCap;
  const basePly = state.variation ? state.variation.basePly : state.ply;
  const baseFen = state.variation ? state.variation.baseFen : fen;
  const prevMoves = state.variation ? state.variation.moves.slice() : [];
  const seq = ++state.variationSeq;
  state.variationBusy = true;
  state.selectedSq = null;
  state.press = null;
  hidePromotionPicker();
  highlight();
  renderControls();
  try {
    const res = await api('/api/evaluate', body);
    if (seq !== state.variationSeq) return;
    state.variation = {
      basePly, baseFen,
      moves: prevMoves.concat([res]),
      fen: res.fenAfter,
    };
    state.variationBusy = false;
    state.step = null;
    const from = sqFromName(res.uci.slice(0, 2));
    const to = sqFromName(res.uci.slice(2, 4));
    renderPieces(res.fenAfter, from, to);
    playMoveSound(res);
    highlight();
    drawArrows();
    renderBadge();
    renderEval();
    renderCoach();
    renderControls();
  } catch (err) {
    if (seq !== state.variationSeq) return;
    state.variationBusy = false;
    state.selectedSq = null;
    highlight();
    renderCoach();
    renderControls();
    toast(err.message);
  }
}

function evalSentence(res) {
  const mate = res.mateWhiteAfter;
  if (mate !== null && mate !== undefined) {
    return 'Evaluation: mate in ' + Math.abs(mate) + ' for ' + (mate > 0 ? 'White' : 'Black') + '.';
  }
  const cp = Number(res.whiteCpAfter) || 0;
  const v = cp / 100;
  let standing = 'level';
  if (v >= 0.25) standing = 'White is better';
  else if (v <= -0.25) standing = 'Black is better';
  return 'Evaluation: ' + evalText(cp, null) + ' (' + standing + ').';
}

function variationClassReason(res) {
  const pawns = res.cpLoss ? (res.cpLoss / 100).toFixed(1) + ' pawns' : 'a little evaluation';
  switch (res.class) {
    case 'brilliant':
      return 'A real sacrifice: material is given up and the engine still rates this the best move on the board.';
    case 'great':
      return 'This is the move that mattered: everything else gives the advantage away.';
    case 'best':
      return 'The engine\u2019s top move \u2014 nothing else is stronger here.';
    case 'excellent':
      return 'Practically the best move; the evaluation barely moves.';
    case 'good':
      return 'A solid move. The engine had something slightly sharper.';
    case 'book':
      return 'Opening theory \u2014 a known line rather than a new idea.';
    case 'inaccuracy':
      return 'A small slip: it gives back part of the advantage, about ' + pawns + '.';
    case 'mistake':
      return 'This is where the position starts to go wrong \u2014 it costs about ' + pawns + '.';
    case 'miss':
      return 'There was a winning move, and this lets the win slip away.';
    case 'blunder':
      return 'This is the kind that loses material or the game, so the engine marks it a blunder.';
    default:
      return '';
  }
}

function variationLineHtml(line) {
  return '<div class="note-line">' + line.map((m, i) =>
    '<div class="note-row"><span class="note-num">' + (i + 1) + '.</span>' +
    '<span class="note-san">' + esc(m.san) + '</span>' +
    '<span class="note-why">' + esc(m.why || '') + '</span></div>').join('') + '</div>';
}

function variationNotesHtml(res) {
  let html = '';
  const reason = variationClassReason(res);
  if (reason) {
    html += '<div class="note-head">Why it\u2019s ' + esc(LABEL[res.class] || 'rated this') +
      '</div><div class="note-reason">' + esc(reason) + '</div>';
  }
  if (res.played && res.played.length) {
    html += '<div class="note-head subtle">What the move does</div>' + noteBullets(res.played);
  }
  if (!res.isBest && res.class !== 'book' && res.bestLine && res.bestLine.length) {
    html += '<div class="note-head subtle">Engine\u2019s top move: ' + esc(res.bestSan) +
      '</div>' + variationLineHtml(res.bestLine);
  }
  if (res.replyLine && res.replyLine.length) {
    html += '<div class="note-head subtle">Best play after ' + esc(res.san) +
      '</div>' + variationLineHtml(res.replyLine);
  }
  return html;
}

function renderVariationCoach() {
  const v = state.variation;
  const res = v && v.moves[v.moves.length - 1];
  if (!res) return;
  const actions = $('#coachActions');
  if (actions) actions.hidden = true;
  $('#coachCard').style.borderTopColor = CLASS_COLOR[res.class] || '';
  const label = LABEL[res.class] || 'Variation';
  const moveNo = res.num + (res.color === 'white' ? '.' : '...') + ' ' + res.san;
  $('#coachTitle').innerHTML = '<span class="text-' + res.class + '">' + esc(label) +
    '</span> &middot; Variation ' + esc(moveNo);
  const mover = res.color === 'white' ? 'White' : 'Black';
  const parts = [];
  if (res.class === 'book') parts.push('A book move from known opening theory.');
  else if (res.isBest) parts.push('The engine\u2019s top move in this position.');
  else if (res.bestSan) parts.push('The engine preferred ' + res.bestSan + '.');
  if (res.terminal === 'checkmate') parts.push('Checkmate \u2014 ' + mover + ' wins.');
  else if (res.terminal === 'stalemate') parts.push('Stalemate \u2014 the game is drawn.');
  else if (res.terminal === 'draw') parts.push('The position is a draw.');
  else {
    parts.push(evalSentence(res));
    if (res.replySan) parts.push('Best reply: ' + res.replySan + '.');
  }
  $('#coachText').textContent = parts.join(' ');
  const box = $('#coachDetail');
  box.innerHTML = variationNotesHtml(res);
  box.hidden = false;
  box.scrollTop = 0;
}

// ------------------------------------------------------------------ mistake puzzles

function clearPuzzleState() {
  state.puzzle = null;
  state.puzzles = [];
  state.puzzleIndex = 0;
  state.returnGameId = null;
  state.puzzleKind = 'mistake';
}

function puzzleTurnText(p) {
  return p.color === 'black' ? 'Black to move' : 'White to move';
}

function puzzleAcceptedUcis(p) {
  if (p && Array.isArray(p.accepted) && p.accepted.length) {
    return p.accepted.map((a) => String(a.uci || '').toLowerCase()).filter(Boolean);
  }
  return p && p.bestUci ? [String(p.bestUci).toLowerCase()] : [];
}

// Remember the result on the server so puzzles come back spaced out over time.
function savePuzzleResult(pz, solved) {
  if (!pz || !pz.item || !pz.item.id) return;
  if (pz.saved) return;
  pz.saved = true;
  api('/api/puzzles/result', { id: pz.item.id, solved: !!solved }).catch(() => {});
}

function renderPuzzleControls() {
  const bar = $('#puzzleBar');
  if (!bar) return;
  const pz = state.puzzle;
  if (!pz) { bar.hidden = true; return; }
  bar.hidden = false;
  const p = pz.item;
  const opening = p.kind === 'opening' || state.puzzleKind === 'opening';
  const tag = $('#puzzleTag');
  if (tag) tag.textContent = opening ? 'Opening' : 'Puzzle';
  let status;
  if (pz.solved) status = opening ? 'Book move! ' + p.bestSan : 'Correct! Best move: ' + p.bestSan;
  else if (pz.revealed) status = (opening ? 'Book move: ' : 'Best move: ') + p.bestSan;
  else if (pz.wrong) status = 'Not quite \u2014 try again';
  else status = (opening ? 'Opening drill ' : 'Puzzle ') + (pz.index + 1) + ' of ' + state.puzzles.length + ' \u00b7 ' + puzzleTurnText(p);
  $('#puzzleStatus').textContent = status;
  const answer = $('#puzzleAnswerBtn');
  answer.hidden = pz.solved || pz.revealed;
  answer.disabled = pz.solved || pz.revealed;
  $('#puzzleNextBtn').textContent = pz.index + 1 < state.puzzles.length ? 'Next' : 'Done';
}

function renderPuzzleCoach() {
  const pz = state.puzzle;
  if (!pz) return;
  const p = pz.item;
  const actions = $('#coachActions');
  if (actions) actions.hidden = true;
  const opening = p.kind === 'opening' || state.puzzleKind === 'opening';
  $('#coachCard').style.borderTopColor = opening ? '' : (CLASS_COLOR[p.class] || '');
  const side = p.color === 'black' ? 'Black' : 'White';
  const label = LABEL[p.class] || 'Mistake';
  const box = $('#coachDetail');
  if (pz.solved || pz.revealed) {
    if (opening) {
      $('#coachTitle').innerHTML = '<span class="text-good">Opening</span> &middot; ' + (pz.index + 1);
      let text = pz.solved
        ? '<b>' + esc(p.bestSan) + '</b> is a book move.'
        : 'The book move here is <b>' + esc(p.bestSan) + '</b>.';
      const others = (p.accepted || []).filter((a) =>
        String(a.uci || '').toLowerCase() !== String(p.bestUci || '').toLowerCase());
      if (others.length) {
        text += '<div class="accepted-list">Also fine: ' +
          others.slice(0, 4).map((a) => esc(a.san)).join(', ') + '</div>';
      }
      $('#coachText').innerHTML = text;
      box.innerHTML = '<div class="note-head subtle">Your opening</div><div class="note-reason">' +
        esc(p.openingShort || p.opening || '') + '</div>';
      box.hidden = false;
      box.scrollTop = 0;
      return;
    }
    $('#coachTitle').innerHTML = '<span class="text-' + p.class + '">' + esc(label) +
      '</span> &middot; puzzle ' + (pz.index + 1);
    let text = (pz.solved ? 'Correct! The best move is ' : 'The best move was ') +
      '<b>' + esc(p.bestSan) + '</b>. In your game you played ' + esc(p.san) + '.';
    if (p.coach) text += ' ' + esc(p.coach);
    $('#coachText').innerHTML = text;
    let html = '';
    if (p.pvSan && p.pvSan.length) {
      html += '<div class="note-head subtle">Engine line after ' + esc(p.bestSan) +
        '</div><div class="note-reason">' + esc(p.pvSan.join(' ')) + '</div>';
    }
    const from = [p.white, 'v', p.black].filter(Boolean).join(' ');
    html += '<div class="note-head subtle">From your game</div><div class="note-reason">' +
      esc(from) + (p.opening && p.opening !== 'Unknown opening' ? ' \u00b7 ' + esc(p.opening) : '') + '</div>';
    box.innerHTML = html;
    box.hidden = false;
    box.scrollTop = 0;
    return;
  }
  if (opening) {
    $('#coachTitle').textContent = 'opening drill ' + (pz.index + 1) + ' of ' + state.puzzles.length;
    let text = 'Find a book move for <b>' + side + '</b>' +
      (p.openingShort ? ' in the ' + esc(p.openingShort) : '') + '.';
    if (pz.wrong) {
      text = 'Not quite' + (pz.lastSan ? ' \u2014 ' + esc(pz.lastSan) + ' is not in your book' : '') +
        '. Try again, or show the answer.';
    }
    $('#coachText').innerHTML = text;
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  $('#coachTitle').textContent = 'puzzle ' + (pz.index + 1) + ' of ' + state.puzzles.length +
    ' \u00b7 ' + side.toLowerCase() + ' to move';
  let text = 'Find the best move for <b>' + side + '</b>.';
  if (pz.wrong) {
    text = 'Not quite' + (pz.lastSan ? ' \u2014 ' + esc(pz.lastSan) + ' is not the move' : '') +
      '. Try again, or show the answer.';
  }
  $('#coachText').innerHTML = text;
  box.hidden = true;
  box.innerHTML = '';
}

async function openPuzzles() {
  if (state.busy) { toast('Wait for the review to finish before practicing.'); return; }
  if (state.variation || state.variationBusy) exitVariation();
  if (state.puzzle) return;
  try {
    const data = await api('/api/puzzles');
    const puzzles = data.puzzles || [];
    if (!puzzles.length) {
      toast('No puzzles yet \u2014 analyze a game with a mistake, miss or blunder first.');
      return;
    }
    state.puzzleKind = 'mistake';
    state.puzzles = puzzles;
    state.returnGameId = state.game ? state.game.id : null;
    enterPuzzle(0);
    toast(puzzles.length + ' puzzle' + (puzzles.length === 1 ? '' : 's') + ' from your games', 'ok');
  } catch (err) {
    toast(err.message);
  }
}

function enterPuzzle(index) {
  const p = state.puzzles[index];
  if (!p) { exitPuzzle(); return; }
  cancelVariationState();
  state.puzzleIndex = index;
  state.puzzle = { item: p, index: index, solved: false, revealed: false, wrong: 0, wrongUci: '', lastSan: '' };
  state.game = null;
  state.moves = [];
  state.fens = [p.fen];
  state.report = null;
  state.oldAnalysis = false;
  state.ply = 0;
  state.flipped = p.color === 'black';
  state.step = null;
  state.lineFens = null;
  state.showBest = false;
  state.showDetail = false;
  state.selectedSq = null;
  state.legal = null;
  redraw();
  renderPlayers();
  renderReport();
  renderMoves();
  renderGraph();
  renderEval();
  drawArrows();
  renderBadge();
  renderCoach();
  renderControls();
  renderGames();
  const isOpening = p.kind === 'opening' || state.puzzleKind === 'opening';
  $('#plyIndicator').textContent = isOpening ? 'Opening drill' : 'Puzzle';
  announce(isOpening ? 'Opening drill ' + (index + 1) + ' of ' + state.puzzles.length
    : 'Puzzle ' + (index + 1) + ' of ' + state.puzzles.length + '. ' + puzzleTurnText(p));
  $('#firstBtn').disabled = true;
  $('#prevBtn').disabled = true;
  $('#nextBtn').disabled = true;
  $('#lastBtn').disabled = true;
}

function exitPuzzle() {
  if (!state.puzzle && !state.puzzles.length) return;
  const back = state.returnGameId;
  clearPuzzleState();
  state.selectedSq = null;
  state.legal = null;
  state.press = null;
  if (back && state.games.some((g) => g.id === back)) { selectGame(back); return; }
  if (state.games.length) { selectGame(state.games[0].id); return; }
  state.game = null;
  state.moves = [];
  state.fens = [];
  state.report = null;
  state.ply = 0;
  redraw();
  renderPlayers();
  renderReport();
  renderMoves();
  renderGraph();
  renderEval();
  renderBadge();
  renderCoach();
  renderControls();
  renderGames();
  $('#plyIndicator').innerHTML = '&nbsp;';
  $('#firstBtn').disabled = true;
  $('#prevBtn').disabled = true;
  $('#nextBtn').disabled = true;
  $('#lastBtn').disabled = true;
}

function playPuzzleMove(fen, option) {
  const pz = state.puzzle;
  if (!pz || pz.solved || pz.revealed) return;
  if (currentPositionFen() !== fen) return;
  const uci = String((option && option.uci) || '').toLowerCase();
  if (!uci) return;
  state.selectedSq = null;
  state.legal = null;
  hidePromotionPicker();
  if (puzzleAcceptedUcis(pz.item).indexOf(uci) >= 0) {
    pz.solved = true;
    pz.wrongUci = '';
    playMoveSound({ san: pz.item.bestSan || '' });
    savePuzzleResult(pz, true);
  } else {
    pz.wrong += 1;
    pz.wrongUci = uci;
    pz.lastSan = (option && option.san) || '';
    playSound('move');
  }
  highlight();
  drawArrows();
  renderBadge();
  renderCoach();
  renderControls();
  announce(pz.solved ? 'Correct. ' + (pz.item.bestSan || '') + ' is the answer.' : 'Not quite. Try again.');
}

function revealPuzzle() {
  const pz = state.puzzle;
  if (!pz || pz.solved || pz.revealed) return;
  pz.revealed = true;
  pz.wrongUci = '';
  savePuzzleResult(pz, false);
  highlight();
  drawArrows();
  renderCoach();
  renderControls();
  announce('The answer is ' + (pz.item.bestSan || '') + '.');
}

function nextPuzzle() {
  if (!state.puzzle) return;
  if (state.puzzleIndex + 1 >= state.puzzles.length) { exitPuzzle(); return; }
  enterPuzzle(state.puzzleIndex + 1);
}

// Practise one slip from the game on the board, then come back to the review.
function retryReviewedMove() {
  const r = state.report;
  const mv = r && r.moves ? r.moves[state.ply - 1] : null;
  if (!mv || !mv.bestUci || !mv.fenBefore) return;
  if (!['blunder', 'miss', 'mistake'].includes(mv.class)) return;
  if (state.busy) { toast('Wait for the review to finish before practicing.'); return; }
  if (state.puzzle) return;
  if (state.variation || state.variationBusy) exitVariation();
  const headers = r.headers || {};
  const item = {
    id: 'retry:' + (state.game ? state.game.id : '') + ':' + mv.ply,
    kind: 'retry', class: mv.class, color: mv.color, fen: mv.fenBefore,
    san: mv.san, bestUci: mv.bestUci, bestSan: mv.bestSan || '',
    pvSan: mv.pvSan || [], coach: mv.coach || '',
    opening: r.opening ? r.opening.name : '',
    white: headers.white || (mv.color === 'white' ? 'You' : 'Opponent'),
    black: headers.black || (mv.color === 'black' ? 'You' : 'Opponent'),
  };
  state.puzzleKind = 'mistake';
  state.puzzles = [item];
  state.returnGameId = state.game ? state.game.id : null;
  enterPuzzle(0);
}

// ------------------------------------------------------------- opening drills
function openingDrillHtml() {
  const data = state.openingDrills;
  if (!data || !data.openings || !data.openings.length) {
    return '<p class="muted">No openings to practise yet. Review at least two games that start with the same opening.</p>';
  }
  let html = '<p class="muted small">Drills come from the openings where you score lowest. Pick one opening.</p>';
  html += data.openings.map((o) => {
    const score = Math.round((Number(o.score) || 0) * 100);
    return '<button type="button" class="opening-row" data-opening="' + esc(o.name) + '">' +
      '<span class="opening-name">' + esc(o.name) + '</span>' +
      '<span class="muted small">' + o.games + ' game' + (o.games === 1 ? '' : 's') + ' \u00b7 ' +
      score + '% score \u00b7 ' + (o.color === 'black' ? 'Black' : 'White') + '</span></button>';
  }).join('');
  return html;
}

async function openOpenings() {
  if (state.busy) { toast('Wait for the review to finish before practicing.'); return; }
  if (state.variation || state.variationBusy) exitVariation();
  if (state.puzzle) { toast('Finish this practice first.'); return; }
  try {
    const data = await api('/api/practice/openings');
    state.openingDrills = data;
    $('#openingsBody').innerHTML = openingDrillHtml();
    $('#openingsModal').hidden = false;
  } catch (err) {
    toast(err.message);
  }
}

function startOpeningDrills(name) {
  if (state.puzzle) return;
  const data = state.openingDrills;
  const drills = ((data && data.drills) || []).filter((d) => d.openingShort === name);
  if (!drills.length) { toast('No drills for that opening yet.'); return; }
  $('#openingsModal').hidden = true;
  state.puzzleKind = 'opening';
  state.puzzles = drills;
  state.returnGameId = state.game ? state.game.id : null;
  enterPuzzle(0);
}

// ------------------------------------------------------------------ sound

// The wooden click and the harder capture are lichess's standard set; the
// check chime is theirs too, and the closing thump was built for this app.
// Castling knocks twice, because two pieces really do move.
const SOUND_FILES = {
  move: '/sounds/move.mp3',
  capture: '/sounds/capture.mp3',
  check: '/sounds/check.wav',
  checkmate: '/sounds/checkmate.wav',
};
const soundEls = {};

function playSound(name) {
  let el = soundEls[name];
  if (!el) {
    const src = SOUND_FILES[name];
    if (!src) return;
    el = new Audio(src);
    el.preload = 'auto';
    el.volume = 0.5;
    soundEls[name] = el;
  }
  try {
    el.currentTime = 0;
    const playing = el.play();
    // Blocked audio (no device, or before the first click) is not an error.
    if (playing && playing.catch) playing.catch(() => {});
  } catch (e) { /* a sound must never break navigation */ }
}

function playMoveSound(mv) {
  const san = (mv && mv.san) || '';
  if (!san) return;
  const mate = san.indexOf('#') >= 0;
  const check = san.indexOf('+') >= 0 && !mate;
  const castle = /^O-O/.test(san);
  const capture = san.indexOf('x') >= 0;
  playSound(capture ? 'capture' : 'move');
  if (castle) setTimeout(() => playSound('move'), 110);
  if (mate) setTimeout(() => playSound('checkmate'), 120);
  else if (check) setTimeout(() => playSound('check'), 90);
}

// ------------------------------------------------------------------ navigation

function goTo(ply, animate) {
  if (!state.fens.length) return;
  cancelVariationState();
  const max = state.fens.length - 1;
  const next = Math.max(0, Math.min(max, ply));
  const prev = state.ply;

  let from = null;
  let to = null;
  if (animate && next === prev + 1 && next > 0) {
    const mv = state.moves[next - 1];
    if (mv) {
      from = sqFromName(mv.uci.slice(0, 2));
      to = sqFromName(mv.uci.slice(2, 4));
    }
  }

  state.ply = next;
  state.step = null;
  renderPieces(state.fens[next], from, to);
  // Only a real step forward makes a sound; jumps around the game stay quiet.
  if (from !== null && from !== undefined) playMoveSound(state.moves[next - 1]);
  highlight();
  drawArrows();
  renderBadge();
  renderEval();
  renderGraph();
  renderCoach();

  $('#plyIndicator').textContent = next + ' / ' + max;
  $('#firstBtn').disabled = next === 0;
  $('#prevBtn').disabled = next === 0;
  $('#nextBtn').disabled = next === max;
  $('#lastBtn').disabled = next === max;

  document.querySelectorAll('.move-cell').forEach((cell) => {
    cell.classList.toggle('active', Number(cell.dataset.ply) === next);
  });
  const active = document.querySelector('.move-cell.active');
  if (active) active.scrollIntoView({ block: 'center' });
  renderControls();
}

function redraw() {
  renderSquares();
  $('#pieces').innerHTML = '';
  state.pieceEls.clear();
  if (state.fens.length) renderPieces(displayedFen() || state.fens[0]);
}

// ------------------------------------------------------------------ games

function filterValues() {
  return [
    ($('#filterResult') || {}).value || '',
    ($('#filterColor') || {}).value || '',
    ($('#filterTime') || {}).value || '',
    ($('#filterReviewed') || {}).value || '',
  ];
}

function gameQuery(limit, offset) {
  const params = new URLSearchParams();
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  if (state.site && state.site !== 'all') params.set('site', state.site);
  const q = state.query.trim();
  if (q) params.set('q', q);
  const f = filterValues();
  if (f[0]) params.set('result', f[0]);
  if (f[1]) params.set('color', f[1]);
  if (f[2]) params.set('time', f[2]);
  if (f[3]) params.set('reviewed', f[3]);
  return params.toString();
}

function resetGameFilters() {
  state.site = 'all';
  state.query = '';
  const search = $('#search');
  if (search) search.value = '';
  ['#filterResult', '#filterColor', '#filterTime', '#filterReviewed'].forEach((sel) => {
    const el = $(sel);
    if (el) el.value = '';
  });
  document.querySelectorAll('#siteTabs .tab').forEach((tab) => {
    tab.classList.toggle('active', tab.dataset.site === 'all');
  });
}

async function loadGames(append) {
  const list = $('#gameList');
  const loaded = state.games.filter((g) => !g.extra).length;
  const offset = append ? loaded : 0;
  const limit = append ? 100 : 200;
  try {
    const data = await api('/api/games?' + gameQuery(limit, offset));
    if (append) {
      const known = new Set(state.games.map((g) => g.id));
      state.games = state.games.concat((data.games || []).filter((g) => !known.has(g.id)));
    } else {
      state.games = data.games || [];
    }
    state.gamesTotal = data.total || 0;
    state.hasMore = !!data.hasMore;
    ensureGameListed();
    renderGames();
  } catch (err) {
    if (!append) list.innerHTML = '<div class="empty-state">' + esc(err.message) + '</div>';
    else toast(err.message);
  }
}

function renderGames() {
  const list = $('#gameList');
  const games = state.games;
  const total = Math.max(state.gamesTotal || 0, games.length);
  $('#gameCount').textContent = String(total);
  const loadMore = $('#loadMoreBtn');
  if (loadMore) loadMore.hidden = !state.hasMore;
  if (!games.length) {
    const filtered = state.site !== 'all' || state.query.trim() || filterValues().some((v) => !!v);
    list.innerHTML = '<div class="empty-state">' + (filtered
      ? 'No games match these filters.'
      : 'No games yet \u2014 add your username and sync, or import a PGN.') + '</div>';
    return;
  }

  list.innerHTML = games.map((g) => {
    const userWhite = g.user_color !== 'black';
    const res = (g.result || '').trim();
    let cls = '';
    let text = '\u2013';
    if (res === '1/2-1/2') { cls = 'draw'; text = '\u00bd'; }
    else if (res === '1-0' || res === '0-1') {
      const whiteWon = res === '1-0';
      const won = whiteWon === userWhite;
      cls = won ? 'win' : 'loss';
      text = won ? 'W' : 'L';
    }
    const opp = userWhite ? g.black : g.white;
    const oppElo = userWhite ? g.black_elo : g.white_elo;
    const when = g.played_at ? new Date(g.played_at * 1000).toLocaleDateString(undefined, {
      month: 'short', day: 'numeric',
    }) : '';
    const meta = [g.time_class && g.time_class !== 'unknown' ? g.time_class : '', when]
      .filter(Boolean).join(' \u00b7 ');
    const acc = g.analyzed
      ? '<span class="game-acc">' + ((userWhite ? g.acc_white : g.acc_black) || 0).toFixed(0) + '%</span>'
      : '<span class="game-acc none">\u2013</span>';

    return '<div class="game-card' + (state.game && state.game.id === g.id ? ' active' : '') +
      '" data-id="' + esc(g.id) + '">' +
      '<span class="result-badge ' + cls + '">' + text + '</span>' +
      '<div><div class="game-opp">' + esc(opp || '?') + (oppElo ? ' (' + oppElo + ')' : '') + '</div>' +
      '<div class="game-meta"><span class="site-dot ' + g.site + '"></span>' +
      esc(meta) + '</div></div>' + acc + '</div>';
  }).join('');
}

async function selectGame(id) {
  try {
    const g = await api('/api/game?id=' + encodeURIComponent(id));
    clearPuzzleState();
    cancelVariationState();
    state.game = g;
    state.moves = g.moves || [];
    state.fens = g.startFen ? [g.startFen].concat(state.moves.map((m) => m.fen)) : [];
    state.report = g.analysis || null;
    state.oldAnalysis = !!g.analysisOld;
    state.resumable = !!g.resumable;
    state.flipped = g.user_color === 'black';
    state.ply = 0;
    state.showBest = false;
    state.showDetail = false;
    state.step = null;
    $('#showBestBtn').textContent = 'Show best move';
    state.lineFens = null;
    redraw();
    renderPlayers();
    renderReport();
    renderMoves();
    renderGraph();
    goTo(0);
    renderGames();
  } catch (err) {
    toast(err.message);
  }
}

// ------------------------------------------------------------------ analysis

async function analyze() {
  if (state.puzzle) { toast('Exit the puzzle first to review a game.'); return; }
  if (!state.game || state.busy) return;
  if (state.variation || state.variationBusy) exitVariation();
  // The job belongs to this game even if the user selects another one while it
  // runs. Its report must never be shown on a different board.
  const gameId = state.game.id;
  const gameName = [state.game.white, state.game.black].filter(Boolean).join(' v ');
  state.busy = true;
  state.cancelling = false;
  renderControls();
  const depth = Number($('#depthSelect').value) || 18;
  const btn = $('#analyzeBtn');
  const cancelBtn = $('#cancelAnalyzeBtn');
  btn.disabled = true;
  btn.textContent = 'Analyzing\u2026';
  cancelBtn.hidden = false;
  cancelBtn.disabled = false;
  cancelBtn.textContent = 'Cancel';
  $('#depthSelect').disabled = true;
  $('#coachTitle').textContent = 'analysing\u2026';
  $('#progressWrap').hidden = false;
  $('#progressFill').style.width = '0%';
  $('#progressLabel').textContent = 'Starting engine\u2026';

  try {
    const { job } = await api('/api/analyze', { id: gameId, depth });
    const report = await pollJob(job);
    if (!state.game || state.game.id !== gameId) {
      // The selection moved on while the engine worked. The server saved the
      // review under the right game; refresh so its card shows that.
      await refreshGames();
      toast('Review for ' + (gameName || 'the game') + ' is ready', 'ok');
      return;
    }
    state.report = report;
    state.game.analysis = report;
    state.oldAnalysis = false;
    state.resumable = false;
    renderReport();
    renderPlayers();
    renderMoves();
    goTo(state.ply);
    toast('Analysis ready \u2014 ' + report.accuracy.white.toFixed(1) + '% white, ' +
      report.accuracy.black.toFixed(1) + '% black', 'ok');
    await refreshGames();
  } catch (err) {
    if (err.cancelled) {
      state.resumable = true;
      updateAnalyzeButton();
      toast('Review stopped. Use Resume review to continue later.');
    } else {
      toast(err.message);
    }
  } finally {
    state.busy = false;
    state.cancelling = false;
    cancelBtn.hidden = true;
    cancelBtn.disabled = false;
    renderControls();
    updateAnalyzeButton();
    $('#depthSelect').disabled = false;
    $('#progressWrap').hidden = true;
    if (state.pendingOpen) {
      const next = state.pendingOpen;
      state.pendingOpen = null;
      openExternalGame(next);
    }
  }
}

async function cancelAnalysis() {
  if (!state.busy || state.cancelling) return;
  state.cancelling = true;
  const btn = $('#cancelAnalyzeBtn');
  btn.disabled = true;
  btn.textContent = 'Stopping\u2026';
  try {
    await api('/api/cancel', {});
  } catch (err) {
    toast(err.message);
  }
}

async function pollJob(id) {
  const P = window.ChessProgress;
  let samples = [];
  let lastTotal = null;
  for (;;) {
    const j = await api('/api/job?id=' + encodeURIComponent(id));
    if (j.status === 'running') {
      const now = Date.now();
      const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
      $('#progressFill').style.width = pct + '%';
      $('#analyzeBtn').textContent = state.cancelling ? 'Stopping\u2026'
        : (j.total ? 'Analyzing ' + pct + '%' : 'Analyzing\u2026');
      if (j.total && j.done > 0) {
        if (j.total !== lastTotal) {
          samples = [];
          lastTotal = j.total;
        }
        samples.push({ t: now, done: j.done });
        if (samples.length > 4000) samples.shift();
      }
      // The server sends a note while it unpacks the engine on first use, so the
      // panel says what the wait is instead of looking stuck on "starting".
      $('#progressLabel').textContent = state.cancelling
        ? 'Stopping after the current positions\u2026'
        : P.progressLabel(j, P.estimateTimeLeft(samples, j.total, now));
      await sleep(280);
      continue;
    }
    if (j.status === 'cancelled') {
      const err = new Error('Review stopped.');
      err.cancelled = true;
      throw err;
    }
    if (j.status === 'error') throw new Error(j.error || 'Analysis failed.');
    return j.report;
  }
}

async function refreshGames() {
  try {
    const loaded = state.games.filter((g) => !g.extra).length;
    const limit = Math.max(200, Math.min(500, loaded));
    const data = await api('/api/games?' + gameQuery(limit, 0));
    state.games = data.games || [];
    state.gamesTotal = data.total || 0;
    state.hasMore = !!data.hasMore;
    ensureGameListed();
    renderGames();
  } catch (e) { /* ignore */ }
}

async function syncAll() {
  const sites = ['chesscom', 'lichess'].filter((s) => (state.settings[s] || '').trim());
  if (!sites.length) {
    openSettings();
    toast('Add a chess.com or lichess username first.');
    return;
  }
  const btn = $('#syncBtn');
  btn.disabled = true;
  try {
    let total = 0;
    for (const site of sites) {
      btn.textContent = 'Syncing ' + site + '\u2026';
      const res = await api('/api/sync', { site, max: 100 });
      total += res.added;
    }
    await refreshGames();
    toast('Synced ' + total + ' new game' + (total === 1 ? '' : 's'), 'ok');
    if (state.games.length && !state.game) selectGame(state.games[0].id);
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.innerHTML = '&#8635; Sync games';
  }
}

// ------------------------------------------------------------------ import, export, progress

async function exportPgn() {
  if (!state.game) return;
  try {
    const text = await apiText('/api/export?id=' + encodeURIComponent(state.game.id));
    const stem = [state.game.white || 'White', 'vs', state.game.black || 'Black']
      .join('-').replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[_-]+|[_-]+$/g, '').slice(0, 80) || 'game';
    const blob = new Blob([text], { type: 'application/x-chess-pgn' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = stem + '.pgn';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('Exported ' + stem + '.pgn', 'ok');
  } catch (err) {
    toast(err.message);
  }
}

function openImport() {
  pendingImportFiles = [];
  $('#importModal').hidden = false;
  $('#importText').value = '';
  $('#importFiles').value = '';
  $('#importFolder').value = '';
  $('#importProgress').hidden = true;
  $('#importProgress').textContent = '';
  $('#importDrop').classList.remove('over');
  $('#importText').focus();
}

function pgnFilesFrom(files) {
  return Array.from(files || []).filter((f) =>
    /\.pgn$/i.test(f.name || '') || f.type === 'application/x-chess-pgn');
}

function setImportFiles(files) {
  const list = pgnFilesFrom(files);
  pendingImportFiles = list;
  const label = $('#importProgress');
  if (!list.length) {
    label.hidden = true;
    label.textContent = '';
    return;
  }
  label.hidden = false;
  label.textContent = list.length + ' PGN file' + (list.length === 1 ? '' : 's') + ' ready: ' +
    list.slice(0, 3).map((f) => f.name).join(', ') + (list.length > 3 ? ' and more' : '');
}

async function doImport() {
  const btn = $('#doImport');
  const label = $('#importProgress');
  const text = $('#importText').value.trim();
  const files = pendingImportFiles.slice();
  if (!text && !files.length) {
    const picked = pgnFilesFrom($('#importFiles').files);
    if (picked.length) files.push(...picked);
  }
  if (!text && !files.length) { toast('Choose a PGN file or paste PGN text first.'); return; }
  btn.disabled = true;
  let added = 0, skipped = 0, lastId = null, filesDone = 0;
  const failed = [];
  try {
    if (files.length) {
      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        btn.textContent = 'Importing ' + (i + 1) + ' of ' + files.length + '\u2026';
        if (label) {
          label.hidden = false;
          label.textContent = 'Importing file ' + (i + 1) + ' of ' + files.length + ' \u2014 ' + file.name;
        }
        let content = '';
        try {
          content = (await file.text()).trim();
        } catch (err) {
          failed.push(file.name);
          continue;
        }
        if (!content) { skipped += 1; continue; }
        try {
          const res = await api('/api/import', { pgn: content });
          added += Number(res.added) || 0;
          skipped += Number(res.skipped) || 0;
          if (res.id) lastId = res.id;
          filesDone += 1;
        } catch (err) {
          failed.push(file.name + ' (' + err.message + ')');
        }
      }
      if (!filesDone && failed.length) { toast('Import failed: ' + failed[0]); return; }
    } else {
      btn.textContent = 'Importing\u2026';
      const res = await api('/api/import', { pgn: text });
      added = Number(res.added) || 0;
      skipped += Number(res.skipped) || 0;
      lastId = res.id || null;
    }
    $('#importModal').hidden = true;
    resetGameFilters();
    await refreshGames();
    if (lastId) await selectGame(lastId);
    ensureGameListed();
    renderGames();
    let msg;
    if (added === 0 && !failed.length) msg = 'No new games \u2014 they are already in your list';
    else msg = 'Imported ' + added + ' game' + (added === 1 ? '' : 's');
    if (files.length > 1) msg += ' from ' + filesDone + ' file' + (filesDone === 1 ? '' : 's');
    if (skipped) msg += ' \u00b7 ' + skipped + ' skipped';
    if (failed.length) {
      msg += ' \u00b7 ' + failed.length + ' file' + (failed.length === 1 ? '' : 's') + ' failed';
    }
    toast(msg, 'ok');
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Import game';
    if (label) { label.hidden = true; label.textContent = ''; }
    pendingImportFiles = [];
  }
}

function numText(value, digits) {
  return (Number(value) || 0).toFixed(digits);
}

function trendSvg(games) {
  const recent = games.slice(-30);
  if (!recent.length) return '';
  const w = 600;
  const h = 140;
  const pad = 12;
  const step = recent.length > 1 ? (w - pad * 2) / (recent.length - 1) : 0;
  const pts = recent.map((g, i) => {
    const x = recent.length > 1 ? pad + i * step : w / 2;
    const acc = Math.max(0, Math.min(100, Number(g.accuracy) || 0));
    const y = h - pad - (acc / 100) * (h - pad * 2);
    return [x, y];
  });
  let html = '<svg class="trend-svg" viewBox="0 0 ' + w + ' ' + h + '">';
  html += '<line x1="0" y1="' + (h / 2) + '" x2="' + w + '" y2="' + (h / 2) +
    '" stroke="#c9c7c1" stroke-width="1" stroke-dasharray="4 5"/>';
  if (pts.length > 1) {
    html += '<polyline fill="none" stroke="#81b64c" stroke-width="2" points="' +
      pts.map((p) => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ') + '"/>';
  }
  recent.forEach((g, i) => {
    const color = g.result === 'win' ? '#6fa03e' : (g.result === 'loss' ? '#dd3b26' : '#9d978b');
    const tip = (g.opponent || '?') + ' \u00b7 ' + numText(g.accuracy, 1) + '% \u00b7 ' + g.result;
    html += '<circle cx="' + pts[i][0].toFixed(1) + '" cy="' + pts[i][1].toFixed(1) +
      '" r="3.6" fill="' + color + '"><title>' + esc(tip) + '</title></circle>';
  });
  html += '</svg>';
  return html;
}

function progressHtml(data) {
  const s = data.summary || {};
  if (!(Number(s.reviews) > 0)) {
    const filters = data.filters || {};
    if ((filters.site && filters.site !== 'all') || Number(filters.last) > 0) {
      return '<div class="empty-state">No reviews match these filters.</div>';
    }
    return '<div class="empty-state">Review a game to see your progress here. Accuracy trends, ' +
      'results and openings appear after your first review.</div>';
  }
  if (!(Number(s.matching) > 0)) {
    return '<div class="empty-state">No reviews match these filters.</div>';
  }
  const recent = data.games || [];
  let html = '';
  if (s.older) {
    html += '<p class="muted small older-note">Showing ' + s.matching + ' of ' + s.reviews +
      ' reviews that match these filters.</p>';
  }
  html += '<div class="stat-grid">';
  html += '<div class="stat"><span class="stat-label">Reviews</span><span class="stat-value">' + s.matching + '</span></div>';
  html += '<div class="stat"><span class="stat-label">Average accuracy</span><span class="stat-value">' + numText(s.accuracy, 1) + '<small>%</small></span></div>';
  html += '<div class="stat"><span class="stat-label">Blunders + misses</span><span class="stat-value">' + numText(s.blunder_rate, 1) + '<small> per 100 moves</small></span></div>';
  html += '<div class="stat"><span class="stat-label">Average loss</span><span class="stat-value">' + Math.round(Number(s.acpl) || 0) + '<small> cp</small></span></div>';
  html += '</div>';
  const cmp = data.compare;
  if (cmp && cmp.last && cmp.last.games) {
    const cur = cmp.last;
    const prev = cmp.prev || {};
    let text = 'Last ' + cur.games + ' review' + (cur.games === 1 ? '' : 's') + ': ' +
      numText(cur.accuracy, 1) + '% accuracy, ' + numText(cur.blunder_rate, 1) +
      ' blunders + misses per 100 moves';
    if (prev.games) {
      text += '. The ' + prev.games + ' before that: ' + numText(prev.accuracy, 1) +
        '% accuracy and ' + numText(prev.blunder_rate, 1) + '.';
    } else {
      text += '. Review more games to compare with earlier form.';
    }
    html += '<div class="progress-section compare-box"><div class="summary-head">Recent form</div><p>' +
      esc(text) + '</p></div>';
  }
  html += '<div class="progress-section"><div class="summary-head">Accuracy trend ' +
    '<span class="muted small">(last ' + Math.min(30, recent.length) + ' reviews)</span></div>' +
    trendSvg(recent) + '</div>';

  const colors = data.byColor || {};
  const colorRows = ['white', 'black'].filter((c) => colors[c]).map((c) =>
    '<tr><td class="cap">' + c + '</td><td>' + colors[c].games + '</td><td>' +
    colors[c].wins + ' / ' + colors[c].draws + ' / ' + colors[c].losses + '</td><td>' +
    numText(colors[c].score, 0) + '%</td></tr>').join('');
  if (colorRows) {
    html += '<div class="progress-section"><div class="summary-head">Results by colour</div>' +
      '<table class="progress-table"><tr><th>Colour</th><th>Games</th><th>W / D / L</th><th>Score</th></tr>' +
      colorRows + '</table></div>';
  }

  const times = data.byTime || {};
  const timeRows = Object.keys(times).map((k) =>
    '<tr><td class="cap">' + esc(k) + '</td><td>' + times[k].games + '</td><td>' +
    times[k].wins + ' / ' + times[k].draws + ' / ' + times[k].losses + '</td><td>' +
    numText(times[k].score, 0) + '%</td></tr>').join('');
  if (timeRows) {
    html += '<div class="progress-section"><div class="summary-head">Results by time control</div>' +
      '<table class="progress-table"><tr><th>Time control</th><th>Games</th><th>W / D / L</th><th>Score</th></tr>' +
      timeRows + '</table></div>';
  }

  const openings = data.openings || [];
  const openDetail = state.openingDetail;
  html += '<div class="progress-section"><div class="summary-head">Openings where you score worst</div>';
  if (openings.length) {
    html += '<table class="progress-table"><tr><th>Opening</th><th>Games</th><th>Score</th><th>Avg accuracy</th></tr>' +
      openings.map((o) => {
        const open = !!(openDetail && openDetail.name === o.name);
        let row = '<tr class="opening-tr' + (open ? ' open' : '') + '"><td><button type="button" class="link-btn" data-opening="' +
          esc(o.name) + '">' + esc(o.name) + '</button></td><td>' + o.games + '</td><td>' +
          numText(o.score, 0) + '%</td><td>' + numText(o.accuracy, 1) + '%</td></tr>';
        if (open) {
          const list = (o.games_list || []).map((g) =>
            '<button type="button" class="link-btn game-link" data-game-id="' + esc(g.id) + '">' +
            esc(g.opponent || '?') + ' \u00b7 ' + esc(g.result || '') + ' \u00b7 ' + esc(g.date || '') +
            ' \u00b7 ' + numText(g.accuracy, 1) + '%</button>').join('');
          row += '<tr class="opening-detail-row"><td colspan="4"><div class="opening-detail" id="openingDetail">' +
            '<div class="muted small">' + o.games + ' reviewed game' + (o.games === 1 ? '' : 's') +
            ' in ' + esc(o.name) + '. Click a game to open its review:</div>' + list + '</div></td></tr>';
        }
        return row;
      }).join('') + '</table>';
  } else {
    html += '<p class="muted small">Review at least two games in the same opening to see this.</p>';
  }
  html += '</div>';
  return html;
}

async function loadProgress() {
  const body = $('#progressBody');
  body.innerHTML = '<div class="empty-state">Loading\u2026</div>';
  const games = $('#progressRange') ? $('#progressRange').value : '0';
  const site = $('#progressSite') ? $('#progressSite').value : 'all';
  try {
    const data = await api('/api/stats?games=' + encodeURIComponent(games) +
      '&site=' + encodeURIComponent(site));
    state.progressData = data;
    body.innerHTML = progressHtml(data);
  } catch (err) {
    body.innerHTML = '<div class="empty-state">' + esc(err.message) + '</div>';
  }
}

function openProgress() {
  state.openingDetail = null;
  const modal = $('#progressModal');
  modal.hidden = false;
  loadProgress();
}

// ------------------------------------------------------------------ background queue

function queueText(q) {
  if (!q) return '';
  let text;
  if (q.running) text = 'Reviewing ' + Math.min(q.done + 1, Math.max(q.total, 1)) + ' of ' + q.total;
  else if (q.paused && q.remaining) text = 'Paused after ' + q.done + ' of ' + q.total;
  else text = 'Finished ' + q.done + ' of ' + q.total + ' review' + (q.total === 1 ? '' : 's');
  if (q.lastStatus === 'error' && q.error) text += ' \u00b7 ' + q.error;
  return text;
}

function updateQueueUi(q) {
  if (!q) return;
  state.queue = q;
  const box = $('#queueStatus');
  const active = !!(q.running || (q.paused && q.remaining));
  if (box) box.hidden = !active;
  const text = $('#queueText');
  if (text) text.textContent = queueText(q);
  const pause = $('#queuePauseBtn');
  if (pause) pause.textContent = q.paused ? 'Resume' : 'Pause';
  const queueBtn = $('#queueBtn');
  if (queueBtn) {
    queueBtn.disabled = !!q.running;
    queueBtn.textContent = q.unreviewed ? 'Review unreviewed (' + q.unreviewed + ')' : 'Review unreviewed';
  }
  const oldBtn = $('#queueOldBtn');
  if (oldBtn) {
    oldBtn.hidden = !q.old;
    oldBtn.disabled = !!q.running;
    oldBtn.textContent = 'Refresh old reviews (' + (q.old || 0) + ')';
  }
}

async function startQueue(mode) {
  try {
    const q = await api('/api/queue/start', { mode: mode || 'unreviewed' });
    if (q.started === false && !q.total) {
      toast(mode === 'old' ? 'No old reviews to refresh.' : 'No unreviewed games left.', 'ok');
    } else if (mode === 'old' && q.started !== false) {
      toast('Refreshing ' + q.total + ' old review' + (q.total === 1 ? '' : 's') + ' in the background', 'ok');
    } else if (q.started !== false) {
      toast('Reviewing ' + q.total + ' game' + (q.total === 1 ? '' : 's') + ' in the background', 'ok');
    }
    updateQueueUi(q);
  } catch (err) {
    toast(err.message);
    try { updateQueueUi(await api('/api/queue/status')); } catch (e) { /* ignore */ }
  }
}

async function setQueuePaused(paused) {
  try {
    updateQueueUi(await api('/api/queue/pause', { paused: !!paused }));
  } catch (err) { toast(err.message); }
}

async function stopQueue() {
  try {
    updateQueueUi(await api('/api/queue/stop', {}));
    toast('Review queue stopped');
  } catch (err) { toast(err.message); }
}

// Called on every heartbeat. When a game finishes, reload the list and the
// open review so the new report appears without a click.
function onQueueUpdate(q) {
  if (!q) return;
  updateQueueUi(q);
  if (typeof q.seq !== 'number') return;
  if (state.queueSeq === null) { state.queueSeq = q.seq; return; }
  if (q.seq === state.queueSeq) return;
  state.queueSeq = q.seq;
  if (q.last && (q.lastStatus === 'done' || q.lastStatus === 'error')) {
    if (state.busy) return;
    refreshGames().then(() => {
      if (state.game && state.game.id === q.last && !state.puzzle) return selectGame(q.last);
      return null;
    }).catch(() => {});
  } else if (!q.running) {
    refreshGames().catch(() => {});
  }
}

// ------------------------------------------------------------------ backup, restore, cleanup

async function backupData() {
  const btn = $('#backupBtn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch('/api/backup', { headers: authHeaders() });
    if (!res.ok) {
      let msg = 'Backup failed.';
      try { msg = (await res.json()).error || msg; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const m = /filename="?([^";]+)"?/i.exec(disp);
    const name = m ? m[1] : 'ChessReview-backup.zip';
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('Backup saved: ' + name, 'ok');
  } catch (err) {
    toast(err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function restoreBackup(file) {
  if (!file) return;
  const ok = window.confirm('Restore from this backup? Your current games, reviews and settings will be replaced.');
  if (!ok) return;
  try {
    const res = await fetch('/api/restore', {
      method: 'POST',
      headers: Object.assign(authHeaders(), { 'Content-Type': 'application/zip' }),
      body: file,
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* ignore */ }
    if (!res.ok) throw new Error(data.error || 'Restore failed.');
    const boot = await api('/api/bootstrap');
    state.settings = boot.settings;
    fillPieceSets(boot.pieceSets);
    applyTheme(boot.settings.theme);
    applyLook();
    state.games = boot.games || [];
    state.gamesTotal = typeof boot.gamesTotal === 'number' ? boot.gamesTotal : state.games.length;
    state.hasMore = state.games.length < state.gamesTotal;
    if (typeof boot.syncSeq === 'number') state.syncSeq = boot.syncSeq;
    if (typeof boot.openSeq === 'number') state.openSeq = boot.openSeq;
    state.queueSeq = boot.queue && typeof boot.queue.seq === 'number' ? boot.queue.seq : null;
    updateQueueUi(boot.queue);
    state.game = null;
    state.report = null;
    state.oldAnalysis = false;
    state.moves = [];
    state.fens = [];
    renderGames();
    if (state.games.length) await selectGame(state.games[0].id);
    else {
      redraw(); renderPlayers(); renderReport(); renderMoves(); renderGraph();
      renderEval(); renderCoach(); renderControls();
    }
    toast('Backup restored \u2014 ' + data.games + ' game' + (data.games === 1 ? '' : 's'), 'ok');
  } catch (err) {
    toast(err.message);
  } finally {
    const input = $('#restoreFile');
    if (input) input.value = '';
  }
}

async function cleanupData() {
  const ok = window.confirm('Remove cached progress, puzzle memory and unused saved data? Your games and reviews stay.');
  if (!ok) return;
  try {
    const res = await api('/api/cleanup', {});
    toast('Cleaned up ' + (res.removed || 0) + ' unused item' + (res.removed === 1 ? '' : 's'), 'ok');
  } catch (err) {
    toast(err.message);
  }
}

// ------------------------------------------------------------------ accessibility helpers

let announceTimer = null;
function announce(text) {
  const el = $('#srStatus');
  if (!el) return;
  clearTimeout(announceTimer);
  announceTimer = setTimeout(() => { el.textContent = text; }, 30);
}

function boardCanMove() {
  if (state.puzzle) return !(state.puzzle.solved || state.puzzle.revealed) && !state.busy;
  return !!state.report && !state.variation && !state.variationBusy && !state.busy;
}

function paintKbCursor() {
  const cur = $('#kbCursor');
  if (!cur) return;
  if (state.kbSq === null) { cur.hidden = true; return; }
  const pos = sqToDisplay(state.kbSq);
  cur.hidden = false;
  cur.style.left = (pos.col * 12.5) + '%';
  cur.style.top = (pos.row * 12.5) + '%';
}

async function activateSquareByKeyboard(sq) {
  const puzzleOpen = state.puzzle && !state.puzzle.solved && !state.puzzle.revealed;
  if (!state.report && !puzzleOpen) {
    if (state.puzzle) return;
    if (state.game) toast('Analyze this game first, then you can try another move.');
    return;
  }
  if (state.busy || state.variationBusy) return;
  if (state.puzzle && state.puzzle.wrongUci) {
    state.puzzle.wrongUci = '';
    highlight();
    drawArrows();
  }
  if (state.step !== null && typeof clearStepForInteraction === 'function') clearStepForInteraction();
  const fen = currentPositionFen();
  let moves;
  try { moves = await ensureLegal(fen); } catch (err) { toast(err.message); return; }
  if (currentPositionFen() !== fen || state.busy || state.variationBusy) return;
  if (state.selectedSq !== null) {
    const options = movesToSquare(moves, state.selectedSq, sq);
    if (options.length) { chooseAndPlay(fen, state.selectedSq, sq, options); return; }
  }
  if (movesFromSquare(moves, sq).length > 0) {
    state.selectedSq = state.selectedSq === sq ? null : sq;
    paintSelection();
    drawArrows();
    if (state.selectedSq !== null) announce(sqName(sq) + ' selected');
  } else {
    state.selectedSq = null;
    paintSelection();
    drawArrows();
  }
}

function boardKeydown(e) {
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  const canMove = boardCanMove();
  if (e.key === 'Escape') {
    if (state.selectedSq !== null || state.kbSq !== null) {
      state.selectedSq = null;
      paintSelection();
      drawArrows();
      e.preventDefault();
      e.stopPropagation();
    }
    return;
  }
  if (!canMove) return;
  if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].indexOf(e.key) >= 0) {
    e.preventDefault();
    e.stopPropagation();
    if (state.kbSq === null) state.kbSq = 52;
    const pos = sqToDisplay(state.kbSq);
    let col = pos.col;
    let row = pos.row;
    if (e.key === 'ArrowLeft') col -= 1;
    else if (e.key === 'ArrowRight') col += 1;
    else if (e.key === 'ArrowUp') row -= 1;
    else row += 1;
    col = Math.max(0, Math.min(7, col));
    row = Math.max(0, Math.min(7, row));
    state.kbSq = displayToSq(col, row);
    paintKbCursor();
    announce(sqName(state.kbSq));
    return;
  }
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    e.stopPropagation();
    if (state.kbSq === null) state.kbSq = 52;
    paintKbCursor();
    activateSquareByKeyboard(state.kbSq);
  }
}

// ------------------------------------------------------------------ settings

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === 'dark' ? 'dark' : 'light';
}

// Board colours, piece set and page backdrop, applied as root attributes so the
// CSS blocks (and the piece URLs) pick them up.
function applyLook() {
  const s = state.settings || {};
  const root = document.documentElement;
  root.dataset.board = s.boardTheme || 'green';
  root.dataset.bg = s.bg && s.bg !== 'default' ? s.bg : '';
}

function repaintPieces() {
  const layer = $('#pieces');
  layer.innerHTML = '';
  state.pieceEls.clear();
  renderPieces(displayedFen());
}

// The server discovers every bundled set, so a folder of twelve SVGs appears in
// this list without another line of code here. Three favourites lead, the
// original set sits last.
const SET_LABELS = {
  chessnut: 'Chessnut (chess.com style)',
  cburnett: 'Cburnett (lichess classic)',
  merida: 'Merida',
  classic: 'Classic (original)',
  'kiwen-suwi': 'Kiwen Suwi',
  'minimal-warmth': 'Minimal Warmth',
  'shahi-ivory-brown': 'Shahi Ivory Brown',
  icpieces: 'IC Pieces',
  mpchess: 'MP Chess',
  xkcd: 'xkcd',
};

function setLabel(name) {
  if (SET_LABELS[name]) return SET_LABELS[name];
  return name.split('-').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

function fillPieceSets(names) {
  const sel = $('#setPieces');
  if (!sel) return;
  const lead = ['chessnut', 'cburnett', 'merida'];
  const tail = ['classic'];
  const list = (names && names.length ? names.slice() : ['chessnut', 'classic'])
    .sort((a, b) => setLabel(a).localeCompare(setLabel(b)));
  const order = lead.filter((n) => list.indexOf(n) >= 0)
    .concat(list.filter((n) => lead.indexOf(n) < 0 && tail.indexOf(n) < 0))
    .concat(tail.filter((n) => list.indexOf(n) >= 0));
  sel.innerHTML = order.map((n) =>
    '<option value="' + esc(n) + '">' + esc(setLabel(n)) + '</option>').join('');
}

function paintChesscomLink(link) {
  const el = $('#chesscomLinkStatus');
  if (!el) return;
  const on = !!(link && link.enabled && link.registered);
  const enabled = !!(link && link.enabled);
  if (!on && link && link.error) {
    el.textContent = link.error;
    el.style.color = '';
    return;
  }
  el.textContent = on
    ? 'Windows link: on \u2014 chess.com can open ChessReview.'
    : (enabled
      ? 'Windows link: the setting is on but Windows has not registered it \u2014 click \u201cSet up the chess.com button\u201d above to repair it.'
      : 'Windows link: off \u2014 click \u201cSet up the chess.com button\u201d above.');
  el.style.color = on ? '#6fa03e' : '';
}

function openSettings() {
  $('#setChesscom').value = state.settings.chesscom || '';
  $('#setChesscomOpen').checked = !!state.settings.chesscomOpen;
  paintChesscomLink(state.settings.chesscomLink);
  $('#setLichess').value = state.settings.lichess || '';
  $('#setDepth').value = String(state.settings.depth || 18);
  $('#setPerformance').value = state.settings.performance || 'balanced';
  $('#setTheme').value = state.settings.theme === 'dark' ? 'dark' : 'light';
  $('#setBoard').value = state.settings.boardTheme || 'green';
  $('#setPieces').value = state.settings.pieceSet || 'chessnut';
  $('#setBg').value = state.settings.bg || 'default';
  $('#setEngine').value = state.settings.enginePath || '';
  $('#settingsEngineInfo').textContent = engineInfoText(state.engineInfo);
  $('#settingsModal').hidden = false;
}

function engineInfoText(info) {
  if (!info) return '';
  return info.found ? 'Stockfish found: ' + info.path : 'Stockfish not found \u2014 set a path below.';
}

function setEngineChip(info) {
  state.engineInfo = info;
  const chip = $('#engineChip');
  if (!info || !info.found) {
    chip.textContent = 'no engine';
    chip.className = 'chip bad';
    return;
  }
  const name = (info.path || '').split(/[\\/]/).pop() || 'engine';
  chip.textContent = name.replace(/\.exe$/i, '');
  chip.className = 'chip ok';
  chip.title = info.path;
}

function collectSettings() {
  return {
    chesscom: $('#setChesscom').value,
    lichess: $('#setLichess').value,
    depth: Number($('#setDepth').value),
    performance: $('#setPerformance').value,
    theme: $('#setTheme').value,
    boardTheme: $('#setBoard').value,
    pieceSet: $('#setPieces').value,
    bg: $('#setBg').value,
    enginePath: $('#setEngine').value,
    chesscomOpen: $('#setChesscomOpen').checked,
  };
}

function applySavedSettings(res) {
  state.settings = res.settings;
  if (res.link) state.settings.chesscomLink = res.link;
  paintChesscomLink(state.settings.chesscomLink);
  applyTheme(res.settings.theme);
  applyLook();
  repaintPieces();
  setEngineChip(res.engine);
}

async function saveSettings() {
  try {
    const res = await api('/api/settings', collectSettings());
    applySavedSettings(res);
    $('#settingsModal').hidden = true;
    if (res.link && res.link.error) toast(res.link.error);
    else if (res.link && res.link.enabled && res.link.registered)
      toast('Saved \u2014 Windows link is on', 'ok');
    else toast('Saved', 'ok');
  } catch (err) {
    toast(err.message);
  }
}

// ------------------------------------------------------------------ wiring

function wire() {
  $('#siteTabs').addEventListener('click', (e) => {
    const btn = e.target.closest('.tab');
    if (!btn) return;
    document.querySelectorAll('.tab').forEach((t) => t.classList.remove('active'));
    btn.classList.add('active');
    state.site = btn.dataset.site;
    loadGames(false);
  });

  let searchTimer = null;
  $('#search').addEventListener('input', (e) => {
    state.query = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadGames(false), 250);
  });

  ['#filterResult', '#filterColor', '#filterTime', '#filterReviewed'].forEach((sel) => {
    const el = $(sel);
    if (el) el.addEventListener('change', () => loadGames(false));
  });
  $('#loadMoreBtn').addEventListener('click', () => loadGames(true));

  $('#gameList').addEventListener('click', (e) => {
    const card = e.target.closest('.game-card');
    if (card) selectGame(card.dataset.id);
  });

  $('#keyMoments').addEventListener('click', (e) => {
    const row = e.target.closest('[data-ply]');
    if (row) goTo(Number(row.dataset.ply), true);
  });

  $('#moveList').addEventListener('click', (e) => {
    const cell = e.target.closest('.move-cell');
    if (!cell || !cell.dataset.ply) return;
    const ply = Number(cell.dataset.ply);
    // Clicking the next move in the list glides the piece like the arrow keys do.
    goTo(ply, ply === state.ply + 1);
  });

  $('#evalGraph').addEventListener('click', (e) => {
    if (!state.report) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = (e.clientX - rect.left) / rect.width;
    const max = state.report.graph.length - 1;
    goTo(Math.round(ratio * max));
  });

  $('#firstBtn').addEventListener('click', () => goTo(0));
  $('#prevBtn').addEventListener('click', () => goTo(state.ply - 1));
  $('#nextBtn').addEventListener('click', () => goTo(state.ply + 1, true));
  $('#lastBtn').addEventListener('click', () => goTo(state.fens.length - 1));
  $('#flipBtn').addEventListener('click', () => {
    state.flipped = !state.flipped;
    redraw();
    renderPlayers();
    goTo(state.ply);
  });

  $('#undoVariationBtn').addEventListener('click', undoVariationMove);
  $('#exitVariationBtn').addEventListener('click', exitVariation);
  $('#promotionPicker').addEventListener('click', (e) => {
    const pending = state.pendingPromotion;
    if (!pending) return;
    const btn = e.target.closest('.promo-btn');
    if (!btn) {
      hidePromotionPicker();
      state.selectedSq = null;
      highlight();
      return;
    }
    const uci = btn.dataset.uci;
    hidePromotionPicker();
    if (state.puzzle) playPuzzleMove(pending.fen, { uci: uci, san: '' });
    else playVariationMove(pending.fen, uci);
  });
  const board = $('#board');
  board.addEventListener('focus', () => {
    if (state.kbSq === null) state.kbSq = 52;
    board.classList.add('kb-focus');
    paintKbCursor();
  });
  board.addEventListener('blur', () => {
    state.kbSq = null;
    board.classList.remove('kb-focus');
    const cur = $('#kbCursor');
    if (cur) cur.hidden = true;
  });
  board.addEventListener('keydown', boardKeydown);
  board.addEventListener('pointerdown', beginBoardPress);
  window.addEventListener('pointermove', boardPointerMove);
  window.addEventListener('pointerup', boardPointerUp);
  window.addEventListener('pointercancel', () => {
    if (!state.press) return;
    stopDragVisual(state.press);
    state.press = null;
    highlight();
  });

  $('#analyzeBtn').addEventListener('click', analyze);
  $('#cancelAnalyzeBtn').addEventListener('click', cancelAnalysis);
  $('#exportPgnBtn').addEventListener('click', exportPgn);
  $('#syncBtn').addEventListener('click', syncAll);

  $('#importBtn').addEventListener('click', openImport);
  $('#closeImport').addEventListener('click', () => { $('#importModal').hidden = true; });
  $('#cancelImport').addEventListener('click', () => { $('#importModal').hidden = true; });
  $('#doImport').addEventListener('click', doImport);
  $('#importFiles').addEventListener('change', (e) => setImportFiles(e.target.files));
  $('#importFolderBtn').addEventListener('click', () => $('#importFolder').click());
  $('#importFolder').addEventListener('change', (e) => setImportFiles(e.target.files));
  const drop = $('#importDrop');
  ['dragenter', 'dragover'].forEach((name) => drop.addEventListener(name, (e) => {
    e.preventDefault();
    drop.classList.add('over');
  }));
  ['dragleave', 'drop'].forEach((name) => drop.addEventListener(name, (e) => {
    e.preventDefault();
    drop.classList.remove('over');
  }));
  drop.addEventListener('drop', (e) => {
    const files = e.dataTransfer ? e.dataTransfer.files : null;
    if (files && files.length) setImportFiles(files);
  });
  drop.addEventListener('click', () => $('#importFiles').click());
  $('#puzzlesBtn').addEventListener('click', openPuzzles);
  $('#openingsBtn').addEventListener('click', openOpenings);
  $('#closeOpenings').addEventListener('click', () => { $('#openingsModal').hidden = true; });
  $('#openingsModal').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) $('#openingsModal').hidden = true;
  });
  $('#openingsBody').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-opening]');
    if (btn) startOpeningDrills(btn.dataset.opening);
  });
  $('#puzzleAnswerBtn').addEventListener('click', revealPuzzle);
  $('#puzzleNextBtn').addEventListener('click', nextPuzzle);
  $('#puzzleExitBtn').addEventListener('click', exitPuzzle);
  $('#retryBtn').addEventListener('click', retryReviewedMove);
  $('#refreshOldBtn').addEventListener('click', () => startQueue('old'));
  $('#queueBtn').addEventListener('click', () => startQueue('unreviewed'));
  $('#queueOldBtn').addEventListener('click', () => startQueue('old'));
  $('#queuePauseBtn').addEventListener('click', () => {
    setQueuePaused(!(state.queue && state.queue.paused));
  });
  $('#queueStopBtn').addEventListener('click', stopQueue);
  $('#progressBtn').addEventListener('click', openProgress);
  $('#closeProgress').addEventListener('click', () => { $('#progressModal').hidden = true; });
  $('#progressRange').addEventListener('change', () => { state.openingDetail = null; loadProgress(); });
  $('#progressSite').addEventListener('change', () => { state.openingDetail = null; loadProgress(); });
  $('#progressBody').addEventListener('click', async (e) => {
    const openBtn = e.target.closest('[data-opening]');
    if (openBtn) {
      const name = openBtn.dataset.opening;
      const list = (state.progressData && state.progressData.openings) || [];
      const item = list.find((o) => o.name === name);
      if (!item) return;
      state.openingDetail = state.openingDetail && state.openingDetail.name === name ? null : item;
      $('#progressBody').innerHTML = progressHtml(state.progressData);
      return;
    }
    const gameBtn = e.target.closest('[data-game-id]');
    if (gameBtn) {
      $('#progressModal').hidden = true;
      await selectGame(gameBtn.dataset.gameId);
      ensureGameListed();
      renderGames();
    }
  });
  $('#backupBtn').addEventListener('click', backupData);
  $('#restoreBtn').addEventListener('click', () => $('#restoreFile').click());
  $('#restoreFile').addEventListener('change', (e) => {
    restoreBackup(e.target.files && e.target.files[0]);
  });
  $('#cleanupBtn').addEventListener('click', cleanupData);

  $('#showBestBtn').addEventListener('click', async () => {
    if (!state.report) { toast('Analyze the game first.'); return; }
    state.showBest = !state.showBest;
    const mv = state.ply > 0 ? state.report.moves[state.ply - 1] : null;
    const line = lineOf(mv);
    // Either order reaches the walkthrough: if the explanation is already open,
    // turning on the best move starts it, exactly like pressing Explain after.
    state.step = (state.showBest && state.showDetail && line && line.length) ? 0 : null;
    $('#showBestBtn').textContent = state.showBest ? 'Hide best move' : 'Show best move';
    if (mv) await paintWalkthrough(mv);
    else { highlight(); drawArrows(); }
  });

  $('#explainBtn').addEventListener('click', async () => {
    if (!state.report) { toast('Analyze the game first.'); return; }
    state.showDetail = !state.showDetail;
    const mv = state.ply > 0 ? state.report.moves[state.ply - 1] : null;
    const line = lineOf(mv);
    // With "Show best move" on, Explain starts the move-by-move walkthrough.
    state.step = (state.showDetail && state.showBest && line && line.length) ? 0 : null;
    $('#coachDetail').hidden = !state.showDetail;
    $('#explainBtn').textContent = state.showDetail ? 'Hide explanation' : 'Explain';
    if (state.showDetail && mv) await paintWalkthrough(mv);
    else { highlight(); drawArrows(); }
  });

  $('#coachDetail').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-step]');
    if (!btn || !state.report || state.ply === 0) return;
    const mv = state.report.moves[state.ply - 1];
    const line = lineOf(mv);
    if (!line || !line.length) return;
    if (btn.dataset.step === 'restart') state.step = 0;
    else state.step = Math.min((state.step === null ? 0 : state.step) + 1, line.length - 1);
    await paintWalkthrough(mv);
  });

  $('#setupChesscom').addEventListener('click', async () => {
    try {
      // Save every field before opening the browser page: clicking setup must
      // not throw away unsaved theme, board, depth or engine changes. The
      // link is left to the setup endpoint, the single owner of that switch.
      const form = collectSettings();
      delete form.chesscomOpen;
      const saved = await api('/api/settings', form);
      applySavedSettings(saved);
      const res = await api('/api/chesscom/setup', {});
      state.settings.chesscomOpen = true;
      $('#setChesscomOpen').checked = true;
      if (res.link) {
        state.settings.chesscomLink = res.link;
        paintChesscomLink(res.link);
      }
      $('#settingsModal').hidden = true;
      if (res.link && res.link.registered) {
        toast('chess.com link is on \u2014 finish the browser setup', 'ok');
      } else if (res.link && res.link.error) {
        toast(res.link.error);
      } else if (res.opened) {
        toast('Opened the setup page in your browser', 'ok');
      } else {
        toast('Open this in your browser: ' + res.url);
      }
    } catch (err) {
      toast(err.message);
    }
  });

  $('#settingsBtn').addEventListener('click', openSettings);
  $('#closeSettings').addEventListener('click', () => { $('#settingsModal').hidden = true; });
  $('#cancelSettings').addEventListener('click', () => { $('#settingsModal').hidden = true; });
  $('#saveSettings').addEventListener('click', saveSettings);

  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' ||
        e.target.tagName === 'TEXTAREA') return;
    if (e.key === 'Escape' && !$('#importModal').hidden) { $('#importModal').hidden = true; return; }
    if (e.key === 'Escape' && !$('#progressModal').hidden) { $('#progressModal').hidden = true; return; }
    if (e.key === 'Escape' && !$('#openingsModal').hidden) { $('#openingsModal').hidden = true; return; }
    if (e.key === 'Escape') {
      if (state.pendingPromotion) {
        hidePromotionPicker();
        state.selectedSq = null;
        highlight();
      } else if (state.selectedSq !== null) {
        state.selectedSq = null;
        highlight();
      }
      return;
    }
    if (e.key === 'ArrowLeft') { goTo(state.ply - 1); e.preventDefault(); }
    else if (e.key === 'ArrowRight') { goTo(state.ply + 1, true); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { goTo(0); e.preventDefault(); }
    else if (e.key === 'ArrowDown') { goTo(state.fens.length - 1); e.preventDefault(); }
  });
}

function startPing() {
  const ping = async () => {
    try {
      const res = await fetch('/api/ping', { method: 'POST', headers: authHeaders() });
      if (!res.ok) return;
      const info = await res.json();
      // A game opened from the chess.com button arrives on this heartbeat.
      if (typeof info.openSeq === 'number' && info.openSeq !== state.openSeq) {
        state.openSeq = info.openSeq;
        if (info.openGame) await openExternalGame(info.openGame);
        else if (info.openError) toast(info.openError);
      }
      if (info.queue) onQueueUpdate(info.queue);
      if (typeof info.syncSeq !== 'number') return;
      if (state.syncSeq === null) { state.syncSeq = info.syncSeq; return; }
      if (info.syncSeq === state.syncSeq) return;
      state.syncSeq = info.syncSeq;
      await onAutoSync(info.newGames || 0);
    } catch (e) { /* server gone; the window is closing anyway */ }
  };
  ping();
  // Short enough that a game opened from chess.com appears while the click is
  // still fresh, long enough to stay a trivial local request.
  setInterval(ping, 2000);
}

// The sidebar is the newest 200 games, so a review started from an older
// chess.com game would sit on the board with no row beside it. Keep whichever
// game is on the board in the list, in the shape renderGames reads, and mark
// the row so the next refresh replaces it instead of piling rows up.
function ensureGameListed() {
  state.games = state.games.filter((g) => !g.extra);
  const game = state.game;
  if (!game || state.games.some((g) => g.id === game.id)) return;
  const acc = (game.analysis && game.analysis.accuracy) || {};
  state.games.unshift(Object.assign({}, game, {
    extra: true,
    analyzed: game.analysis ? 1 : 0,
    acc_white: typeof acc.white === 'number' ? acc.white : null,
    acc_black: typeof acc.black === 'number' ? acc.black : null,
  }));
}

// Show a game handed over from chess.com. The one thing that should change
// what is on screen, so show every site and drop any filter before selecting
// it. Both startup and the heartbeat use this path.
async function showOpenGame(id) {
  resetGameFilters();
  await refreshGames();
  await selectGame(id);
  ensureGameListed();
  renderGames();
  // selectGame reports its own failure; only claim success when it loaded.
  const loaded = !!(state.game && state.game.id === id);
  if (loaded) toast('Game ready to review', 'ok');
  return loaded;
}

async function openExternalGame(id) {
  if (state.opening === id) return;  // startup and the heartbeat can both deliver it
  if (state.busy) {
    // Switching mid-review would put the running job's progress on the new
    // board. Queue it; the click is not lost and the review still finishes.
    state.pendingOpen = id;
    toast('A review is running \u2014 opening the new game when it finishes');
    return;
  }
  state.opening = id;
  try {
    await showOpenGame(id);
  } finally {
    state.opening = null;
  }
}

// The server syncs in the background. When it finds something new, put it in the
// list without yanking the user out of whatever they were reviewing.
async function onAutoSync(added) {
  await refreshGames();
  if (!state.game && state.games.length) await selectGame(state.games[0].id);
  toast(added === 1 ? 'New game synced \u2014 ready to review'
                    : added + ' new games synced', 'ok');
}

async function init() {
  wire();
  renderSquares();
  let boot = null;
  try {
    boot = await api('/api/bootstrap');
    state.settings = boot.settings;
    fillPieceSets(boot.pieceSets);
    applyTheme(boot.settings.theme);
    applyLook();
    state.games = boot.games;
    state.gamesTotal = typeof boot.gamesTotal === 'number' ? boot.gamesTotal : boot.games.length;
    state.hasMore = boot.games.length < state.gamesTotal;
    state.syncSeq = typeof boot.syncSeq === 'number' ? boot.syncSeq : 0;
    state.openSeq = typeof boot.openSeq === 'number' ? boot.openSeq : 0;
    state.queueSeq = boot.queue && typeof boot.queue.seq === 'number' ? boot.queue.seq : null;
    if (boot.queue) updateQueueUi(boot.queue);
    setEngineChip(boot.engine);
    $('#depthSelect').value = String(boot.settings.depth || 18);
    renderGames();
    if (boot.openError && !boot.openGame) toast(boot.openError);
    if (boot.openGame) await openExternalGame(boot.openGame);
    else if (state.games.length) await selectGame(state.games[0].id);
    else if (!boot.settings.chesscom && !boot.settings.lichess) {
      openSettings();
      toast('Welcome \u2014 add a chess.com or lichess username to pull in your games, or import a PGN.');
    }
  } catch (err) {
    toast('Could not reach the local server: ' + err.message);
  }
  startPing();
  checkUpdate(boot ? boot.version : '');
}

async function checkUpdate(appVersion) {
  const chip = $('#updateChip');
  if (!chip) return;
  try {
    const info = await api('/api/update');
    if (!info || !info.available) return;
    chip.hidden = false;
    chip.className = 'chip update-chip ok';
    chip.textContent = 'v' + info.latest + ' ready';
    chip.title = (appVersion ? 'You have v' + appVersion + '. ' : '') +
      'The new version downloads in the background and installs when you close ChessReview.';
    chip.onclick = async () => {
      await api('/api/update/download', {});
      toast('Downloading v' + info.latest + ' \u2014 it installs when you close ChessReview', 'ok');
    };
  } catch (err) {
    // being offline is not worth telling anyone about
  }
}

init();
