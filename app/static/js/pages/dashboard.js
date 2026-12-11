/* Dashboard: GET /api/dashboard, KPI cards, charts, activity feed, auto refresh. */
App.onReady(function () {
  'use strict';

  var charts = {};
  var last = null;       // last payload (re-rendered on theme change)
  var firstLoad = true;
  var updatedAt = null;

  var ACTIVITY_ICON = {
    job_created: ['briefcase', 'tone-teal'], job_updated: ['pencil-square', 'tone-blue'],
    job_deleted: ['trash3', 'tone-orange'], job_archived: ['archive', 'tone-orange'],
    job_purged: ['eraser', 'tone-orange'], cv_uploaded: ['cloud-arrow-up', 'tone-blue'],
    cv_done: ['check2-circle', 'tone-green'], cv_failed: ['x-octagon', 'tone-orange'],
    shortlisted: ['bookmark-star', 'tone-blue'], rejected: ['hand-thumbs-down', 'tone-orange'],
    hired: ['person-check', 'tone-green'], score_adjusted: ['sliders', 'tone-indigo'],
    candidate_deleted: ['person-x', 'tone-orange'], model_retrained: ['cpu', 'tone-indigo'],
    model_activated: ['cpu', 'tone-indigo'], settings_changed: ['gear', 'tone-teal']
  };

  // ------------------------------------------------------------------ KPI cards
  function kpiCard(icon, tone, label, valueHtml, sub) {
    return '<div class="kpi-card card-soft">' +
      '<div class="kpi-icon ' + tone + '"><i class="bi bi-' + icon + '" aria-hidden="true"></i></div>' +
      '<div class="kpi-body"><div class="kpi-label">' + App.escape(label) + '</div>' +
      '<div class="kpi-value">' + valueHtml + '</div>' +
      '<div class="kpi-sub">' + (sub ? App.escape(sub) : '&nbsp;') + '</div></div></div>';
  }

  function renderKpis(t) {
    var avg = t.avg_score;
    var avgHtml = avg == null ? '–' : '<span class="' + App.scoreClass(avg) + '">' + App.fmtScore(avg) + '</span>';
    var queueSub = t.cvs_failed > 0
      ? App.t('dash.kpi_queue_sub', { n: App.fmtNumber(t.cvs_failed) })
      : (t.cvs_queue > 0 ? '' : App.t('dash.kpi_queue_ok'));
    var html = '' +
      kpiCard('briefcase', 'tone-teal', App.t('dash.kpi_jobs'), App.fmtNumber(t.jobs),
        App.t('dash.kpi_jobs_sub', { n: App.fmtNumber(t.active_jobs) })) +
      kpiCard('file-earmark-check', 'tone-blue', App.t('dash.kpi_processed'), App.fmtNumber(t.cvs_processed),
        App.t('dash.kpi_processed_sub', { n: App.fmtNumber(t.cvs_total) })) +
      kpiCard('hourglass-split', 'tone-orange', App.t('dash.kpi_queue'), App.fmtNumber(t.cvs_queue), queueSub) +
      kpiCard('speedometer', 'tone-indigo', App.t('dash.kpi_avg'), avgHtml, '') +
      kpiCard('bookmark-star', 'tone-green', App.t('dash.kpi_shortlisted'), App.fmtNumber(t.shortlisted), '');
    $('#kpi-row').html(html).attr('aria-busy', 'false');
  }

  // ------------------------------------------------------------------ charts
  function showEmpty(boxId, show) {
    var $box = $('#' + boxId);
    $box.find('.chart-empty').remove();
    if (show) {
      $box.append('<div class="chart-empty" role="status"><div><i class="bi bi-bar-chart" aria-hidden="true"></i>' +
        App.escape(App.t('dash.no_chart_data')) + '</div></div>');
    }
    $box.addClass('loaded');
  }

  function putChart(key, canvasId, config) {
    if (!window.Chart) return;
    if (charts[key]) {
      charts[key].data = config.data;
      charts[key].options = config.options;
      charts[key].update('none');
    } else {
      charts[key] = new Chart(document.getElementById(canvasId), config);
    }
  }
  function dropChart(key) {
    if (charts[key]) { charts[key].destroy(); delete charts[key]; }
  }

  function rtlScales(horizontal) {
    // Chart.js does not mirror axes by itself: reverse the value axis and move the category axis for RTL
    var value = { beginAtZero: true, ticks: { precision: 0 }, grid: { color: App.cssVar('--hr-border') } };
    var cat = { grid: { display: false }, ticks: { autoSkip: false } };
    if (App.isRTL) {
      if (horizontal) { value.reverse = true; cat.position = 'right'; } else { cat.reverse = true; value.position = 'right'; }
    }
    return { value: value, cat: cat };
  }

  function renderDistribution(rows) {
    var total = 0;
    (rows || []).forEach(function (r) { (r.buckets || []).forEach(function (n) { total += n; }); });
    if (!rows || !rows.length || !total) {
      dropChart('dist'); showEmpty('box-dist', true); return;
    }
    showEmpty('box-dist', false);
    // most candidates first, keep the chart readable
    rows = rows.slice().sort(function (a, b) {
      var sa = (a.buckets || []).reduce(function (x, y) { return x + y; }, 0);
      var sb = (b.buckets || []).reduce(function (x, y) { return x + y; }, 0);
      return sb - sa;
    }).slice(0, 8);
    $('#box-dist').css('height', Math.max(280, rows.length * 46 + 90) + 'px');
    var labels = rows.map(function (r) { return r.job_title; });
    var bands = [
      { idx: 3, key: 'dash.band_high', color: App.scoreColor(90) },
      { idx: 2, key: 'dash.band_good', color: App.scoreColor(70) },
      { idx: 1, key: 'dash.band_fair', color: App.scoreColor(50) },
      { idx: 0, key: 'dash.band_low', color: App.scoreColor(20) }
    ];
    var sc = rtlScales(true);
    sc.value.stacked = true; sc.cat.stacked = true;
    putChart('dist', 'chart-dist', {
      type: 'bar',
      data: {
        labels: labels,
        datasets: bands.map(function (b) {
          return {
            label: App.t(b.key), backgroundColor: b.color, borderRadius: 4, borderSkipped: false, maxBarThickness: 28,
            data: rows.map(function (r) { return (r.buckets || [])[b.idx] || 0; })
          };
        })
      },
      options: {
        indexAxis: 'y',
        scales: { x: sc.value, y: sc.cat },
        plugins: {
          legend: { position: 'bottom' },
          tooltip: { callbacks: { label: function (c) { return ' ' + c.dataset.label + ': ' + c.parsed.x; } } }
        }
      }
    });
    document.getElementById('chart-dist').setAttribute('aria-label',
      App.t('dash.chart_distribution') + ': ' + labels.join(', '));
  }

  function renderRecommendations(rec) {
    var keys = ['strong_hire', 'interview', 'maybe', 'reject'];
    var colors = [App.scoreColor(90), App.scoreColor(70), App.scoreColor(50), App.scoreColor(20)];
    var vals = keys.map(function (k) { return (rec && rec[k]) || 0; });
    var total = vals.reduce(function (a, b) { return a + b; }, 0);
    if (!total) { dropChart('rec'); showEmpty('box-rec', true); return; }
    showEmpty('box-rec', false);
    putChart('rec', 'chart-rec', {
      type: 'doughnut',
      data: {
        labels: keys.map(function (k) { return App.t('rec.' + k); }),
        datasets: [{ data: vals, backgroundColor: colors, borderColor: App.cssVar('--hr-surface'), borderWidth: 3, hoverOffset: 6 }]
      },
      options: {
        cutout: '62%',
        plugins: { legend: { position: 'bottom' } }
      }
    });
    document.getElementById('chart-rec').setAttribute('aria-label',
      App.t('dash.chart_recommendations') + ': ' + keys.map(function (k, i) { return App.t('rec.' + k) + ' ' + vals[i]; }).join(', '));
  }

  function renderSkills(list) {
    if (!list || !list.length) { dropChart('skills'); showEmpty('box-skills', true); return; }
    showEmpty('box-skills', false);
    var sc = rtlScales(true);
    putChart('skills', 'chart-skills', {
      type: 'bar',
      data: {
        labels: list.map(function (s) { return s.skill; }),
        datasets: [{
          data: list.map(function (s) { return s.count; }),
          backgroundColor: App.cssVar('--hr-primary'), borderRadius: 4, maxBarThickness: 22
        }]
      },
      options: {
        indexAxis: 'y',
        scales: { x: sc.value, y: sc.cat },
        plugins: { legend: { display: false } }
      }
    });
    document.getElementById('chart-skills').setAttribute('aria-label',
      App.t('dash.chart_skills') + ': ' + list.map(function (s) { return s.skill + ' ' + s.count; }).join(', '));
  }

  // ------------------------------------------------------------------ activity feed
  function renderActivity(items) {
    var $ul = $('#activity-list');
    if (!items || !items.length) {
      $ul.html('<li class="d-block">' + App.emptyState({ icon: 'activity', title: 'dash.activity_empty', compact: true }) + '</li>');
      return;
    }
    var html = items.map(function (a) {
      var p = $.extend({ name: '—', job: '—', score: '—', version: '—' }, a.params || {});
      if (p.score !== '—' && !isNaN(Number(p.score))) p.score = App.fmtScore(p.score);
      var key = 'activity.' + a.action;
      var text = App.has(key) ? App.t(key, p) : String(a.action || '');
      var ic = ACTIVITY_ICON[a.action] || ['dot', ''];
      var meta = App.relTime(a.created_at);
      if (a.user) meta += ' · ' + App.t('dash.by_user', { user: a.user });
      return '<li><span class="activity-icon ' + ic[1] + '" aria-hidden="true"><i class="bi bi-' + ic[0] + '"></i></span>' +
        '<div><div class="activity-text">' + App.escape(text) + '</div>' +
        '<div class="activity-meta"><time datetime="' + App.escape(a.created_at || '') + '" title="' +
        App.escape(App.fmtDateTime(a.created_at)) + '">' + App.escape(meta) + '</time></div></div></li>';
    }).join('');
    $ul.html(html);
  }

  // ------------------------------------------------------------------ orchestration
  function render(d) {
    last = d;
    $('#dash-error').prop('hidden', true);
    var t = d.totals || {};
    if (!t.jobs) {
      $('#dash-main').prop('hidden', true);
      $('#dash-empty').prop('hidden', false).html(App.emptyState({
        icon: 'briefcase', title: 'dash.empty_title', text: 'dash.empty_text',
        ctaHref: '/jobs/new', ctaText: 'dash.empty_cta'
      }));
      return;
    }
    $('#dash-empty').prop('hidden', true);
    $('#dash-main').prop('hidden', false);
    renderKpis(t);
    renderDistribution(d.score_distribution);
    renderRecommendations(d.recommendations);
    renderSkills(d.missing_skills);
    renderActivity(d.activity);
  }

  function paintUpdated() {
    $('#dash-updated').text(updatedAt ? App.t('dash.updated', { time: App.relTime(updatedAt) }) : '');
  }

  function load() {
    return App.api('GET', '/api/dashboard', null, { silent: !firstLoad }).then(function (d) {
      firstLoad = false;
      updatedAt = new Date().toISOString();
      paintUpdated();
      render(d || {});
    }).catch(function () {
      if (firstLoad) {
        $('#dash-error').prop('hidden', false);
        $('#kpi-row').attr('aria-busy', 'false');
      }
    });
  }

  App.chartDefaults();
  $('#btn-refresh, #btn-dash-retry').on('click', function () { load(); });
  $(document).on('app:theme-changed', function () {
    Object.keys(charts).forEach(dropChart);
    if (last) render(last);
  });
  load();
  App.poll(function () { paintUpdated(); return load(); }, 10000);
});
