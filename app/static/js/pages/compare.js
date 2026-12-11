/* Compare page: 2-4 candidates side by side with an overlaid radar chart. */
(function () {
  'use strict';
  var $root = $('#cmp-page');
  if (!$root.length) { return; }

  var jobId = Number($root.data('job-id'));
  var STATIC = String($root.data('static') || '/static/');
  var SCORE_KEYS = ['skills', 'experience', 'education', 'languages', 'cv_quality'];
  var PALETTE = ['#2563eb', '#f97316', '#16a34a', '#9333ea'];

  var esc = function (s) { return App.escape(s == null ? '' : String(s)); };
  var t = function (k, p) { return App.t(k, p); };
  var te = function (k, p) { return esc(App.t(k, p)); };

  var cands = [];
  var radar = null;

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  function ensureChart() {
    if (window.Chart) { return Promise.resolve(); }
    return loadScript(STATIC + 'vendor/chartjs/chart.umd.min.js');
  }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function hasNum(v) { return v !== null && v !== undefined && v !== '' && isFinite(Number(v)); }
  function withAlpha(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }

  function parseIds() {
    var raw = String($root.data('ids') || '');
    if (!raw) {
      var m = /[?&]ids=([^&]*)/.exec(window.location.search);
      raw = m ? decodeURIComponent(m[1]) : '';
    }
    var out = [];
    raw.split(',').forEach(function (p) {
      var n = parseInt(p, 10);
      if (n > 0 && out.indexOf(n) === -1) { out.push(n); }
    });
    return out.slice(0, 4);
  }

  function showEmpty(titleKey, textKey) {
    $('#cmpLoading').addClass('d-none');
    $('#cmpMain').addClass('d-none');
    $('#cmpEmpty').removeClass('d-none').html(App.emptyState({
      icon: 'bi-columns-gap', title: t(titleKey), text: t(textKey),
      ctaHref: '/jobs/' + jobId, ctaIcon: 'briefcase', ctaText: t('cmp.back_to_job')
    }));
  }

  function candName(c) { return c.name || c.original_name || ('#' + c.id); }

  /* ----- row builders: each returns the cell HTML for one candidate ----- */
  function scoreCell(v) {
    if (!hasNum(v)) { return '<span class="text-muted">–</span>'; }
    var s = num(v);
    var color = App.scoreColor(s);
    return '<div class="cmp-score"><div class="progress cmp-bar" role="progressbar" aria-valuenow="' + s + '" aria-valuemin="0" aria-valuemax="100">' +
      '<div class="progress-bar ' + App.scoreClass(s) + '" style="width:' + Math.max(0, Math.min(100, s)) + '%;background-color:' + color + '"></div></div>' +
      '<strong class="cmp-score-num" style="color:' + color + '">' + esc(App.fmtScore(s)) + '</strong></div>';
  }
  function chipsCell(list, cls, icon) {
    if (!list || !list.length) { return '<span class="text-muted small">–</span>'; }
    return '<div class="chip-row">' + list.map(function (s) {
      return '<span class="chip ' + cls + '" dir="auto"><i class="bi ' + icon + '" aria-hidden="true"></i> ' + esc(s) + '</span>';
    }).join('') + '</div>';
  }
  function listCell(list) {
    if (!list || !list.length) { return '<span class="text-muted small">–</span>'; }
    return '<ul class="cmp-list">' + list.map(function (s) { return '<li dir="auto">' + esc(s) + '</li>'; }).join('') + '</ul>';
  }
  function flagCounts(c) {
    var out = { high: 0, medium: 0, low: 0, total: 0 };
    var f = c.red_flags;
    if (Array.isArray(f)) {
      f.forEach(function (x) {
        var sev = (x && x.severity) || 'low';
        if (out[sev] === undefined) { sev = 'low'; }
        out[sev] += 1;
        out.total += 1;
      });
    } else if (hasNum(f)) {
      out.total = num(f);
    }
    return out;
  }
  function flagsCell(c) {
    var fc = flagCounts(c);
    if (!fc.total) { return '<span class="text-success"><i class="bi bi-check-circle" aria-hidden="true"></i> ' + te('cmp.none') + '</span>'; }
    return '<div class="d-flex flex-wrap gap-1">' + ['high', 'medium', 'low'].map(function (s) {
      return fc[s] ? '<span class="lb-flag lb-flag-' + s + '" title="' + te('sev.' + s) + '"><i class="bi bi-flag-fill" aria-hidden="true"></i> ' + te('sev.' + s) + ': ' + fc[s] + '</span>' : '';
    }).join('') + '</div>';
  }

  function subVal(c, k) { return c.sub_scores ? c.sub_scores[k] : null; }

  function buildRows() {
    var rows = [];
    rows.push({ label: 'cmp.row.overall', cell: function (c) { return scoreCell(c.score); }, val: function (c) { return hasNum(c.score) ? num(c.score) : null; }, best: 'max' });
    rows.push({ label: 'cmp.row.ai', cell: function (c) { return scoreCell(c.ai_score); }, val: function (c) { return hasNum(c.ai_score) ? num(c.ai_score) : null; }, best: 'max' });
    rows.push({ label: 'cmp.row.hr', cell: function (c) { return scoreCell(c.hr_score); } });
    rows.push({ label: 'cmp.row.recommendation', cell: function (c) { return App.recBadge(c.recommendation); } });
    rows.push({ label: 'cmp.row.years', cell: function (c) { return hasNum(c.total_years) ? te('job.years_plain', { n: num(c.total_years) }) : '–'; } });
    rows.push({ label: 'cmp.row.current_title', cell: function (c) { return c.current_title ? '<span dir="auto">' + esc(c.current_title) + '</span>' : '–'; } });
    var jobs = {};
    cands.forEach(function (c) { jobs[c.job_title || ''] = 1; });
    if (Object.keys(jobs).length > 1) {
      rows.push({ label: 'cmp.row.job', cell: function (c) { return c.job_title ? '<span dir="auto">' + esc(c.job_title) + '</span>' : '–'; } });
    }
    rows.push({ section: 'cmp.section.sub' });
    SCORE_KEYS.forEach(function (k) {
      rows.push({
        label: 'cand.sub.' + k,
        cell: function (c) { return scoreCell(subVal(c, k)); },
        val: function (c) { return hasNum(subVal(c, k)) ? num(subVal(c, k)) : null; },
        best: 'max'
      });
    });
    rows.push({ section: 'cmp.section.skills' });
    rows.push({ label: 'cmp.row.matched', cell: function (c) { return chipsCell(c.matched_skills, 'chip-match', 'bi-check-lg'); } });
    rows.push({ label: 'cmp.row.missing', cell: function (c) { return chipsCell(c.missing_required_skills, 'chip-missing', 'bi-x-lg'); } });
    rows.push({ section: 'cmp.section.review' });
    rows.push({ label: 'cmp.row.strengths', cell: function (c) { return listCell(c.strengths); } });
    rows.push({ label: 'cmp.row.weaknesses', cell: function (c) { return listCell(c.weaknesses); } });
    rows.push({ label: 'cmp.row.flags', cell: flagsCell, val: function (c) { return flagCounts(c).total; }, best: 'min' });
    rows.push({ label: 'cmp.row.mistakes', cell: function (c) { return '<strong>' + esc(num(c.mistake_count)) + '</strong>'; }, val: function (c) { return num(c.mistake_count); }, best: 'min' });
    rows.push({ label: 'cmp.row.open', cell: function (c) {
      return '<a class="btn btn-outline-primary btn-sm tap-target" href="/candidates/' + c.id + '">' + te('cmp.open') + ' <i class="bi bi-chevron-right flip-rtl icon-dir" aria-hidden="true"></i></a>';
    } });
    return rows;
  }

  function bestSet(row) {
    if (!row.val || !row.best) { return {}; }
    var vals = cands.map(function (c) { return row.val(c); });
    var nums = vals.filter(function (v) { return v !== null; });
    if (nums.length < 2) { return {}; }
    var target = row.best === 'max' ? Math.max.apply(null, nums) : Math.min.apply(null, nums);
    var other = row.best === 'max' ? Math.min.apply(null, nums) : Math.max.apply(null, nums);
    if (target === other) { return {}; }
    var set = {};
    vals.forEach(function (v, i) { if (v === target) { set[i] = true; } });
    return set;
  }

  function renderTable() {
    var head = '<tr><th scope="col" class="cmp-corner"><span class="visually-hidden">' + te('cmp.title') + '</span></th>' +
      cands.map(function (c, i) {
        return '<th scope="col" class="cmp-col-head" style="--cmp-color:' + PALETTE[i % PALETTE.length] + '">' +
          '<a class="cmp-name" dir="auto" href="/candidates/' + c.id + '">' + esc(candName(c)) + '</a>' +
          (c.current_title ? '<div class="small text-muted fw-normal" dir="auto">' + esc(c.current_title) + '</div>' : '') + '</th>';
      }).join('') + '</tr>';
    $('#cmpHead').html(head);

    var body = buildRows().map(function (row) {
      if (row.section) {
        return '<tr class="cmp-section"><th scope="colgroup" colspan="' + (cands.length + 1) + '">' + te(row.section) + '</th></tr>';
      }
      var best = bestSet(row);
      return '<tr><th scope="row" class="cmp-row-head">' + te(row.label) + '</th>' + cands.map(function (c, i) {
        return '<td class="' + (best[i] ? 'cmp-best' : '') + '">' + row.cell(c) +
          (best[i] ? '<span class="visually-hidden"> (' + te('cmp.best') + ')</span>' : '') + '</td>';
      }).join('') + '</tr>';
    }).join('');
    $('#cmpBody').html(body);
  }

  function drawRadar() {
    ensureChart().then(function () {
      App.chartDefaults();
      var canvas = document.getElementById('cmpRadar');
      if (!canvas) { return; }
      if (radar) { radar.destroy(); radar = null; }
      var names = {};
      radar = new window.Chart(canvas.getContext('2d'), {
        type: 'radar',
        data: {
          labels: SCORE_KEYS.map(function (k) { return t('cand.sub.' + k); }),
          datasets: cands.map(function (c, i) {
            var label = candName(c);
            if (names[label]) { label += ' #' + c.id; }
            names[label] = true;
            var col = PALETTE[i % PALETTE.length];
            return {
              label: label,
              data: SCORE_KEYS.map(function (k) { return num(subVal(c, k)); }),
              borderColor: col,
              backgroundColor: withAlpha(col, 0.12),
              pointBackgroundColor: col,
              borderWidth: 2
            };
          })
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: { r: { min: 0, max: 100, ticks: { stepSize: 20, backdropColor: 'transparent' } } },
          plugins: { legend: { display: true, position: 'bottom' } }
        }
      });
    }).catch(function () {});
  }

  function render() {
    $('#cmpLoading').addClass('d-none');
    $('#cmpEmpty').addClass('d-none');
    $('#cmpMain').removeClass('d-none');
    renderTable();
    drawRadar();
  }

  App.onReady(function () {
    App.applyI18n();
    var ids = parseIds();
    if (ids.length < 2) { showEmpty('cmp.need_two', 'cmp.need_two_text'); return; }
    App.api('GET', '/api/compare?ids=' + ids.join(','), null, { silent: true }).then(function (res) {
      cands = (res && res.candidates) || [];
      if (cands.length < 2) { showEmpty('cmp.need_two', 'cmp.need_two_text'); return; }
      render();
    }).catch(function () { showEmpty('cmp.load_error', 'cmp.load_error_text'); });

    $(document).on('app:theme-changed', function () { if (cands.length) { render(); } });
  });
})();
