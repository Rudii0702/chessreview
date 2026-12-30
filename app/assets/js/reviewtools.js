'use strict';

// Review summary helpers: turning points, accuracy by phase, a short game
// story and a time-pressure check. Pure functions, so tools/test_ui.py can
// check them without a browser.
(function (root) {
  const MOMENT_WEIGHT = {
    blunder: 1.0, miss: 0.95, mistake: 0.75, brilliant: 0.6, great: 0.55,
  };
  const STORY_WEIGHT = { blunder: 3, miss: 2.5, mistake: 2, brilliant: 1.5, great: 1 };
  const PHASES = ['Opening', 'Middlegame', 'Endgame'];
  const SLIP_CLASSES = ['blunder', 'miss', 'mistake'];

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

  // A short plain-English summary: result, turning point, phases, next step.
  function story(report, opts) {
    const moves = (report && report.moves) || [];
    if (!moves.length) return '';
    const you = opts && opts.you === 'black' ? 'black' : 'white';
    const other = you === 'white' ? 'black' : 'white';
    const headers = (report && report.headers) || {};
    const acc = (report && report.accuracy) || {};
    const opening = report && report.opening && report.opening.name ? report.opening.name : '';
    const oppName = headers[other] || (other === 'white' ? 'White' : 'Black');
    const parts = [];
    let first = opening ? 'In the ' + opening : 'In this game';
    if (acc[you] !== undefined && acc[you] !== null) {
      first += ', you scored ' + Number(acc[you]).toFixed(1) + '% accuracy';
      if (acc[other] !== undefined && acc[other] !== null) {
        first += ' and ' + oppName + ' scored ' + Number(acc[other]).toFixed(1) + '%';
      }
      first += '.';
    } else {
      first += ', a full review is saved here.';
    }
    parts.push(first);

    let worst = null;
    let worstScore = -1;
    moves.forEach((mv) => {
      const weight = STORY_WEIGHT[mv.class];
      if (!weight || mv.color !== you) return;
      const score = weight + (Number(mv.cpLoss) || 0) / 100;
      if (score > worstScore) { worst = mv; worstScore = score; }
    });
    if (worst) {
      const num = worst.num !== undefined && worst.num !== null ? worst.num : '?';
      const move = num + (worst.color === 'white' ? '.' : '...') + ' ' + (worst.san || '');
      if (worst.class === 'brilliant' || worst.class === 'great') {
        parts.push('Your best moment was ' + move + ' (' + worst.class + ').');
      } else {
        const pawns = Math.round(Math.max(0, Number(worst.cpLoss) || 0) / 100 * 10) / 10;
        const lost = pawns >= 0.1
          ? ' and cost about ' + pawns + (pawns === 1 ? ' pawn' : ' pawns') : '';
        parts.push('The turning point was ' + move + ', a ' + worst.class + lost + '.');
      }
    }

    const mine = summarize(report).phases
      .map((p) => ({ name: p.name, acc: p[you] }))
      .filter((p) => p.acc !== null && p.acc !== undefined);
    let weakest = null;
    if (mine.length >= 2) {
      const sorted = mine.slice().sort((a, b) => a.acc - b.acc);
      weakest = sorted[0];
      const best = sorted[sorted.length - 1];
      parts.push('Your strongest phase was the ' + best.name.toLowerCase() + ' (' +
        best.acc.toFixed(1) + '%); the ' + weakest.name.toLowerCase() + ' was weakest (' +
        weakest.acc.toFixed(1) + '%).');
    }
    const counts = (report && report.counts && report.counts[you]) || {};
    const slips = (counts.blunder || 0) + (counts.miss || 0) + (counts.mistake || 0);
    if (weakest && weakest.name === 'Opening' && opening) {
      parts.push('Next: practise your ' + opening.split(':')[0] + ' opening in Practise openings.');
    } else if (slips > 0) {
      parts.push('Next: practise ' + slips + ' ' + (slips === 1 ? 'slip' : 'slips') +
        ' in Practice mistakes.');
    } else {
      parts.push('Next: keep reviewing games to build your progress history.');
    }
    return parts.join(' ');
  }

  // How many of your moves were played with under 30 seconds on the clock.
  function timeCheck(report, moves, color) {
    const you = color === 'black' ? 'black' : 'white';
    const reportMoves = (report && report.moves) || [];
    const list = moves || [];
    const result = {
      hasData: false, moves: 0, lowMoves: 0, lowSlips: 0, lowBlunders: 0,
      lowList: [], minClock: null,
    };
    reportMoves.forEach((mv, i) => {
      if (mv.color !== you) return;
      const source = list[i];
      const clock = source && typeof source.clock === 'number' ? source.clock : null;
      if (clock === null) return;
      result.hasData = true;
      result.moves += 1;
      if (result.minClock === null || clock < result.minClock) result.minClock = clock;
      if (clock < 30) {
        result.lowMoves += 1;
        if (mv.class === 'blunder') result.lowBlunders += 1;
        if (SLIP_CLASSES.indexOf(mv.class) >= 0) result.lowSlips += 1;
        result.lowList.push({
          ply: mv.ply, num: mv.num, color: mv.color, san: mv.san || '',
          clock: clock, class: mv.class,
        });
      }
    });
    return result;
  }

  root.ChessReviewTools = {
    summarize: summarize,
    harmonic: harmonic,
    phaseOf: phaseOf,
    story: story,
    timeCheck: timeCheck,
  };
})(typeof window !== 'undefined' ? window : globalThis);
