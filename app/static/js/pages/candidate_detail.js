/* Candidate detail page: header, radar, skills, mistakes, red flags, source text + preview, HR actions. */
(function () {
  'use strict';
  var $root = $('#cand-page');
  if (!$root.length) { return; }

  var candId = Number($root.data('candidate-id'));
  var STATIC = String($root.data('static') || '/static/');
  var SCORE_KEYS = ['skills', 'experience', 'education', 'languages', 'cv_quality'];
  var SEV_RANK = { high: 3, medium: 2, low: 1 };
  var PENDING = ['queued', 'extracting', 'analyzing'];
  var STEPS = ['queued', 'extracting', 'analyzing', 'done'];

  var esc = function (s) { return App.escape(s == null ? '' : String(s)); };
  var t = function (k, p) { return App.t(k, p); };
  var te = function (k, p) { return esc(App.t(k, p)); };

  var c = null;
  var radar = null;
  var poller = null;
  var pollBusy = false;
  var reportedFlags = new Set();
  var textStatus = null;
  var previewDone = false;
  var rawText = '';

  /* ---------- local helpers ---------- */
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
  function withAlpha(color, a) {
    color = String(color || '').trim();
    var m = /^#([0-9a-f]{6})$/i.exec(color);
    if (m) {
      var n = parseInt(m[1], 16);
      return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
    }
    m = /^rgb\(([^)]+)\)$/i.exec(color);
    if (m) { return 'rgba(' + m[1] + ',' + a + ')'; }
    return color || 'rgba(37,99,235,' + a + ')';
  }
  function cssVar(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (v && v.trim()) || fallback;
  }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function hasNum(v) { return v !== null && v !== undefined && v !== '' && isFinite(Number(v)); }
  function isEmail(s) { return /^[^\s@<>"']+@[^\s@<>"']+\.[^\s@<>"']+$/.test(s || ''); }

  /* ---------- loading ---------- */
  function fetchCandidate() {
    return App.api('GET', '/api/candidates/' + candId, null, { silent: true });
  }

  function showError() {
    $('#candLoading').addClass('d-none');
    $('#candMain').addClass('d-none');
    $('#candError').removeClass('d-none').html(App.emptyState({
      icon: 'bi-exclamation-triangle', title: t('cand.load_error'), text: t('cand.load_error_text'),
      ctaHref: '/jobs', ctaIcon: 'briefcase', ctaText: t('job.breadcrumb')
    }));
  }

  function load() {
    return fetchCandidate().then(function (data) {
      c = data;
      render();
    }).catch(showError);
  }

  /* ---------- rendering ---------- */
  function candName() {
    var a = c.analysis;
    return (a && a.candidate && a.candidate.full_name) || c.original_name || ('#' + c.id);
  }

  function render() {
    var a = c.analysis;
    var done = c.status === 'done' && a;
    $('#candLoading').addClass('d-none');
    $('#candError').addClass('d-none');
    $('#candMain').removeClass('d-none');

    var name = candName();
    document.title = name + ' \u00b7 ' + t('common.app_name');
    $('#candCrumb').text(name);
    $('#candCrumbJob').html(c.job ? '<a href="/jobs/' + c.job.id + '">' + esc(c.job.title) + '</a>' : '');

    renderHeader(a);
    renderPipeline();
    $('#analysisCol').toggleClass('d-none', !done);
    if (done) {
      renderAnalysis(a);
    }
    renderHrPanel();
    renderSource();
    syncPolling();
  }

  function renderHeader(a) {
    var info = (a && a.candidate) || {};
    var done = c.status === 'done' && a;
    var contact = [];
    if (info.email) {
      contact.push('<span class="cand-contact-item"><i class="bi bi-envelope" aria-hidden="true"></i> ' +
        (isEmail(info.email) ? '<a href="mailto:' + esc(info.email) + '" dir="ltr">' + esc(info.email) + '</a>' : '<span dir="auto">' + esc(info.email) + '</span>') + '</span>');
    }
    if (info.phone) { contact.push('<span class="cand-contact-item"><i class="bi bi-telephone" aria-hidden="true"></i> <span dir="ltr">' + esc(info.phone) + '</span></span>'); }
    if (info.location) { contact.push('<span class="cand-contact-item"><i class="bi bi-geo-alt" aria-hidden="true"></i> <span dir="auto">' + esc(info.location) + '</span></span>'); }

    var meta = [];
    if (done) {
      meta.push(App.recBadge(a.recommendation));
      meta.push('<span class="badge text-bg-light border">' + te('cand.confidence', { n: Math.round(num(a.confidence)) }) + '</span>');
    }
    meta.push(App.hrBadge(c.hr_status || 'new'));
    if (c.status !== 'done') { meta.push(App.statusBadge(c.status)); }
    if (c.rank && c.total_done) { meta.push('<span class="badge text-bg-light border"><i class="bi bi-trophy" aria-hidden="true"></i> ' + te('cand.rank', { rank: c.rank, total: c.total_done }) + '</span>'); }
    if (c.provider || c.model_used) {
      meta.push('<span class="badge text-bg-light border" dir="ltr"><i class="bi bi-cpu" aria-hidden="true"></i> ' + esc([c.provider, c.model_used].filter(Boolean).join(' / ')) + '</span>');
    }
    if (c.analysis_lang) { meta.push('<span class="badge text-bg-light border"><i class="bi bi-translate" aria-hidden="true"></i> ' + te('cand.analysis_lang', { lang: t('cand.lang.' + c.analysis_lang) }) + '</span>'); }
    if (a && a.detected_cv_language) { meta.push('<span class="badge text-bg-light border"><i class="bi bi-file-earmark-text" aria-hidden="true"></i> ' + te('cand.cv_lang', { lang: t('cand.lang.' + a.detected_cv_language) }) + '</span>'); }

    var effective = hasNum(c.score) ? num(c.score) : null;
    var color = effective === null ? cssVar('--hr-muted', '#6c757d') : App.scoreColor(effective);
    var hasHr = hasNum(c.hr_score);
    var scoreHtml =
      '<div class="score-block">' +
      '<div class="score-ring" style="--p:' + (effective === null ? 0 : Math.min(100, effective)) + ';--c:' + color + '" role="img" aria-label="' + te('cand.score.overall') + ': ' + esc(App.fmtScore(effective)) + '">' +
      '<div class="score-ring-inner"><span class="score-ring-num" style="color:' + color + '">' + esc(effective === null ? '–' : App.fmtScore(effective)) + '</span><span class="score-ring-sub">' + te('cand.score.overall') + '</span></div></div>' +
      '<dl class="score-split mb-0">' +
      '<div><dt>' + te('cand.score.ai') + '</dt><dd>' + esc(hasNum(c.ai_score) ? App.fmtScore(c.ai_score) : '–') + '</dd></div>' +
      '<div><dt>' + te('cand.score.hr') + '</dt><dd>' + esc(hasHr ? App.fmtScore(c.hr_score) : '–') + '</dd></div>' +
      '</dl>' +
      (hasHr && c.hr_score_reason ? '<div class="small text-muted mt-1" dir="auto"><i class="bi bi-chat-left-text" aria-hidden="true"></i> ' + te('cand.score.hr_reason') + ': ' + esc(c.hr_score_reason) + '</div>' : '') +
      '</div>';

    var html = '<div class="row g-3 align-items-center">' +
      '<div class="col-12 col-lg-8">' +
      '<h1 id="candName" class="h3 mb-1" dir="auto">' + esc(candName()) + '</h1>' +
      (info.current_title ? '<div class="text-muted mb-2" dir="auto">' + esc(info.current_title) + '</div>' : '') +
      (contact.length ? '<div class="cand-contact mb-2">' + contact.join('') + '</div>' : '') +
      '<div class="small mb-2">' +
      (c.job ? '<a href="/jobs/' + c.job.id + '"><i class="bi bi-briefcase" aria-hidden="true"></i> ' + esc(c.job.title) + '</a> &middot; ' : '') +
      '<span class="text-muted" dir="auto"><i class="bi bi-paperclip" aria-hidden="true"></i> ' + esc(c.original_name) + '</span></div>' +
      '<div class="d-flex flex-wrap align-items-center gap-2">' + meta.join('') + '</div>' +
      '</div>' +
      '<div class="col-12 col-lg-4">' + scoreHtml + '</div></div>';
    $('#candHeader').html(html);
  }

  /* pipeline */
  function renderPipeline() {
    var st = c.status;
    if (st === 'done') { $('#pipelineCard').addClass('d-none'); return; }
    $('#pipelineCard').removeClass('d-none');
    var idx = STEPS.indexOf(st);
    var steps = STEPS.map(function (s, i) {
      var cls = st === 'failed' ? '' : (i < idx ? 'is-past' : (i === idx ? 'is-current' : ''));
      return '<li class="pipe-step ' + cls + '"><span class="pipe-dot" aria-hidden="true"></span><span>' + te('job.queue.' + s) + '</span></li>';
    }).join('');
    var p = Math.max(0, Math.min(100, num(c.progress)));
    var html = '<ol class="pipe-steps list-unstyled">' + steps + '</ol>';
    if (st === 'failed') {
      html += '<div class="alert alert-danger d-flex flex-wrap align-items-center gap-2 mb-0" role="alert">' +
        '<div class="flex-grow-1"><strong>' + te('job.queue.failed') + '</strong><div class="small" dir="auto">' + esc(c.error || t('job.queue.unknown_error')) + '</div></div>' +
        '<button type="button" id="btnRetry" class="btn btn-danger tap-target"><i class="bi bi-arrow-clockwise" aria-hidden="true"></i> ' + te('job.queue.retry') + '</button></div>';
    } else {
      html += '<div class="progress" role="progressbar" aria-valuenow="' + p + '" aria-valuemin="0" aria-valuemax="100" aria-label="' + te('cand.pipeline.title') + '">' +
        '<div class="progress-bar progress-bar-striped progress-bar-animated" style="width:' + p + '%"></div></div>' +
        '<div class="small text-muted mt-2">' + te('cand.pipeline.wait') + '</div>';
    }
    $('#pipelineBody').html(html);
  }

  /* analysis */
  function renderAnalysis(a) {
    $('#summaryText').text(a.summary || '');
    $('#summaryCard').toggleClass('d-none', !a.summary);

    // sub scores + radar
    var sub = a.sub_scores || {};
    $('#subScoreList').html(SCORE_KEYS.map(function (k) {
      var v = num(sub[k]);
      return '<div class="sub-row"><div class="d-flex justify-content-between small"><span>' + te('cand.sub.' + k) + '</span><strong>' + esc(App.fmtScore(v)) + '</strong></div>' +
        '<div class="progress sub-bar" role="progressbar" aria-valuenow="' + v + '" aria-valuemin="0" aria-valuemax="100" aria-label="' + te('cand.sub.' + k) + '">' +
        '<div class="progress-bar" style="width:' + v + '%;background-color:' + App.scoreColor(v) + '"></div></div></div>';
    }).join(''));
    drawRadar(sub);

    var none = '<span class="text-muted small">' + te('cand.none') + '</span>';
    $('#matchedSkills').html((a.matched_skills || []).map(function (s) {
      return '<span class="chip chip-match" dir="auto"><i class="bi bi-check-lg" aria-hidden="true"></i> ' + esc(s) + '</span>';
    }).join('') || none);
    $('#missingSkills').html((a.missing_required_skills || []).map(function (s) {
      return '<span class="chip chip-missing" dir="auto"><i class="bi bi-x-lg" aria-hidden="true"></i> ' + esc(s) + '</span>';
    }).join('') || '<span class="text-success small"><i class="bi bi-check-circle" aria-hidden="true"></i> ' + te('cand.skills.none_missing') + '</span>');

    $('#strengthsList').html((a.strengths || []).map(function (s) { return '<li dir="auto">' + esc(s) + '</li>'; }).join('') || '<li class="text-muted">' + te('cand.none') + '</li>');
    $('#weaknessesList').html((a.weaknesses || []).map(function (s) { return '<li dir="auto">' + esc(s) + '</li>'; }).join('') || '<li class="text-muted">' + te('cand.none') + '</li>');

    // mistakes
    var ms = a.mistakes || [];
    $('#mistakesCount').text(ms.length);
    $('#mistakesList').html(ms.length ? ms.map(function (m) {
      return '<div class="mistake-item"><div class="d-flex flex-wrap align-items-start gap-2">' +
        '<span class="badge text-bg-secondary">' + te('mistake.' + m.type) + '</span>' +
        '<span class="flex-grow-1" dir="auto">' + esc(m.detail) + '</span></div>' +
        (m.location_in_cv ? '<div class="small text-muted mt-1"><i class="bi bi-geo-alt" aria-hidden="true"></i> <code dir="auto">' + esc(m.location_in_cv) + '</code></div>' : '') +
        '</div>';
    }).join('') : '<div class="text-success"><i class="bi bi-check-circle" aria-hidden="true"></i> ' + te('cand.mistakes.none') + '</div>');

    // red flags (display sorted by severity, but keep the original index for feedback)
    var flags = (a.red_flags || []).map(function (f, i) { return { f: f, i: i }; });
    flags.sort(function (x, y) { return (SEV_RANK[y.f.severity] || 0) - (SEV_RANK[x.f.severity] || 0) || x.i - y.i; });
    $('#flagsCount').text(flags.length);
    $('#flagsList').html(flags.length ? flags.map(function (o) {
      var f = o.f;
      var reported = reportedFlags.has(o.i);
      return '<article class="flag-item flag-sev-' + esc(f.severity) + '" data-index="' + o.i + '">' +
        '<div class="d-flex flex-wrap align-items-center gap-2 mb-1"><strong>' + te('flag.' + f.category) + '</strong>' + App.sevBadge(f.severity) + '</div>' +
        '<p class="mb-2" dir="auto">' + esc(f.detail) + '</p>' +
        (f.evidence_quote ? '<blockquote class="flag-quote mb-2" dir="auto">' + esc(f.evidence_quote) + '</blockquote>' : '') +
        (f.suggested_interview_question ? '<div class="flag-question mb-2"><i class="bi bi-chat-quote" aria-hidden="true"></i> <strong>' + te('cand.flags.question') + ':</strong> <span dir="auto">' + esc(f.suggested_interview_question) + '</span></div>' : '') +
        '<button type="button" class="btn btn-outline-secondary btn-sm tap-target" data-flag-wrong="' + o.i + '"' + (reported ? ' disabled' : '') + '>' +
        '<i class="bi ' + (reported ? 'bi-check2' : 'bi-hand-thumbs-down') + '" aria-hidden="true"></i> ' + te(reported ? 'cand.flags.reported' : 'cand.flags.wrong') + '</button>' +
        '</article>';
    }).join('') : '<div class="text-success"><i class="bi bi-check-circle" aria-hidden="true"></i> ' + te('cand.flags.none') + '</div>');
  }

  function drawRadar(sub) {
    ensureChart().then(function () {
      App.chartDefaults();
      var canvas = document.getElementById('radarChart');
      if (!canvas) { return; }
      if (radar) { radar.destroy(); radar = null; }
      var primary = cssVar('--hr-primary', '#2563eb');
      radar = new window.Chart(canvas.getContext('2d'), {
        type: 'radar',
        data: {
          labels: SCORE_KEYS.map(function (k) { return t('cand.sub.' + k); }),
          datasets: [{
            label: t('cand.breakdown'),
            data: SCORE_KEYS.map(function (k) { return num(sub[k]); }),
            borderColor: primary,
            backgroundColor: withAlpha(primary, 0.2),
            pointBackgroundColor: primary,
            borderWidth: 2
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: { r: { min: 0, max: 100, ticks: { stepSize: 20, backdropColor: 'transparent' } } },
          plugins: { legend: { display: false } }
        }
      });
    }).catch(function () {});
  }

  /* HR panel */
  function renderHrPanel() {
    var st = c.hr_status || 'new';
    $('[data-hr]').each(function () {
      var on = $(this).data('hr') === st;
      $(this).toggleClass('active', on).attr('aria-pressed', on ? 'true' : 'false');
    });
    var $notes = $('#notesInput');
    if (!$notes.is(':focus')) { $notes.val(c.notes || ''); }
    var done = c.status === 'done';
    $('#adjustBox').toggleClass('d-none', !done);
    var hasHr = hasNum(c.hr_score);
    if (!$('#adjScore').is(':focus')) { $('#adjScore').val(hasHr ? c.hr_score : ''); }
    if (!$('#adjReason').is(':focus')) { $('#adjReason').val(hasHr ? (c.hr_score_reason || '') : ''); }
    $('#btnAdjustClear').toggleClass('d-none', !hasHr);
    var $r = $('#btnReport');
    $r.attr('href', '/api/candidates/' + candId + '/report.pdf?lang=' + encodeURIComponent(App.lang));
    $r.toggleClass('disabled', !done).attr('aria-disabled', done ? 'false' : 'true');
  }

  function postAction(method, url, body, okKey, okParams) {
    return App.api(method, url, body).then(function (res) {
      App.toast('success', t(okKey, okParams));
      return res;
    });
  }

  function bindHr() {
    $(document).on('click', '[data-hr]', function () {
      var st = String($(this).data('hr'));
      postAction('POST', '/api/candidates/' + candId + '/status', { hr_status: st }, 'cand.hr.status_done', { status: t('hr.' + st) })
        .then(load).catch(function () {});
    });

    $('#btnSaveNotes').on('click', function () {
      postAction('POST', '/api/candidates/' + candId + '/notes', { notes: $('#notesInput').val() }, 'cand.hr.notes_saved')
        .then(function () { c.notes = $('#notesInput').val(); }).catch(function () {});
    });

    $('#btnAdjust').on('click', function () {
      var raw = String($('#adjScore').val()).trim();
      var score = parseFloat(raw);
      var reason = $.trim($('#adjReason').val());
      var $score = $('#adjScore');
      var $reason = $('#adjReason');
      $score.removeClass('is-invalid');
      $reason.removeClass('is-invalid');
      if (raw === '' || isNaN(score) || score < 0 || score > 100) {
        $score.addClass('is-invalid').trigger('focus');
        App.toast('error', t('cand.hr.adjust_bad_score'));
        return;
      }
      if (!reason) {
        $reason.addClass('is-invalid').trigger('focus');
        $('#adjError').text(t('cand.hr.adjust_need_reason'));
        App.toast('error', t('cand.hr.adjust_need_reason'));
        return;
      }
      postAction('POST', '/api/candidates/' + candId + '/score-adjust', { score: score, reason: reason }, 'cand.hr.adjust_done')
        .then(load).catch(function () {});
    });

    $('#btnAdjustClear').on('click', function () {
      postAction('POST', '/api/candidates/' + candId + '/score-adjust', { clear: true }, 'cand.hr.adjust_cleared')
        .then(load).catch(function () {});
    });

    $('#btnReanalyze').on('click', function () {
      App.confirm({ title: t('cand.reanalyze.title'), text: t('cand.reanalyze.text'), confirmText: t('cand.reanalyze.confirm'), danger: false }).then(function (ok) {
        if (!ok) { return; }
        return postAction('POST', '/api/candidates/' + candId + '/reanalyze', {}, 'cand.reanalyze.done').then(load);
      }).catch(function () {});
    });

    $(document).on('click', '#btnRetry', function () {
      var $b = $(this).prop('disabled', true);
      postAction('POST', '/api/candidates/' + candId + '/retry', {}, 'job.queue.retry_done').then(load).catch(function () { $b.prop('disabled', false); });
    });

    $('#btnReport').on('click', function (e) {
      if (c && c.status !== 'done') { e.preventDefault(); }
    });

    $('#btnDelete').on('click', function () {
      App.confirm({ title: t('cand.delete.title'), text: t('cand.delete.text'), confirmText: t('cand.delete.confirm'), danger: true }).then(function (ok) {
        if (!ok) { return; }
        return App.api('DELETE', '/api/candidates/' + candId).then(function () {
          App.toast('success', t('cand.delete.done'));
          window.setTimeout(function () { window.location.href = c && c.job ? '/jobs/' + c.job.id : '/jobs'; }, 600);
        });
      }).catch(function () {});
    });

    $('#btnMissedMistake').on('click', function () {
      App.prompt({ title: t('cand.mistakes.report_title'), input: 'textarea', label: t('cand.mistakes.report_label'), required: true }).then(function (v) {
        if (v === null || v === undefined || !String(v).trim()) { return; }
        return postAction('POST', '/api/candidates/' + candId + '/feedback', { type: 'mistake_missed', detail: String(v).trim() }, 'cand.mistakes.report_done');
      }).catch(function () {});
    });

    $(document).on('click', '[data-flag-wrong]', function () {
      var idx = Number($(this).data('flag-wrong'));
      var $b = $(this).prop('disabled', true);
      postAction('POST', '/api/candidates/' + candId + '/feedback', { type: 'flag_wrong', index: idx }, 'cand.flags.wrong_done').then(function () {
        reportedFlags.add(idx);
        $b.html('<i class="bi bi-check2" aria-hidden="true"></i> ' + te('cand.flags.reported'));
      }).catch(function () { $b.prop('disabled', false); });
    });
  }

  /* ---------- source: text + preview ---------- */
  function renderSource() {
    renderPreview();
    if (c.status === 'queued' || textStatus === c.status) {
      if (c.status === 'queued' && textStatus === null) { $('#rawText').text(t('cand.source.no_text')); }
      return;
    }
    textStatus = c.status;
    App.api('GET', '/api/candidates/' + candId + '/text', null, { silent: true }).then(function (r) {
      rawText = (r && r.text) || '';
      $('#rawText').text(rawText || t('cand.source.no_text'));
      renderOcrMeta((r && r.ocr_meta) || c.ocr_meta || {});
    }).catch(function () {
      $('#rawText').text(t('cand.source.no_text'));
      renderOcrMeta(c.ocr_meta || {});
    });
  }

  function renderOcrMeta(m) {
    var items = [];
    if (m.method) { items.push(te('cand.ocr.method') + ': <strong>' + esc(m.method) + '</strong>'); }
    if (m.confidence !== null && m.confidence !== undefined && isFinite(Number(m.confidence))) { items.push(te('cand.ocr.confidence') + ': <strong>' + esc(Math.round(Number(m.confidence))) + '%</strong>'); }
    var pages = m.page_count !== undefined ? m.page_count : m.pages;
    if (pages !== undefined && pages !== null) { items.push(te('cand.ocr.pages') + ': <strong>' + esc(pages) + '</strong>'); }
    var vision = m.vision_used !== undefined ? m.vision_used : m.needs_vision;
    if (vision !== undefined && vision !== null) { items.push(te('cand.ocr.vision') + ': <strong>' + te(vision ? 'cand.yes' : 'cand.no') + '</strong>'); }
    var warn = (m.warnings || []).map(function (w) { return '<div class="text-warning-emphasis" dir="auto"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> ' + esc(w) + '</div>'; }).join('');
    $('#ocrMeta').html(items.length || warn ? '<span class="ocr-meta-items">' + items.join(' &middot; ') + '</span>' + warn : '');
  }

  function renderPreview() {
    if (previewDone) { return; }
    previewDone = true;
    var url = '/api/candidates/' + candId + '/file';
    var type = String(c.file_type || '').toLowerCase();
    var mime = String(c.mime || '').toLowerCase();
    var html;
    var isImg = /^(jpg|jpeg|png|webp|gif)$/.test(type) || (/^image\/(jpeg|png|webp|gif)$/.test(mime));
    if (type === 'pdf' || mime === 'application/pdf') {
      html = '<iframe class="file-frame" src="' + url + '" title="' + te('cand.source.file') + '"></iframe>';
    } else if (isImg) {
      html = '<img class="img-fluid file-img" src="' + url + '" alt="' + esc(t('cand.source.file') + ': ' + (c.original_name || '')) + '">';
    } else {
      html = '<div class="text-center p-4"><i class="bi bi-file-earmark-word display-4 text-muted" aria-hidden="true"></i><p class="mt-2">' + te('cand.source.no_preview') + '</p></div>';
    }
    html += '<div class="mt-2"><a class="btn btn-outline-secondary btn-sm tap-target" href="' + url + '" download><i class="bi bi-download" aria-hidden="true"></i> ' + te('cand.source.download') + '</a></div>';
    $('#filePreview').html(html);
  }

  function bindSource() {
    $('.src-tabs').on('click', '[data-pane]', function () {
      var pane = $(this).data('pane');
      $('.src-tabs [data-pane]').removeClass('active').attr('aria-selected', 'false');
      $(this).addClass('active').attr('aria-selected', 'true');
      $('.src-pane').removeClass('active');
      $('#' + pane).addClass('active');
    });
    $('#btnCopyText').on('click', function () {
      var text = rawText || $('#rawText').text();
      var done = function () { App.toast('success', t('cand.source.copied')); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(function () { fallbackCopy(text); done(); });
      } else {
        fallbackCopy(text);
        done();
      }
    });
  }

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.insetBlockStart = '-1000px';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
  }

  /* ---------- polling while not done ---------- */
  function syncPolling() {
    var pending = PENDING.indexOf(c.status) !== -1;
    if (pending && !poller) {
      poller = App.poll(pollTick, 2500);
    } else if (!pending && poller) {
      poller.stop();
      poller = null;
    }
  }

  function pollTick() {
    if (pollBusy) { return; }
    pollBusy = true;
    fetchCandidate().then(function (data) {
      var changedStatus = data.status !== c.status;
      c = data;
      if (changedStatus && (data.status === 'done' || data.status === 'failed')) {
        render();
      } else {
        renderPipeline();
        renderHeader(c.analysis);
        syncPolling();
      }
    }).catch(function () {}).then(function () { pollBusy = false; });
  }

  /* ---------- boot ---------- */
  App.onReady(function () {
    App.applyI18n();
    bindHr();
    bindSource();
    $(document).on('app:theme-changed', function () {
      if (c && c.analysis) {
        drawRadar(c.analysis.sub_scores || {});
        renderHeader(c.analysis);
      }
    });
    load();
  });
})();
