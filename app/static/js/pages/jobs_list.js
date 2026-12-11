/* Jobs list: GET /api/jobs?status=..., client side search + sort, archive / delete actions. */
App.onReady(function () {
  'use strict';

  var status = 'active';
  var jobs = [];
  var lastJson = '';
  var firstLoad = true;
  var $grid = $('#jobs-grid');
  var $empty = $('#jobs-empty');

  function norm(s) { return String(s == null ? '' : s).toLowerCase(); }

  // ------------------------------------------------------------------ rendering
  function countPill(cls, icon, key, n) {
    if (!n) return '';
    return '<span class="hr-badge ' + cls + '"><i class="bi bi-' + icon + '" aria-hidden="true"></i>' +
      '<span class="tabular">' + App.fmtNumber(n) + '</span><span>' + App.escape(App.t(key)) + '</span></span>';
  }
  function scoreBlock(labelKey, value) {
    var inner = value == null
      ? '<span class="text-muted">' + App.escape(App.t('jobs.no_scores')) + '</span>'
      : '<span class="score-pill ' + App.scoreClass(value) + '">' + App.fmtScore(value) + '</span>';
    return '<div class="job-score"><div class="job-score-label">' + App.escape(App.t(labelKey)) + '</div>' + inner + '</div>';
  }
  function iconBtn(act, icon, labelKey, title, extra) {
    var label = App.t(labelKey, { title: title });
    return '<button type="button" class="btn btn-outline-secondary btn-icon ' + (extra || '') + '" data-act="' + act +
      '" aria-label="' + App.escape(label) + '" title="' + App.escape(label) + '"><i class="bi bi-' + icon + '" aria-hidden="true"></i></button>';
  }

  function card(j) {
    var archived = j.status === 'archived';
    var meta = [];
    if (j.department) meta.push('<span><i class="bi bi-building" aria-hidden="true"></i> ' + App.escape(j.department) + '</span>');
    if (j.location) meta.push('<span><i class="bi bi-geo-alt" aria-hidden="true"></i> ' + App.escape(j.location) + '</span>');
    if (j.employment_type && App.has('emp.' + j.employment_type)) {
      meta.push('<span><i class="bi bi-clock" aria-hidden="true"></i> ' + App.escape(App.t('emp.' + j.employment_type)) + '</span>');
    }
    var total = j.candidate_count || 0;
    var pills = countPill('b-green', 'check-circle', 'status.done', j.done_count) +
      countPill('b-blue', 'hourglass-split', 'status.queued', j.queued_count) +
      countPill('b-red', 'x-octagon', 'status.failed', j.failed_count);
    var avg = j.avg_score;
    return '<article class="job-card card-soft card-hover' + (archived ? ' is-archived' : '') + '" data-id="' + j.id +
      '" data-title="' + App.escape(j.title) + '">' +
      '<div class="job-card-head"><h2 class="job-title h5"><a href="/jobs/' + j.id + '">' + App.escape(j.title) + '</a></h2>' +
      (archived ? '<span class="hr-badge b-muted"><i class="bi bi-archive" aria-hidden="true"></i>' + App.escape(App.t('jobs.archived_badge')) + '</span>' : '') +
      '</div>' +
      (meta.length ? '<p class="job-meta">' + meta.join('') + '</p>' : '') +
      '<div class="job-counts"><div class="job-count-main"><span class="job-count-num tabular">' + App.fmtNumber(total) +
      '</span><span class="text-muted">' + App.escape(App.t('nav.candidates')) + '</span></div>' +
      '<div class="chip-list">' + pills + '</div></div>' +
      '<div class="job-scores">' + scoreBlock('jobs.avg_score', avg) + scoreBlock('jobs.top_score', j.top_score) + '</div>' +
      (avg != null ? '<div class="progress" aria-hidden="true"><div class="progress-bar ' + App.scoreClass(avg) +
        '" style="width:' + Math.max(0, Math.min(100, avg)) + '%"></div></div>' : '') +
      '<div class="job-foot"><span class="text-muted small">' + App.escape(App.t('jobs.created', { date: App.fmtDate(j.created_at) })) + '</span>' +
      '<div class="job-actions">' +
      '<a class="btn btn-outline-primary tap-target" href="/jobs/' + j.id + '" aria-label="' + App.escape(App.t('jobs.action_open', { title: j.title })) + '">' +
      '<span>' + App.escape(App.t('jobs.open')) + '</span><i class="bi bi-arrow-right icon-dir" aria-hidden="true"></i></a>' +
      '<a class="btn btn-outline-secondary btn-icon" href="/jobs/' + j.id + '/edit" aria-label="' + App.escape(App.t('jobs.action_edit', { title: j.title })) +
      '" title="' + App.escape(App.t('jobs.action_edit', { title: j.title })) + '"><i class="bi bi-pencil" aria-hidden="true"></i></a>' +
      iconBtn('archive', archived ? 'arrow-counterclockwise' : 'archive', archived ? 'jobs.action_unarchive' : 'jobs.action_archive', j.title) +
      iconBtn('delete', 'trash3', 'jobs.action_delete', j.title, 'btn-delete') +
      '</div></div></article>';
  }

  function view() {
    var q = norm($('#jobs-search').val()).trim();
    var list = jobs.filter(function (j) {
      return !q || norm(j.title).indexOf(q) >= 0 || norm(j.department).indexOf(q) >= 0 || norm(j.location).indexOf(q) >= 0;
    });
    var sort = $('#jobs-sort').val();
    var collator = new Intl.Collator(App.locale());
    list.sort(function (a, b) {
      if (sort === 'title') return collator.compare(a.title || '', b.title || '');
      if (sort === 'score') return (b.top_score == null ? -1 : b.top_score) - (a.top_score == null ? -1 : a.top_score);
      if (sort === 'candidates') return (b.candidate_count || 0) - (a.candidate_count || 0);
      return String(b.created_at || '').localeCompare(String(a.created_at || '')) || b.id - a.id;
    });
    return { list: list, q: q };
  }

  function render() {
    var v = view();
    $grid.attr('aria-busy', 'false');
    if (!v.list.length) {
      $grid.empty().prop('hidden', true);
      var html;
      if (v.q) {
        html = App.emptyState({ icon: 'search', title: 'jobs.no_match_title', text: 'jobs.no_match_text', ctaText: 'jobs.clear_search', ctaId: 'btn-clear-search' });
      } else if (status === 'archived') {
        html = App.emptyState({ icon: 'archive', title: 'jobs.empty_archived_title', text: 'jobs.empty_archived_text' });
      } else {
        html = App.emptyState({ icon: 'briefcase', title: 'jobs.empty_title', text: 'jobs.empty_text', ctaHref: '/jobs/new', ctaText: 'jobs.empty_cta' });
      }
      $empty.html('<div class="card-soft">' + html + '</div>').prop('hidden', false);
      return;
    }
    $empty.prop('hidden', true).empty();
    $grid.prop('hidden', false).html(v.list.map(card).join(''));
  }

  function load(silent) {
    return App.api('GET', '/api/jobs', { status: status }, { silent: !!silent }).then(function (data) {
      var list = Array.isArray(data) ? data : ((data && data.jobs) || []);
      var json = JSON.stringify(list);
      if (json === lastJson && !firstLoad) return;
      lastJson = json;
      firstLoad = false;
      jobs = list;
      render();
    }).catch(function () {
      if (firstLoad) {
        $grid.attr('aria-busy', 'false').empty();
        $empty.html('<div class="card-soft">' + App.emptyState({
          icon: 'wifi-off', title: 'jobs.load_failed', ctaText: 'common.retry', ctaId: 'btn-jobs-retry'
        }) + '</div>').prop('hidden', false);
      }
    });
  }

  // ------------------------------------------------------------------ events
  $('#jobs-tabs').on('click', 'button', function () {
    var s = this.getAttribute('data-status');
    if (s === status) return;
    status = s;
    $('#jobs-tabs button').attr('aria-pressed', 'false');
    $(this).attr('aria-pressed', 'true');
    firstLoad = true;
    lastJson = '';
    $empty.prop('hidden', true);
    $grid.prop('hidden', false).attr('aria-busy', 'true').html(App.skeleton(4));
    load(false);
  });
  $('#jobs-search').on('input', App.debounce(render, 150));
  $('#jobs-sort').on('change', render);
  $(document).on('click', '#btn-clear-search', function () { $('#jobs-search').val('').trigger('focus'); render(); });
  $(document).on('click', '#btn-jobs-retry', function () { firstLoad = true; load(false); });

  $grid.on('click', '[data-act]', function () {
    var $btn = $(this);
    var $card = $btn.closest('.job-card');
    var id = $card.data('id');
    var title = $card.attr('data-title');
    var act = $btn.attr('data-act');
    var job = jobs.filter(function (j) { return j.id === id; })[0];
    if (!job) return;
    if (act === 'archive') {
      var archive = job.status !== 'archived';
      $btn.prop('disabled', true);
      App.api('POST', '/api/jobs/' + id + '/archive', { archived: archive }).then(function () {
        App.toast('success', archive ? 'jobs.archived' : 'jobs.unarchived');
        firstLoad = true; return load(true);
      }).catch(function () { $btn.prop('disabled', false); });
    } else if (act === 'delete') {
      App.confirm({
        title: 'jobs.confirm_delete_title',
        text: App.t('jobs.confirm_delete_text', { title: title }),
        confirmText: 'common.delete',
        danger: true
      }).then(function (ok) {
        if (!ok) return;
        $btn.prop('disabled', true);
        return App.api('DELETE', '/api/jobs/' + id).then(function () {
          App.toast('success', 'jobs.deleted');
          firstLoad = true; return load(true);
        }).catch(function () { $btn.prop('disabled', false); });
      });
    }
  });

  $(document).on('app:theme-changed', render);
  load(false);
  App.poll(function () { return load(true); }, 10000);
});
