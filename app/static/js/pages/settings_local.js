/* Settings -> Local model tab. */
(function ($) {
  'use strict';
  const S = window.SettingsPage;
  const L = { status: null, versions: [], available: true, charts: {}, fair: null };
  const BASE = '/api/local-model';

  /* metrics may come with slightly different key names; read the first one present */
  function pick(m, names) {
    if (!m) return null;
    for (let i = 0; i < names.length; i++) {
      const path = names[i].split('.');
      let v = m;
      for (let j = 0; j < path.length && v != null; j++) v = v[path[j]];
      if (v != null && v !== '') return v;
    }
    return null;
  }
  const M = {
    mae: ['score_mae', 'mae', 'score.mae'],
    acc: ['recommendation_accuracy', 'rec_accuracy', 'accuracy', 'recommendation.accuracy'],
    prec: ['red_flag_precision', 'flag_precision', 'red_flag.precision', 'red_flags.precision'],
    rec: ['red_flag_recall', 'flag_recall', 'red_flag.recall', 'red_flags.recall']
  };

  function metricBox(label, value) {
    return '<div class="metric"><div class="small text-body-secondary">' + S.esc(label) + '</div><div class="metric-value">' + S.esc(value) + '</div></div>';
  }
  function metricsHtml(m) {
    return '<div class="d-flex flex-wrap gap-4">' +
      metricBox(App.t('local.m_mae'), S.fmtNum(pick(m, M.mae))) +
      metricBox(App.t('local.m_acc'), S.fmtPct(pick(m, M.acc))) +
      metricBox(App.t('local.m_prec'), S.fmtPct(pick(m, M.prec))) +
      metricBox(App.t('local.m_recall'), S.fmtPct(pick(m, M.rec))) + '</div>';
  }

  function setUnavailable(reason) {
    L.available = false;
    $('#localUnavailable').removeClass('d-none').html('<i class="bi bi-exclamation-octagon me-1" aria-hidden="true"></i>' +
      S.esc(App.t('local.unavailable')) + (reason ? ' <span class="ltr" dir="ltr">(' + S.esc(reason) + ')</span>' : ''));
    $('#retrainBtn, #compareBtn, #autoSave, #importBtn').prop('disabled', true);
    $('#localStatus').html('<p class="text-body-secondary mb-0">' + S.esc(App.t('local.unavailable_short')) + '</p>');
    $('#versionsBox').empty();
    $('#ollamaBox').empty();
  }
  function setAvailable() {
    L.available = true;
    $('#localUnavailable').addClass('d-none').empty();
    $('#retrainBtn, #compareBtn, #autoSave, #importBtn').prop('disabled', false);
  }

  /* ------------------------------------------------------------------ status */
  function renderStatus(st) {
    const av = st.active_version;
    let h = '<div class="d-flex flex-wrap gap-2 mb-3"><span class="badge ' + (st.available ? 'text-bg-success' : 'text-bg-danger') + '">' +
      S.esc(App.t(st.available ? 'local.available' : 'local.not_available')) + '</span>';
    if (st.embedding_model) h += '<span class="chip ltr" dir="ltr" title="' + S.esc(App.t('local.embedding_model')) + '">' + S.esc(st.embedding_model) + '</span>';
    h += '</div>';
    if (st.reason) h += '<div class="alert alert-warning py-2" dir="auto">' + S.esc(st.reason) + '</div>';
    h += '<h3 class="h6">' + S.esc(App.t('local.active_version')) + '</h3>';
    if (av) {
      h += '<p class="mb-2"><strong>v' + S.esc(av.version) + '</strong> <span class="text-body-secondary">(' + S.esc(App.t(`local.kind_${av.kind}`)) + ', ' +
        S.esc(av.created_at ? App.fmtDate(av.created_at) : '–') + ')</span></p>' + metricsHtml(av.metrics);
    } else {
      h += '<p class="text-body-secondary">' + S.esc(App.t('local.no_version')) + '</p>';
    }
    const fb = st.feedback || {};
    h += '<h3 class="h6 mt-4">' + S.esc(App.t('local.feedback_title')) + '</h3><div class="d-flex flex-wrap gap-4 mb-2">' +
      metricBox(App.t('local.fb_total'), fb.total == null ? '–' : fb.total) + metricBox(App.t('local.fb_pending'), fb.pending == null ? '–' : fb.pending) + '</div>';
    const types = Object.keys(fb.by_type || {});
    if (types.length) {
      h += '<ul class="list-inline mb-0">' + types.map(function (k) {
        const fk = `local.fb_${k}`, lbl = App.t(fk);
        return '<li class="list-inline-item"><span class="chip">' + S.esc(lbl === fk ? k : lbl) + ': <strong class="ms-1">' + S.esc(fb.by_type[k]) + '</strong></span></li>';
      }).join('') + '</ul>';
    }
    $('#localStatus').html(h);

    $('#autoRetrain').prop('checked', !!st.auto_retrain);
    $('#autoEvery').val(st.auto_retrain_every || 50);

    const o = st.ollama || {};
    let oh = '<span class="badge ' + (o.available ? 'text-bg-success' : 'text-bg-secondary') + '">' + S.esc(App.t(o.available ? 'local.ollama_on' : 'local.ollama_off')) + '</span>';
    if (o.available && o.models && o.models.length) {
      oh += '<div class="mt-2">' + o.models.map(function (m) {
        return '<span class="chip me-1 mb-1 ltr" dir="ltr">' + S.esc(typeof m === 'string' ? m : (m.name || m.model || '')) + '</span>';
      }).join('') + '</div>';
    }
    oh += '<p class="small text-body-secondary mt-2 mb-0">' + S.esc(App.t('local.ollama_help')) + '</p>';
    $('#ollamaBox').html(oh);
  }

  function loadStatus() {
    $('#localStatus').html(App.skeleton(5));
    return S.api('GET', BASE + '/status', null, { noToast: true }).then(function (st) {
      L.status = st;
      setAvailable();
      renderStatus(st);
    }).catch(function (e) {
      if (e && e.status === 503) setUnavailable(e.reason || '');
      else { $('#localStatus').empty(); App.toast('error', S.errText(e)); }
    });
  }

  /* ------------------------------------------------------------------ versions */
  function activeVersionNo() { const a = L.status && L.status.active_version; return a ? a.version : null; }

  function renderVersions() {
    const list = L.versions;
    if (!list.length) { $('#versionsBox').html('<p class="text-body-secondary mb-0">' + S.esc(App.t('local.no_versions')) + '</p>'); return; }
    const act = (list.filter(function (v) { return v.is_active; })[0] || {}).version;
    $('#versionsBox').html('<div class="table-responsive"><table class="table align-middle stack-table mb-0"><thead><tr>' +
      ['version', 'date', 'kind', 'synthetic', 'feedback_n', 'metrics'].map(function (k) { return '<th scope="col">' + S.esc(App.t(`local.col_${k}`)) + '</th>'; }).join('') +
      '<th scope="col"><span class="visually-hidden">' + S.esc(App.t('users.actions')) + '</span></th></tr></thead><tbody>' +
      list.map(function (v) {
        const m = v.metrics;
        const metricTxt = App.t('local.m_mae') + ': ' + S.fmtNum(pick(m, M.mae)) + ' / ' + App.t('local.m_acc') + ': ' + S.fmtPct(pick(m, M.acc));
        const rollback = act != null && v.version < act;
        return '<tr data-id="' + S.esc(v.id) + '"' + (v.is_active ? ' class="table-active"' : '') + '>' +
          '<td data-label="' + S.esc(App.t('local.col_version')) + '"><strong>v' + S.esc(v.version) + '</strong> ' +
          (v.is_active ? '<span class="badge text-bg-success">' + S.esc(App.t('local.badge_active')) + '</span>' : '') + '</td>' +
          '<td data-label="' + S.esc(App.t('local.col_date')) + '">' + S.esc(v.created_at ? App.fmtDateTime(v.created_at) : '–') + '</td>' +
          '<td data-label="' + S.esc(App.t('local.col_kind')) + '">' + S.esc(App.t(`local.kind_${v.kind}`)) + '</td>' +
          '<td data-label="' + S.esc(App.t('local.col_synthetic')) + '">' + S.esc(v.n_synthetic == null ? '–' : v.n_synthetic) + '</td>' +
          '<td data-label="' + S.esc(App.t('local.col_feedback_n')) + '">' + S.esc(v.n_feedback == null ? '–' : v.n_feedback) + '</td>' +
          '<td data-label="' + S.esc(App.t('local.col_metrics')) + '" class="small">' + S.esc(metricTxt) + '</td>' +
          '<td class="actions">' + (v.is_active ? '' :
            '<button type="button" class="btn btn-outline-primary btn-sm tap-target v-activate" data-rollback="' + (rollback ? 1 : 0) + '">' +
            '<i class="bi bi-' + (rollback ? 'arrow-counterclockwise' : 'check2-circle') + '" aria-hidden="true"></i> ' +
            S.esc(App.t(rollback ? 'local.rollback' : 'local.activate')) + '</button>') + '</td></tr>';
      }).join('') + '</tbody></table></div>');
  }

  function loadVersions() {
    $('#versionsBox').html(App.skeleton(3));
    return S.api('GET', BASE + '/versions', null, { noToast: true }).then(function (list) {
      L.versions = list || [];
      renderVersions();
    }).catch(function () { $('#versionsBox').empty(); });
  }

  /* ------------------------------------------------------------------ background tasks */
  function setBar($wrap, pct, msg, $msg) {
    pct = Math.max(0, Math.min(100, Number(pct) || 0));
    $wrap.find('[role=progressbar]').attr('aria-valuenow', pct).find('.progress-bar').css('width', pct + '%').text(pct + '%');
    $msg.text(msg || '');
  }

  /* Polls GET /api/tasks/<id> every 1.5 s. Resolves with the finished task, rejects when it failed. */
  function track(taskId, $wrap, $msg) {
    return new Promise(function (resolve, reject) {
      $wrap.removeClass('d-none');
      setBar($wrap, 0, App.t('local.task_started'), $msg);
      let poller = null, busy = false;
      function tick() {
        if (busy) return;
        busy = true;
        S.api('GET', '/api/tasks/' + taskId, null, { noToast: true }).then(function (t) {
          busy = false;
          setBar($wrap, t.progress, t.message, $msg);
          if (t.status === 'done') { poller.stop(); resolve(t); }
          else if (t.status === 'failed') { poller.stop(); reject({ error: t.message || App.t('local.task_failed'), task: t }); }
        }).catch(function (e) { busy = false; poller.stop(); reject(e); });
      }
      poller = App.poll(tick, 1500);
      tick();
    });
  }

  function bindRetrain() {
    $('#retrainBtn').on('click', function () {
      const $b = $(this);
      S.busy($b, true);
      S.api('POST', BASE + '/retrain').then(function (r) {
        return track(r.task_id, $('#retrainProgress'), $('#retrainMsg'));
      }).then(function () {
        App.toast('success', App.t('local.retrain_done'));
        return Promise.all([loadStatus(), loadVersions(), loadFairness()]);
      }).catch(function (e) {
        if (e && e.task) App.toast('error', App.t('local.retrain_failed') + ': ' + S.errText(e));
      }).finally(function () { S.busy($b, false); });
    });
    $('#autoSave').on('click', function () {
      const every = Number($('#autoEvery').val());
      if (!(every >= 1 && every <= 100000) || Math.floor(every) !== every) { App.toast('warning', App.t('settings.err_range')); $('#autoEvery').trigger('focus'); return; }
      const $b = $(this);
      S.busy($b, true);
      S.api('PUT', BASE + '/auto-retrain', { enabled: $('#autoRetrain').is(':checked'), every: every }).then(function () {
        App.toast('success', App.t('settings.saved'));
      }).finally(function () { S.busy($b, false); });
    });
    $('#versionsBox').on('click', '.v-activate', function () {
      const $b = $(this), id = $b.closest('tr').attr('data-id'), rb = $b.attr('data-rollback') === '1';
      const v = L.versions.filter(function (x) { return String(x.id) === id; })[0];
      App.confirm({ title: App.t(rb ? 'local.rollback_title' : 'local.activate_title', { version: v.version }),
        text: App.t('local.activate_text'), confirmText: App.t(rb ? 'local.rollback' : 'local.activate') }).then(function (ok) {
        if (!ok) return;
        S.busy($b, true);
        S.api('POST', BASE + '/versions/' + encodeURIComponent(id) + '/activate').then(function () {
          App.toast('success', App.t('local.activated', { version: v.version }));
          return Promise.all([loadStatus(), loadVersions()]);
        }).finally(function () { S.busy($b, false); });
      });
    });
  }

  /* ------------------------------------------------------------------ compare with cloud AI */
  function loadJobs() {
    return S.api('GET', '/api/jobs?status=all', null, { noToast: true }).then(function (jobs) {
      const opts = (jobs || []).map(function (j) {
        return '<option value="' + S.esc(j.id) + '">' + S.esc(j.title) + ' (' + S.esc(j.done_count == null ? 0 : j.done_count) + ')</option>';
      });
      $('#compareJob').html(opts.length ? opts.join('') : '<option value="">' + S.esc(App.t('local.compare_nojobs')) + '</option>');
    }).catch(function () { $('#compareJob').html('<option value="">' + S.esc(App.t('local.compare_nojobs')) + '</option>'); });
  }

  function renderCompare(res) {
    const rows = res.rows || [];
    if (!rows.length) { $('#compareResult').html('<p class="text-body-secondary">' + S.esc(App.t('local.compare_empty')) + '</p>'); return; }
    let h = '<div class="d-flex flex-wrap gap-4 mb-3">' +
      metricBox(App.t('local.cmp_mad'), S.fmtNum(res.mean_abs_diff)) +
      metricBox(App.t('local.cmp_corr'), S.fmtNum(res.rank_correlation, 2)) +
      metricBox(App.t('local.cmp_model'), res.cloud_model || '–') + '</div>';
    h += '<div class="table-responsive"><table class="table table-sm align-middle stack-table"><thead><tr>' +
      ['cand', 'local', 'cloud', 'diff', 'local_rec', 'cloud_rec'].map(function (k) { return '<th scope="col">' + S.esc(App.t(`local.cmp_col_${k}`)) + '</th>'; }).join('') + '</tr></thead><tbody>';
    h += rows.map(function (r) {
      const d = r.diff;
      return '<tr><td data-label="' + S.esc(App.t('local.cmp_col_cand')) + '" dir="auto">' + S.esc(r.name || ('#' + r.candidate_id)) + '</td>' +
        '<td data-label="' + S.esc(App.t('local.cmp_col_local')) + '"><span class="fw-semibold ' + App.scoreClass(r.local_score) + '">' + S.esc(App.fmtScore(r.local_score)) + '</span></td>' +
        '<td data-label="' + S.esc(App.t('local.cmp_col_cloud')) + '"><span class="fw-semibold ' + App.scoreClass(r.cloud_score) + '">' + S.esc(App.fmtScore(r.cloud_score)) + '</span></td>' +
        '<td data-label="' + S.esc(App.t('local.cmp_col_diff')) + '">' + S.esc(d == null ? '–' : (d > 0 ? '+' : '') + Number(d).toFixed(1)) + '</td>' +
        '<td data-label="' + S.esc(App.t('local.cmp_col_local_rec')) + '">' + (r.local_rec ? App.recBadge(r.local_rec) : '–') + '</td>' +
        '<td data-label="' + S.esc(App.t('local.cmp_col_cloud_rec')) + '">' + (r.cloud_rec ? App.recBadge(r.cloud_rec) : '–') + '</td></tr>';
    }).join('') + '</tbody></table></div>';
    $('#compareResult').html(h);
  }

  function bindCompare() {
    $('#compareBtn').on('click', function () {
      const jobId = Number($('#compareJob').val());
      if (!jobId) { App.toast('warning', App.t('local.compare_nojobs')); return; }
      const $b = $(this);
      S.busy($b, true);
      $('#compareResult').empty();
      S.api('POST', BASE + '/compare', { job_id: jobId }).then(function (r) {
        return track(r.task_id, $('#compareProgress'), $('#compareMsg'));
      }).then(function (t) {
        renderCompare(t.result || {});
        App.toast('success', App.t('local.compare_done'));
      }).catch(function (e) {
        if (e && e.task) {
          App.toast('error', App.t('local.compare_failed'));
          $('#compareResult').html('<div class="alert alert-danger" dir="auto">' + S.esc(S.errText(e)) + '</div>');
        }
      }).finally(function () { S.busy($b, false); });
    });
  }

  /* ------------------------------------------------------------------ fairness */
  function ensureChart() {
    if (window.Chart) return Promise.resolve();
    return new Promise(function (resolve, reject) {
      $.getScript('/static/vendor/chartjs/chart.umd.min.js').done(resolve).fail(reject);
    });
  }

  function drawBar(key, canvasId, items, horizontal) {
    if (L.charts[key]) { L.charts[key].destroy(); L.charts[key] = null; }
    const $c = $('#' + canvasId), $box = $c.parent();
    $box.siblings('.chart-empty').remove();
    if (!items || !items.length) {
      $c.addClass('d-none');
      $box.after('<p class="chart-empty text-body-secondary small">' + S.esc(App.t('local.fair_nodata')) + '</p>');
      return;
    }
    $c.removeClass('d-none');
    $box.css('height', horizontal ? Math.max(240, items.length * 30 + 60) : 240);
    if (App.chartDefaults) App.chartDefaults();
    const css = getComputedStyle(document.documentElement);
    const color = (css.getPropertyValue('--hr-primary') || '').trim() || '#0d6efd';
    L.charts[key] = new Chart($c[0].getContext('2d'), {
      type: 'bar',
      data: {
        labels: items.map(function (i) { return i.label + ' (n=' + i.n + ')'; }),
        datasets: [{ label: App.t('local.fair_mean'), data: items.map(function (i) { return i.mean; }), backgroundColor: color, borderRadius: 4 }]
      },
      options: {
        indexAxis: horizontal ? 'y' : 'x', responsive: true, maintainAspectRatio: false,
        scales: horizontal ? { x: { min: 0, max: 100 } } : { y: { min: 0, max: 100 } },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { afterLabel: function (ctx) { const it = items[ctx.dataIndex]; return it.std == null ? '' : App.t('local.fair_std') + ': ' + Number(it.std).toFixed(1); } } }
        }
      }
    });
  }

  function labelLang(l) { const k = `local.lang_${l}`; const v = App.t(k); return v === k ? l : v; }

  function renderFairness(f) {
    L.fair = f;
    const byLang = (f.by_cv_language || []).map(function (i) { return $.extend({}, i, { label: labelLang(i.label) }); });
    ensureChart().then(function () {
      drawBar('job', 'fairJobChart', f.by_job_type || [], true);
      drawBar('lang', 'fairLangChart', byLang, false);
    }).catch(function () { App.toast('error', App.t('settings.err_generic')); });
    const w = f.warnings || [];
    $('#fairWarnings').html(w.length ? w.map(function (x) {
      return '<li class="alert alert-warning py-2 d-flex gap-2"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i><span dir="auto">' + S.esc(x) + '</span></li>';
    }).join('') : '<li class="alert alert-success py-2 mb-0"><i class="bi bi-check-circle me-1" aria-hidden="true"></i>' + S.esc(App.t('local.fair_ok')) + '</li>');
  }

  function loadFairness() {
    return S.api('GET', BASE + '/fairness', null, { noToast: true }).then(renderFairness).catch(function (e) {
      if (!(e && e.status === 503)) App.toast('error', S.errText(e));
    });
  }

  /* ------------------------------------------------------------------ import / export */
  function download(url, $b) {
    S.busy($b, true);
    fetch(url, { credentials: 'same-origin' }).then(function (resp) {
      if (!resp.ok) return resp.json().catch(function () { return {}; }).then(function (j) { throw { error: j.error || resp.statusText }; });
      const cd = resp.headers.get('Content-Disposition') || '';
      const m = /filename="?([^";]+)"?/.exec(cd);
      return resp.blob().then(function (blob) {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = m ? m[1] : 'download';
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
        App.toast('success', App.t('local.download_ok'));
      });
    }).catch(function (e) { App.toast('error', S.errText(e)); }).finally(function () { S.busy($b, false); });
  }

  function bindData() {
    $('#exportTraining, #exportModel').on('click', function (ev) { ev.preventDefault(); download($(this).attr('href'), $(this)); });
    $('#importBtn').on('click', function () {
      const f = $('#importFile')[0].files[0];
      if (!f) { App.toast('warning', App.t('local.import_pick')); $('#importFile').trigger('focus'); return; }
      if (f.size > 20 * 1024 * 1024) { App.toast('error', App.t('local.import_too_big')); return; }
      const fd = new FormData();
      fd.append('file', f);
      const $b = $(this);
      S.busy($b, true);
      S.api('POST', BASE + '/import-training', fd).then(function (r) {
        App.toast('success', App.t('local.import_done', { imported: r.imported, skipped: r.skipped }));
        $('#importFile').val('');
        loadStatus();
      }).finally(function () { S.busy($b, false); });
    });
  }

  /* ------------------------------------------------------------------ init */
  S.tabs.local = function () {
    loadStatus().then(function () {
      if (!L.available) return;
      loadVersions();
      loadFairness();
    });
    loadJobs();
    bindRetrain();
    bindCompare();
    bindData();
    $('#localRefresh').on('click', function () { loadStatus().then(function () { if (L.available) loadVersions(); }); });
    $('#fairRefresh').on('click', loadFairness);
    $(document).on('app:theme-changed', function () { if (L.fair && $('#pane-local').hasClass('active')) renderFairness(L.fair); });
  };
})(jQuery);
