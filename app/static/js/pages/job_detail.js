/* Job detail page: header, multi-file upload, live queue, leaderboard (DataTables + mobile cards). */
(function () {
  'use strict';
  var $root = $('#job-page');
  if (!$root.length) { return; }

  var jobId = Number($root.data('job-id'));
  var STATIC = String($root.data('static') || '/static/');
  var MAX_PARALLEL = 3;
  var MAX_COMPARE = 4;
  var POLL_MS = 2500;
  var ALLOWED_EXT = ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'docx'];
  var KNOWN_REASONS = ['too_large', 'empty', 'unsupported_type', 'corrupt', 'duplicate'];
  var SCORE_KEYS = ['skills', 'experience', 'education', 'languages', 'cv_quality'];
  var REC_ORDER = { strong_hire: 4, interview: 3, maybe: 2, reject: 1 };
  var SEV_RANK = { none: 0, low: 1, medium: 2, high: 3 };

  var esc = function (s) { return App.escape(s == null ? '' : String(s)); };
  var t = function (k, p) { return App.t(k, p); };
  var te = function (k, p) { return esc(App.t(k, p)); };

  var job = null;
  var maxMb = 15;
  var rows = [];
  var selected = new Set();
  var dt = null;
  var lbSeq = 0;
  var lbLoadedOnce = false;
  var poller = null;
  var tickBusy = false;
  var lastSig = null;
  var pendingCount = 0;
  var uploadQueue = [];
  var uploading = 0;
  var uploadSeq = 0;
  var uploadedOk = 0;

  /* ---------- local helpers (libs may not be preloaded by base.html) ---------- */
  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  function ensureDataTables() {
    if ($.fn && $.fn.DataTable) { return Promise.resolve(); }
    return loadScript(STATIC + 'vendor/datatables/dataTables.min.js')
      .then(function () { return loadScript(STATIC + 'vendor/datatables/dataTables.bootstrap5.min.js'); });
  }
  function debounce(fn, ms) {
    var h = null;
    return function () {
      var a = arguments, self = this;
      clearTimeout(h);
      h = setTimeout(function () { fn.apply(self, a); }, ms);
    };
  }
  function fmtSize(bytes) {
    if (bytes < 1024) { return bytes + ' B'; }
    if (bytes < 1048576) { return (bytes / 1024).toFixed(0) + ' KB'; }
    return (bytes / 1048576).toFixed(1) + ' MB';
  }
  function scoreNum(v) { var n = Number(v); return isFinite(n) ? n : 0; }

  /* ---------- job header ---------- */
  function loadJob() {
    return App.api('GET', '/api/jobs/' + jobId, null, { silent: true }).then(function (j) {
      job = j;
      renderHeader();
    }).catch(function () {
      $('#jobHeaderBody').html(App.emptyState({
        icon: 'bi-exclamation-triangle', title: t('job.load_error'), text: '',
        ctaHref: '/jobs', ctaIcon: 'briefcase', ctaText: t('job.breadcrumb')
      }));
    });
  }

  function chips(list, cls) {
    return (list || []).map(function (s) { return '<span class="chip ' + cls + '" dir="auto">' + esc(s) + '</span>'; }).join('');
  }

  function renderHeader() {
    var j = job;
    document.title = (j.title || '') + ' \u00b7 ' + t('common.app_name');
    $('#jobCrumb').text(j.title || '');
    var meta = [];
    if (j.department) { meta.push('<span class="job-meta-item"><i class="bi bi-building" aria-hidden="true"></i> ' + esc(j.department) + '</span>'); }
    if (j.location) { meta.push('<span class="job-meta-item"><i class="bi bi-geo-alt" aria-hidden="true"></i> ' + esc(j.location) + '</span>'); }
    if (j.employment_type) { meta.push('<span class="job-meta-item"><i class="bi bi-briefcase" aria-hidden="true"></i> ' + te('emp.' + j.employment_type) + '</span>'); }
    meta.push('<span class="job-meta-item"><i class="bi bi-clock-history" aria-hidden="true"></i> ' + te('job.years', { n: j.required_years || 0 }) + '</span>');
    if (j.education_req) { meta.push('<span class="job-meta-item"><i class="bi bi-mortarboard" aria-hidden="true"></i> ' + te('edu.' + j.education_req) + '</span>'); }

    var weights = j.weights || {};
    var wHtml = SCORE_KEYS.map(function (k) {
      var w = scoreNum(weights[k]);
      return '<div class="weight-row"><span class="weight-label">' + te('cand.sub.' + k) + '</span>' +
        '<div class="progress weight-bar" role="progressbar" aria-valuenow="' + w + '" aria-valuemin="0" aria-valuemax="100" aria-label="' + te('cand.sub.' + k) + '">' +
        '<div class="progress-bar" style="width:' + w + '%"></div></div><span class="weight-val">' + w + '%</span></div>';
    }).join('');

    var html = '<div class="d-flex flex-wrap align-items-start justify-content-between gap-2">' +
      '<h1 class="h3 mb-1" dir="auto">' + esc(j.title) + '</h1>' +
      (j.status === 'archived' ? '<span class="badge text-bg-secondary">' + te('job.archived') + '</span>' : '') + '</div>' +
      '<div class="job-meta mb-3">' + meta.join('') + '</div>' +
      '<div class="row g-3">' +
      '<div class="col-12 col-lg-7">' +
      '<div class="mb-2"><div class="job-sec-title">' + te('job.required_skills') + '</div><div class="chip-row">' + (chips(j.required_skills, 'chip-req') || '<span class="text-muted small">–</span>') + '</div></div>' +
      '<div class="mb-2"><div class="job-sec-title">' + te('job.nice_skills') + '</div><div class="chip-row">' + (chips(j.nice_skills, 'chip-nice') || '<span class="text-muted small">–</span>') + '</div></div>' +
      '<div class="mb-2"><div class="job-sec-title">' + te('job.languages') + '</div><div class="chip-row">' + (chips(j.languages_req, 'chip-lang') || '<span class="text-muted small">–</span>') + '</div></div>' +
      (j.description ? '<details class="job-desc mt-2"><summary>' + te('job.description') + '</summary><p class="mb-0 mt-2" dir="auto">' + esc(j.description) + '</p></details>' : '') +
      '</div>' +
      '<div class="col-12 col-lg-5"><div class="job-sec-title">' + te('job.weights') + '</div>' + wHtml + '</div></div>';
    $('#jobHeaderBody').html(html);
    $('#btnArchiveLabel').text(t(j.status === 'archived' ? 'job.action.unarchive' : 'job.action.archive'));
  }

  function bindHeaderActions() {
    $('#btnReanalyze').on('click', function () {
      App.confirm({
        title: t('job.reanalyze.title'), text: t('job.reanalyze.text'), confirmText: t('job.reanalyze.confirm'), danger: false
      }).then(function (ok) {
        if (!ok) { return; }
        return App.api('POST', '/api/jobs/' + jobId + '/reanalyze', {}).then(function (r) {
          App.toast('success', t('job.reanalyze.done', { n: (r && r.queued) || 0 }));
          startPolling();
        });
      }).catch(function () {});
    });

    $('#btnPurge').on('click', function () {
      App.confirm({
        title: t('job.purge.title'), text: t('job.purge.text'), confirmText: t('job.purge.confirm'), danger: true
      }).then(function (ok) {
        if (!ok) { return; }
        return App.api('POST', '/api/jobs/' + jobId + '/purge', {}).then(function (r) {
          App.toast('success', t('job.purge.done', { n: (r && r.removed) || 0 }));
          selected.clear();
          lastSig = null;
          loadLeaderboard();
          tick();
        });
      }).catch(function () {});
    });

    $('#btnArchive').on('click', function () {
      if (!job) { return; }
      var archiving = job.status !== 'archived';
      App.confirm({
        title: t(archiving ? 'job.archive.title' : 'job.unarchive.title'),
        text: t(archiving ? 'job.archive.text' : 'job.unarchive.text'),
        confirmText: t(archiving ? 'job.action.archive' : 'job.action.unarchive'),
        danger: false
      }).then(function (ok) {
        if (!ok) { return; }
        return App.api('POST', '/api/jobs/' + jobId + '/archive', { archived: archiving }).then(function () {
          App.toast('success', t(archiving ? 'job.archive.done' : 'job.unarchive.done'));
          return loadJob();
        });
      }).catch(function () {});
    });

    $('#btnRetryFailed').on('click', function () {
      App.api('POST', '/api/jobs/' + jobId + '/reanalyze', { only_failed: true }).then(function (r) {
        App.toast('success', t('job.reanalyze.done', { n: (r && r.queued) || 0 }));
        startPolling();
      }).catch(function () {});
    });

    $(document).on('click', '.js-compare-btn', function () {
      if (selected.size < 2 || selected.size > MAX_COMPARE) { return; }
      window.location.href = '/jobs/' + jobId + '/compare?ids=' + Array.from(selected).join(',');
    });
  }

  /* ---------- upload ---------- */
  function clientCheck(file) {
    var m = /\.([^.]+)$/.exec(file.name || '');
    var ext = m ? m[1].toLowerCase() : '';
    if (ALLOWED_EXT.indexOf(ext) === -1) { return 'unsupported_type'; }
    if (file.size === 0) { return 'empty'; }
    if (file.size > maxMb * 1048576) { return 'too_large'; }
    return null;
  }

  function reasonOf(err) {
    err = err || {};
    var body = err.body || err.response || err.data || err.responseJSON || {};
    if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { body = {}; } }
    var r = err.reason || body.reason;
    if (r && KNOWN_REASONS.indexOf(r) !== -1) { return r; }
    switch (Number(err.status)) {
      case 409: return 'duplicate';
      case 413: return 'too_large';
      case 415: return 'unsupported_type';
      case 400: return 'corrupt';
      default: return 'unknown';
    }
  }

  function uploadRowHtml(item) {
    return '<li class="upload-item" id="' + item.id + '" data-state="waiting">' +
      '<div class="d-flex align-items-center gap-2">' +
      '<i class="bi bi-file-earmark upload-item-icon" aria-hidden="true"></i>' +
      '<div class="flex-grow-1 min-w-0"><div class="upload-item-name text-truncate" dir="auto">' + esc(item.file.name) + '</div>' +
      '<div class="small text-muted">' + esc(fmtSize(item.file.size)) + '</div></div>' +
      '<span class="upload-item-state small fw-semibold"></span></div>' +
      '<div class="progress upload-bar mt-1" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-label="' + esc(item.file.name) + '">' +
      '<div class="progress-bar" style="width:0%"></div></div>' +
      '<div class="upload-item-msg small mt-1 d-none"></div></li>';
  }

  function setItem(item, state, extra) {
    var $li = $('#' + item.id);
    $li.attr('data-state', state);
    var $st = $li.find('.upload-item-state');
    var $bar = $li.find('.progress-bar');
    var $msg = $li.find('.upload-item-msg');
    var $prog = $li.find('.progress');
    if (state === 'waiting') { $st.text(t('upload.state.waiting')); }
    if (state === 'uploading') { $st.text((extra || 0) + '%'); $bar.css('width', (extra || 0) + '%'); $prog.attr('aria-valuenow', extra || 0); }
    if (state === 'done') {
      $st.html('<i class="bi bi-check-circle-fill text-success" aria-hidden="true"></i> ' + te('upload.state.done'));
      $bar.css('width', '100%').addClass('bg-success');
      $prog.attr('aria-valuenow', 100);
      $msg.removeClass('d-none').text(t('upload.state.queued_hint'));
    }
    if (state === 'error') {
      $st.html('<i class="bi bi-x-circle-fill text-danger" aria-hidden="true"></i> ' + te('upload.state.error'));
      $bar.css('width', '100%').addClass('bg-danger');
      $msg.removeClass('d-none').addClass('text-danger').text(extra);
    }
  }

  function addFiles(files) {
    Array.prototype.forEach.call(files, function (file) {
      var item = { id: 'up' + (++uploadSeq), file: file };
      $('#uploadList').append(uploadRowHtml(item));
      var reason = clientCheck(file);
      if (reason) {
        setItem(item, 'error', t('upload.reason.' + reason, { max: maxMb }));
      } else {
        setItem(item, 'waiting');
        uploadQueue.push(item);
      }
    });
    pump();
  }

  function pump() {
    while (uploading < MAX_PARALLEL && uploadQueue.length) {
      startUpload(uploadQueue.shift());
    }
  }

  function startUpload(item) {
    uploading += 1;
    setItem(item, 'uploading', 0);
    App.upload('/api/jobs/' + jobId + '/upload', item.file, function (pct) {
      setItem(item, 'uploading', Math.round(pct));
    }).then(function () {
      uploadedOk += 1;
      setItem(item, 'done');
    }).catch(function (err) {
      var reason = reasonOf(err);
      var msg = t('upload.reason.' + reason, { max: maxMb });
      if (reason === 'unknown' && err && err.error) { msg += ' (' + err.error + ')'; }
      setItem(item, 'error', msg);
    }).then(function () {
      uploading -= 1;
      pump();
      if (uploading === 0 && uploadQueue.length === 0 && uploadedOk > 0) {
        uploadedOk = 0;
        startPolling();
      }
    });
  }

  function bindUpload() {
    var $zone = $('#dropZone');
    var $input = $('#fileInput');
    $zone.on('click', function () { $input.trigger('click'); });
    $input.on('change', function () {
      if (this.files && this.files.length) { addFiles(this.files); }
      this.value = '';
    });
    $zone.on('dragenter dragover', function (e) {
      e.preventDefault();
      $zone.addClass('is-drag');
    });
    $zone.on('dragleave dragend drop', function (e) {
      e.preventDefault();
      $zone.removeClass('is-drag');
    });
    $zone.on('drop', function (e) {
      var dt0 = e.originalEvent && e.originalEvent.dataTransfer;
      if (dt0 && dt0.files && dt0.files.length) { addFiles(dt0.files); }
    });
    // Avoid the browser navigating away when a file is dropped beside the zone.
    $(document).on('dragover drop', function (e) {
      if (!$(e.target).closest('#dropZone').length) { e.preventDefault(); }
    });
  }

  function setUploadHint() {
    $('#uploadHint').text(t('upload.hint', { max: maxMb }));
  }

  /* ---------- live queue ---------- */
  function ensurePoller() {
    if (!poller) { poller = App.poll(tick, POLL_MS); }
  }
  function stopPolling() {
    if (poller) { poller.stop(); poller = null; }
  }
  function startPolling() {
    ensurePoller();
    return tick();
  }

  function tick() {
    if (tickBusy) { return Promise.resolve(); }
    tickBusy = true;
    return App.api('GET', '/api/jobs/' + jobId + '/status', null, { silent: true }).then(function (s) {
      renderQueue(s);
      var q = s.queue || {};
      var sig = (q.done || 0) + ':' + (q.failed || 0);
      if (lastSig !== null && sig !== lastSig) { loadLeaderboard(true); }
      lastSig = sig;
      pendingCount = (q.queued || 0) + (q.extracting || 0) + (q.analyzing || 0);
      if (pendingCount > 0 || uploading > 0 || uploadQueue.length) { ensurePoller(); } else { stopPolling(); }
      setLive(pendingCount > 0);
    }).catch(function () {}).then(function () { tickBusy = false; });
  }

  function setLive(on) {
    var $b = $('#queueLive');
    $b.toggleClass('text-bg-primary', on).toggleClass('text-bg-secondary', !on);
    $b.html(on ? '<span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>' + te('job.queue.live') : te('job.queue.idle'));
  }

  function renderQueue(s) {
    var q = s.queue || {};
    ['queued', 'extracting', 'analyzing', 'done', 'failed'].forEach(function (k) {
      var n = q[k] || 0;
      var $step = $('.queue-step[data-st="' + k + '"]');
      $step.find('.queue-num').text(n);
      $step.toggleClass('is-active', n > 0 && k !== 'done');
    });
    $('#queueFailedBar').toggleClass('d-none', !(q.failed > 0));

    var items = (s.candidates || []).filter(function (c) { return c.status !== 'done'; });
    items.sort(function (a, b) { return (b.status === 'failed') - (a.status === 'failed'); });
    $('#queueEmpty').toggleClass('d-none', items.length > 0);
    var LIMIT = 50;
    var html = items.slice(0, LIMIT).map(function (c) {
      var failed = c.status === 'failed';
      var p = scoreNum(c.progress);
      return '<li class="queue-item" data-id="' + c.id + '">' +
        '<div class="d-flex align-items-center gap-2 flex-wrap">' +
        '<a class="queue-item-name text-truncate flex-grow-1" dir="auto" href="/candidates/' + c.id + '">' + esc(c.name || ('#' + c.id)) + '</a>' +
        App.statusBadge(c.status) + '</div>' +
        (failed ? '' : '<div class="progress queue-bar mt-1" role="progressbar" aria-valuenow="' + p + '" aria-valuemin="0" aria-valuemax="100" aria-label="' + te('lb.col.score') + '"><div class="progress-bar progress-bar-striped progress-bar-animated" style="width:' + p + '%"></div></div>') +
        (failed ? '<div class="queue-error small mt-1 d-flex flex-wrap align-items-center gap-2"><span class="text-danger flex-grow-1" dir="auto">' + esc(c.error || t('job.queue.unknown_error')) + '</span>' +
          '<button type="button" class="btn btn-sm btn-outline-danger tap-target" data-retry="' + c.id + '"><i class="bi bi-arrow-clockwise" aria-hidden="true"></i> ' + te('job.queue.retry') + '</button></div>' : '') +
        '</li>';
    }).join('');
    if (items.length > LIMIT) {
      html += '<li class="small text-muted py-1">' + te('job.queue.more', { n: items.length - LIMIT }) + '</li>';
    }
    $('#queueList').html(html);
  }

  function bindQueue() {
    $('#queueList').on('click', '[data-retry]', function () {
      var $btn = $(this);
      var id = $btn.data('retry');
      $btn.prop('disabled', true);
      App.api('POST', '/api/candidates/' + id + '/retry', {}).then(function () {
        App.toast('success', t('job.queue.retry_done'));
        startPolling();
      }).catch(function () { $btn.prop('disabled', false); });
    });
  }

  /* ---------- leaderboard ---------- */
  function filterParams() {
    var p = [];
    var ms = Number($('#fMinScore').val());
    if (ms > 0) { p.push('min_score=' + ms); }
    var rec = $('#fRec').val();
    if (rec) { p.push('recommendation=' + encodeURIComponent(rec)); }
    var hr = $('#fHr').val();
    if (hr) { p.push('hr_status=' + encodeURIComponent(hr)); }
    if ($('#fHigh').is(':checked')) { p.push('high_flags=1'); }
    var skill = $.trim($('#fSkill').val());
    if (skill) { p.push('skill=' + encodeURIComponent(skill)); }
    var q = $.trim($('#fQ').val());
    if (q) { p.push('q=' + encodeURIComponent(q)); }
    return p.join('&');
  }

  function updateExportLinks() {
    var qs = filterParams();
    var tail = '?lang=' + encodeURIComponent(App.lang) + (qs ? '&' + qs : '');
    $('#btnExportXlsx').attr('href', '/api/jobs/' + jobId + '/export.xlsx' + tail);
    $('#btnExportCsv').attr('href', '/api/jobs/' + jobId + '/export.csv' + tail);
  }

  function rankHtml(rank) {
    if (rank >= 1 && rank <= 3) {
      var icon = rank === 1 ? 'bi-trophy-fill' : 'bi-award-fill';
      return '<span class="lb-rank lb-rank-medal"><span class="medal medal-' + rank + '"><i class="bi ' + icon + '" aria-hidden="true"></i></span><span class="lb-rank-num">' + rank + '</span></span>';
    }
    return '<span class="lb-rank"><span class="lb-rank-num">' + esc(rank) + '</span></span>';
  }

  function displayName(r) { return r.name || r.original_name || ('#' + r.id); }

  function nameHtml(r) {
    var sub = r.current_title || r.original_name || '';
    return '<a class="lb-name fw-semibold" dir="auto" href="/candidates/' + r.id + '">' + esc(displayName(r)) + '</a>' +
      (sub ? '<div class="small text-muted lb-sub" dir="auto" title="' + esc(sub) + '">' + esc(sub) + '</div>' : '');
  }

  function scoreHtml(r) {
    var s = scoreNum(r.score);
    var color = App.scoreColor(s);
    var adjusted = r.hr_score !== null && r.hr_score !== undefined;
    var tip = adjusted ? t('lb.ai_score_tip', { ai: App.fmtScore(r.ai_score) }) : '';
    return '<div class="lb-score"' + (adjusted ? ' title="' + esc(tip) + '"' : '') + '>' +
      '<div class="progress lb-score-bar" role="progressbar" aria-valuenow="' + s + '" aria-valuemin="0" aria-valuemax="100" aria-label="' + te('lb.col.score') + '">' +
      '<div class="progress-bar ' + App.scoreClass(s) + '" style="width:' + Math.max(0, Math.min(100, s)) + '%;background-color:' + color + '"></div></div>' +
      '<span class="lb-score-num" style="color:' + color + '">' + esc(App.fmtScore(s)) + '</span>' +
      (adjusted ? '<i class="bi bi-person-check-fill lb-hr-mark" role="img" aria-label="' + te('lb.hr_adjusted') + '" title="' + esc(tip) + '"></i>' : '') +
      '</div>';
  }

  function flagsHtml(r) {
    var n = r.red_flag_count || 0;
    var sev = n > 0 ? (r.max_severity || 'low') : 'none';
    return '<span class="lb-flag lb-flag-' + sev + '" title="' + te('sev.' + sev) + '"><i class="bi bi-flag-fill" aria-hidden="true"></i> ' + n + '</span>';
  }

  function missingHtml(r) {
    var n = r.missing_required_count || 0;
    var title = (r.missing_skills || []).join(', ');
    return '<span class="lb-missing' + (n > 0 ? ' has-missing' : '') + '"' + (title ? ' title="' + esc(title) + '"' : '') + '>' + n + '</span>';
  }

  function checkHtml(r) {
    return '<label class="lb-sel-label"><input type="checkbox" class="form-check-input lb-sel" data-id="' + r.id + '"' +
      (selected.has(r.id) ? ' checked' : '') + ' aria-label="' + te('lb.select_named', { name: displayName(r) }) + '"></label>';
  }

  function openHtml(r) {
    return '<a class="btn btn-sm btn-outline-primary tap-target lb-open" href="/candidates/' + r.id + '" title="' + te('lb.open') + '" aria-label="' + te('lb.open_named', { name: displayName(r) }) + '">' +
      '<span class="visually-hidden">' + te('lb.open') + '</span><i class="bi bi-chevron-right flip-rtl icon-dir" aria-hidden="true"></i></a>';
  }

  function initTable() {
    return ensureDataTables().then(function () {
      if (dt) { return; }
      dt = $('#lbTable').DataTable({
        data: [],
        columns: [
          { data: null, orderable: false, responsivePriority: 4, className: 'lb-col-sel', render: function (d, type, r) { return type === 'display' ? checkHtml(r) : ''; } },
          { data: null, responsivePriority: 6, className: 'text-nowrap', render: function (d, type, r) { return type === 'display' ? rankHtml(r.rank) : scoreNum(r.rank); } },
          { data: null, responsivePriority: 1, render: function (d, type, r) { return type === 'display' ? nameHtml(r) : displayName(r).toLowerCase(); } },
          { data: null, responsivePriority: 2, className: 'lb-col-score', render: function (d, type, r) { return type === 'display' ? scoreHtml(r) : scoreNum(r.score); } },
          { data: null, responsivePriority: 5, render: function (d, type, r) { return type === 'display' ? App.recBadge(r.recommendation) : (REC_ORDER[r.recommendation] || 0); } },
          { data: null, responsivePriority: 8, render: function (d, type, r) { return type === 'display' ? flagsHtml(r) : (SEV_RANK[r.max_severity] || 0) * 1000 + (r.red_flag_count || 0); } },
          { data: null, responsivePriority: 9, render: function (d, type, r) { return type === 'display' ? missingHtml(r) : (r.missing_required_count || 0); } },
          { data: null, responsivePriority: 7, render: function (d, type, r) { return type === 'display' ? App.hrBadge(r.hr_status) : String(r.hr_status || ''); } },
          { data: null, orderable: false, responsivePriority: 3, className: 'text-end lb-col-act', render: function (d, type, r) { return type === 'display' ? openHtml(r) : ''; } }
        ],
        order: [[1, 'asc']],
        searching: false,
        lengthChange: false,
        pageLength: 25,
        autoWidth: false,
        // hide low-priority columns instead of overflowing; the candidate page shows everything
        responsive: { details: false },
        language: App.dtLanguage(),
        drawCallback: function () { syncSelection(); }
      });
    });
  }

  function cardHtml(r) {
    return '<article class="lb-card" data-id="' + r.id + '">' +
      '<div class="d-flex align-items-start gap-1">' + checkHtml(r) +
      '<div class="flex-grow-1 min-w-0">' +
      '<div class="d-flex align-items-center gap-2">' + rankHtml(r.rank) + '<a class="lb-name fw-semibold text-truncate" dir="auto" href="/candidates/' + r.id + '">' + esc(displayName(r)) + '</a></div>' +
      ((r.current_title || r.original_name) ? '<div class="small text-muted text-truncate" dir="auto">' + esc(r.current_title || r.original_name) + '</div>' : '') +
      '</div></div>' +
      '<div class="my-2">' + scoreHtml(r) + '</div>' +
      '<div class="d-flex flex-wrap align-items-center gap-2 mb-2">' + App.recBadge(r.recommendation) + App.hrBadge(r.hr_status) + '</div>' +
      '<div class="d-flex flex-wrap gap-3 small mb-2"><span>' + te('lb.col.flags') + ': ' + flagsHtml(r) + '</span><span>' + te('lb.col.missing') + ': ' + missingHtml(r) + '</span></div>' +
      '<a class="btn btn-outline-primary w-100 tap-target" href="/candidates/' + r.id + '">' + te('lb.open') + ' <i class="bi bi-chevron-right flip-rtl icon-dir" aria-hidden="true"></i></a>' +
      '</article>';
  }

  function renderCards() {
    var mode = $('#cardSort').val() || 'rank';
    var list = rows.slice();
    if (mode === 'name') { list.sort(function (a, b) { return displayName(a).localeCompare(displayName(b), App.lang); }); }
    if (mode === 'flags') { list.sort(function (a, b) { return ((SEV_RANK[b.max_severity] || 0) * 1000 + (b.red_flag_count || 0)) - ((SEV_RANK[a.max_severity] || 0) * 1000 + (a.red_flag_count || 0)); }); }
    if (mode === 'missing') { list.sort(function (a, b) { return (b.missing_required_count || 0) - (a.missing_required_count || 0); }); }
    $('#lbCards').html(list.map(cardHtml).join(''));
  }

  function renderEmpty() {
    var active = filterParams() !== '';
    var html;
    if (active) {
      html = App.emptyState({ icon: 'bi-funnel', title: t('lb.noresults.title'), text: t('lb.noresults.text') }) +
        '<div class="text-center mt-2"><button type="button" id="btnResetEmpty" class="btn btn-outline-secondary tap-target"><i class="bi bi-x-circle" aria-hidden="true"></i> ' + te('lb.filter.reset') + '</button></div>';
    } else {
      html = App.emptyState({
        icon: 'bi-file-earmark-person', title: t('lb.empty.title'),
        text: t(pendingCount > 0 ? 'lb.empty.processing' : 'lb.empty.text'),
        ctaHref: '#dropZone', ctaIcon: 'cloud-arrow-up', ctaText: t('lb.empty.cta')
      });
    }
    $('#lbEmpty').html(html).removeClass('d-none');
  }

  function renderLeaderboard() {
    $('#lbSkeleton').empty();
    $('#lbTotal').text(rows.length);
    var ids = new Set(rows.map(function (r) { return r.id; }));
    selected.forEach(function (id) { if (!ids.has(id)) { selected.delete(id); } });

    if (!rows.length) {
      $('#lbTableWrap, #lbCardsWrap').addClass('lb-off');
      renderEmpty();
      updateCompareButtons();
      return;
    }
    $('#lbEmpty').addClass('d-none').empty();
    $('#lbTableWrap, #lbCardsWrap').removeClass('lb-off');
    renderCards();
    initTable().then(function () {
      dt.clear().rows.add(rows).draw(false);
      dt.columns.adjust();
      syncSelection();
    });
  }

  function loadLeaderboard(quiet) {
    var qs = filterParams();
    updateExportLinks();
    var my = ++lbSeq;
    if (!quiet && !lbLoadedOnce) { $('#lbSkeleton').html(App.skeleton(5)); }
    return App.api('GET', '/api/jobs/' + jobId + '/leaderboard' + (qs ? '?' + qs : ''), null, { silent: true }).then(function (res) {
      if (my !== lbSeq) { return; }
      lbLoadedOnce = true;
      rows = (res && res.rows) || [];
      renderLeaderboard();
    }).catch(function () {
      if (my !== lbSeq) { return; }
      $('#lbSkeleton').empty();
      $('#lbEmpty').html(App.emptyState({ icon: 'bi-exclamation-triangle', title: t('lb.load_error'), text: '' })).removeClass('d-none');
    });
  }

  function syncSelection() {
    $('.lb-sel').each(function () { this.checked = selected.has(Number(this.getAttribute('data-id'))); });
    updateCompareButtons();
  }

  function updateCompareButtons() {
    var n = selected.size;
    var ok = n >= 2 && n <= MAX_COMPARE;
    $('.js-compare-btn').prop('disabled', !ok);
    $('.js-compare-label').text(n ? t('lb.compare.btn', { n: n }) : t('lb.compare.btn0'));
  }

  function resetFilters() {
    $('#fMinScore').val(0);
    $('#fMinScoreVal').text('0');
    $('#fRec, #fHr').val('');
    $('#fSkill, #fQ').val('');
    $('#fHigh').prop('checked', false);
    loadLeaderboard();
  }

  function bindLeaderboard() {
    $(document).on('change', '.lb-sel', function () {
      var id = Number(this.getAttribute('data-id'));
      if (this.checked) {
        if (selected.size >= MAX_COMPARE) {
          this.checked = false;
          App.toast('warning', t('lb.compare.max', { n: MAX_COMPARE }));
          return;
        }
        selected.add(id);
      } else {
        selected.delete(id);
      }
      syncSelection();
    });

    var reload = debounce(function () { loadLeaderboard(); }, 300);
    $('#fMinScore').on('input', function () { $('#fMinScoreVal').text(this.value); reload(); });
    $('#fRec, #fHr, #fHigh').on('change', function () { loadLeaderboard(); });
    $('#fSkill, #fQ').on('input', reload);
    $('#btnResetFilters').on('click', resetFilters);
    $('#lbEmpty').on('click', '#btnResetEmpty', resetFilters);
    $('#lbEmpty').on('click', 'a[href="#dropZone"]', function (e) {
      e.preventDefault();
      var z = document.getElementById('dropZone');
      z.scrollIntoView({ behavior: 'smooth', block: 'center' });
      z.focus();
    });
    $('#cardSort').on('change', renderCards);
    $(window).on('resize', debounce(function () { if (dt) { dt.columns.adjust(); } }, 200));
    $(document).on('app:theme-changed', function () { if (rows.length) { renderLeaderboard(); } });
  }

  /* ---------- boot ---------- */
  App.onReady(function () {
    App.applyI18n();
    setUploadHint();
    updateCompareButtons();
    setLive(false);
    bindHeaderActions();
    bindUpload();
    bindQueue();
    bindLeaderboard();
    updateExportLinks();

    App.api('GET', '/api/settings', null, { silent: true }).then(function (s) {
      var n = Number(s && s.max_file_mb);
      if (n > 0) { maxMb = n; }
    }).catch(function () {}).then(setUploadHint);

    loadJob();
    loadLeaderboard();
    tick();
  });
})();
