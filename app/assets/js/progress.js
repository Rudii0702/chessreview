'use strict';

// Time-left helpers for the analysis progress line. Kept in their own file so
// tools/test_ui.py can check them without a browser or a full app start.
(function (root) {
  function formatTimeLeft(seconds) {
    if (!Number.isFinite(seconds)) return '';
    if (seconds <= 0.5) return 'finishing\u2026';
    if (seconds < 10) return 'less than 10s left';
    if (seconds < 60) {
      const rounded = Math.max(5, Math.round(seconds / 5) * 5);
      return rounded < 60 ? 'about ' + rounded + 's left' : 'about 1 min left';
    }
    const minutes = Math.max(1, Math.round(seconds / 60));
    if (minutes >= 60) return 'about ' + Math.round(minutes / 60) + 'h left';
    return 'about ' + minutes + ' min left';
  }

  function estimateTimeLeft(samples, total, now) {
    if (!total || samples.length < 2) return '';
    const current = samples[samples.length - 1];
    const overall = (now - samples[0].t) / 1000;
    if (overall < 2) return '';
    // Use the last ~15 seconds so fast early moves do not make the estimate
    // too hopeful. If a slow position fills that window, fall back to the whole
    // phase so the estimate stays visible instead of disappearing.
    let base = samples[0];
    for (let i = 0; i < samples.length - 1; i += 1) {
      if (now - samples[i].t <= 15000) {
        base = samples[i];
        break;
      }
    }
    let elapsed = (now - base.t) / 1000;
    let advanced = current.done - base.done;
    if (advanced <= 0) {
      base = samples[0];
      elapsed = overall;
      advanced = current.done - base.done;
    }
    if (elapsed < 2 || advanced <= 0) return '';
    return formatTimeLeft(Math.max(0, total - current.done) / (advanced / elapsed));
  }

  function progressLabel(j, timeLeft) {
    if (j.note) return j.note;
    if (!j.total) return 'Starting engine\u2026';
    const base = 'Analyzing position ' + j.done + ' of ' + j.total;
    if (timeLeft) return base + ' \u00b7 ' + timeLeft;
    if (j.done >= j.total) return base + ' \u00b7 finishing\u2026';
    return j.done > 0 ? base + ' \u00b7 estimating time\u2026' : base;
  }

  root.ChessProgress = {
    formatTimeLeft: formatTimeLeft,
    estimateTimeLeft: estimateTimeLeft,
    progressLabel: progressLabel,
  };
})(typeof window !== 'undefined' ? window : globalThis);
