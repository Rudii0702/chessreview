'use strict';

// Review summary helpers: the key turning points and accuracy by game phase.
// Pure functions, so tools/test_ui.py can check them without a browser.
(function (root) {
  const MOMENT_WEIGHT = {
    blunder: 1.0, miss: 0.95, mistake: 0.75, brilliant: 0.6, great: 0.55,
  };
  const PHASES = ['Opening', 'Middlegame', 'Endgame'];

  function heavyPieces(fen) {
    const rows = String(fen || '').split(' ')[0];
    let count = 0;
    for (const ch of rows) {
      if ('qrbnQRBN'.indexOf(ch) >= 0) count += 1;
    }
    return count;
  }

  function phaseOf(mv) {
    const ply = Number(mv.ply) || 0;
    if (ply > 20 && heavyPieces(mv.fenBefore) <= 6) return 'Endgame';
    if (ply <= 20 || mv.book) return 'Opening';
    return 'Middlegame';
  }

  function harmonic(values) {
    if (!values || !values.length) return null;
    let denom = 0;
    for (const v of values) denom += 1 / Math.max(Number(v) || 0, 0.5);
    return Math.round((values.length / denom) * 10) / 10;
  }

  function summarize(report) {
    const moves = (report && report.moves) || [];
    const phaseVals = { white: {}, black: {} };
    PHASES.forEach((name) => { phaseVals.white[name] = []; phaseVals.black[name] = []; });
    moves.forEach((mv) => {
      const phase = phaseOf(mv);
      const color = mv.color === 'black' ? 'black' : 'white';
      phaseVals[color][phase].push(Number(mv.accuracy) || 0);
    });
    const phases = PHASES.map((name) => ({
      name: name,
      white: harmonic(phaseVals.white[name]),
      black: harmonic(phaseVals.black[name]),
    })).filter((p) => p.white !== null || p.black !== null);

    const scored = [];
    moves.forEach((mv) => {
      const weight = MOMENT_WEIGHT[mv.class];
      if (!weight) return;
      const delta = Number(mv.delta) || 0;
      const score = weight + delta * 2 + (mv.class === 'blunder' ? 0.25 : 0);
      scored.push({ mv: mv, score: score });
    });
    scored.sort((a, b) => b.score - a.score ||
      (Number(a.mv.ply) || 0) - (Number(b.mv.ply) || 0));
    const moments = scored.slice(0, 4).map((x) => ({
      ply: Number(x.mv.ply) || 0,
      num: x.mv.num,
      color: x.mv.color,
      san: x.mv.san || '',
      class: x.mv.class,
      cpLoss: Number(x.mv.cpLoss) || 0,
      delta: Number(x.mv.delta) || 0,
    })).sort((a, b) => a.ply - b.ply);
    return { moments: moments, phases: phases };
  }

  root.ChessReviewTools = { summarize: summarize, harmonic: harmonic, phaseOf: phaseOf };
})(typeof window !== 'undefined' ? window : globalThis);
