/* Job form: create (POST /api/jobs) or edit (GET/PUT /api/jobs/<id>). Tag inputs, weight sliders, validation. */
App.onReady(function () {
  'use strict';

  var $form = $('#job-form');
  var jobId = $form.attr('data-job-id') || '';
  var KEYS = ['skills', 'experience', 'education', 'languages', 'cv_quality'];
  var DEFAULT_WEIGHTS = { skills: 40, experience: 25, education: 15, languages: 10, cv_quality: 10 };
  var LANGUAGE_SUGGESTIONS = [
    ['English', 'jobs.lang_english'], ['Arabic', 'jobs.lang_arabic'], ['Kurdish', 'jobs.lang_kurdish'],
    ['Turkish', 'jobs.lang_turkish'], ['Persian', 'jobs.lang_persian'], ['French', 'jobs.lang_french'], ['German', 'jobs.lang_german']
  ];
  var DESC_MAX = 20000;
  var dirty = false;
  var saving = false;

  function announce(msg) { $('#tag-live').text(msg); }
  function languageLabel(v) {
    for (var i = 0; i < LANGUAGE_SUGGESTIONS.length; i++) {
      if (LANGUAGE_SUGGESTIONS[i][0].toLowerCase() === String(v).toLowerCase()) return App.t(LANGUAGE_SUGGESTIONS[i][1]);
    }
    return v;
  }

  // ------------------------------------------------------------------ tag input (no plugin)
  function TagInput($box) {
    var self = this;
    var name = $box.attr('data-tags');
    var inputId = $box.attr('data-input-id');
    var useSuggest = $box.attr('data-suggest') === '1';
    var labelFn = name === 'languages_req' ? languageLabel : function (v) { return v; };
    var values = [];
    var $suggest = null;

    $box.empty().append('<input type="text" class="tag-field" id="' + inputId + '" autocomplete="off" aria-describedby="' +
      $box.attr('data-hint') + '" placeholder="' + App.escape(App.t($box.attr('data-placeholder-key'))) + '">');
    var $input = $box.find('input');
    if (useSuggest) {
      $suggest = $('<div class="tag-suggest" role="group"></div>').attr('aria-label', App.t('jobs.suggestions')).insertAfter($box);
    }

    function has(v) {
      var low = v.toLowerCase();
      return values.some(function (x) { return x.toLowerCase() === low; });
    }
    function render() {
      $box.find('.tag-chip').remove();
      var chips = values.map(function (v, i) {
        var label = labelFn(v);
        return '<span class="tag-chip" data-i="' + i + '"><span class="tag-text">' + App.escape(label) + '</span>' +
          '<button type="button" aria-label="' + App.escape(App.t('jobs.tag_remove', { tag: label })) + '">' +
          '<i class="bi bi-x-lg" aria-hidden="true"></i></button></span>';
      }).join('');
      $input.before(chips);
      if ($suggest) {
        var html = '<span class="small text-muted">' + App.escape(App.t('jobs.suggestions')) + ':</span>';
        LANGUAGE_SUGGESTIONS.forEach(function (s) {
          if (!has(s[0])) html += '<button type="button" data-v="' + App.escape(s[0]) + '">+ ' + App.escape(App.t(s[1])) + '</button>';
        });
        $suggest.html(html);
      }
    }
    function add(raw, silent) {
      var v = String(raw == null ? '' : raw).replace(/\s+/g, ' ').trim();
      if (!v) return false;
      if (v.length > 80) v = v.slice(0, 80);
      if (has(v)) {
        if (!silent) announce(App.t('jobs.tag_duplicate', { tag: labelFn(v) }));
        return false;
      }
      values.push(v);
      render();
      dirty = true;
      if (!silent) announce(App.t('jobs.tag_added', { tag: labelFn(v) }));
      return true;
    }
    function removeAt(i) {
      var v = values.splice(i, 1)[0];
      render();
      dirty = true;
      announce(App.t('jobs.tag_removed', { tag: labelFn(v) }));
    }
    function commit() {
      var parts = $input.val().split(/[,،;\n]+/);
      $input.val('');
      parts.forEach(function (p) { add(p); });
    }

    $box.on('click', function (e) { if (e.target === $box[0]) $input.trigger('focus'); });
    $box.on('click', '.tag-chip button', function () {
      removeAt(parseInt($(this).closest('.tag-chip').attr('data-i'), 10));
      $input.trigger('focus');
    });
    $input.on('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ',' || e.key === '،') {
        e.preventDefault();               // never submit the form from a tag field
        commit();
      } else if (e.key === 'Backspace' && !this.value && values.length) {
        removeAt(values.length - 1);
      }
    });
    $input.on('input', function () {
      if (/[,،;\n]/.test(this.value)) commit();   // typed or pasted separators
    });
    $input.on('blur', function () { if (this.value.trim()) commit(); });
    if ($suggest) {
      $suggest.on('click', 'button', function () { add($(this).attr('data-v')); $input.trigger('focus'); });
    }

    self.get = function () { return values.slice(); };
    self.set = function (arr) {
      values = [];
      (arr || []).forEach(function (v) { add(v, true); });
      render();
    };
    self.flush = commit;
    render();
  }

  var tags = {};
  $('.tag-input').each(function () { tags[$(this).attr('data-tags')] = new TagInput($(this)); });

  // ------------------------------------------------------------------ weights
  function getWeights() {
    var w = {};
    KEYS.forEach(function (k) { w[k] = parseInt($('#w-' + k).val(), 10) || 0; });
    return w;
  }
  function setWeights(w) {
    KEYS.forEach(function (k) { $('#w-' + k).val(w[k] != null ? w[k] : DEFAULT_WEIGHTS[k]); });
    paintWeights();
  }
  function totalWeights() {
    var w = getWeights();
    return KEYS.reduce(function (s, k) { return s + w[k]; }, 0);
  }
  function paintWeights() {
    var w = getWeights();
    KEYS.forEach(function (k) { $('#o-' + k).text(w[k] + '%'); });
    var total = totalWeights();
    var ok = total === 100;
    $('#weight-total').toggleClass('ok', ok).toggleClass('bad', !ok);
    $('#weight-total-num').text(total + '%');
    $('#weight-msg').html(ok
      ? '<i class="bi bi-check-circle-fill score-green" aria-hidden="true"></i> <span class="score-green">' + App.escape(App.t('jobs.weights_ok')) + '</span>'
      : '<i class="bi bi-exclamation-triangle-fill score-red" aria-hidden="true"></i> <span class="score-red">' + App.escape(App.t('jobs.weights_bad', { total: total })) + '</span>');
    $('#btn-balance').prop('disabled', ok);
  }
  function balanceWeights() {
    var w = getWeights();
    var total = totalWeights();
    if (total === 100) return;
    if (total === 0) { setWeights(DEFAULT_WEIGHTS); return; }
    // scale to exactly 100 using the largest-remainder method
    var scaled = KEYS.map(function (k) { return { k: k, exact: (w[k] * 100) / total }; });
    scaled.forEach(function (s) { s.base = Math.floor(s.exact); s.frac = s.exact - s.base; });
    var left = 100 - scaled.reduce(function (a, s) { return a + s.base; }, 0);
    scaled.slice().sort(function (a, b) { return b.frac - a.frac; }).forEach(function (s) {
      if (left > 0) { s.base += 1; left -= 1; }
    });
    var out = {};
    scaled.forEach(function (s) { out[s.k] = s.base; });
    setWeights(out);
    dirty = true;
  }
  $form.on('input', 'input[type=range]', function () { paintWeights(); dirty = true; });
  $('#btn-balance').on('click', balanceWeights);
  $('#btn-reset-weights').on('click', function () { setWeights(DEFAULT_WEIGHTS); dirty = true; });

  // ------------------------------------------------------------------ description
  var $desc = $('#f-description');
  function paintDesc() {
    var el = $desc[0];
    el.style.height = 'auto';
    el.style.height = Math.min(Math.max(el.scrollHeight + 2, 220), 640) + 'px';
    $('#desc-count').text(App.t('jobs.chars', { n: App.fmtNumber(el.value.length), max: App.fmtNumber(DESC_MAX) }));
  }
  $desc.on('input', paintDesc);

  // ------------------------------------------------------------------ validation + save
  function setInvalid($el, bad) {
    $el.toggleClass('is-invalid', bad);
    if (bad) $el.attr('aria-invalid', 'true'); else $el.removeAttr('aria-invalid');
  }
  $form.on('input change', 'input:not(.tag-field), select, textarea', function () {
    dirty = true;
    if ($(this).hasClass('is-invalid')) validate(true);
  });

  function validate(quiet) {
    var errors = [];
    var title = $.trim($('#f-title').val());
    setInvalid($('#f-title'), !title);
    if (!title) errors.push('#f-title');
    var yearsRaw = $('#f-years').val();
    var years = yearsRaw === '' ? 0 : Number(yearsRaw);
    var yearsBad = isNaN(years) || years < 0 || years > 60;
    setInvalid($('#f-years'), yearsBad);
    if (yearsBad) errors.push('#f-years');
    var total = totalWeights();
    if (total !== 100) errors.push('#w-skills');
    if (!errors.length) $('#form-alert').prop('hidden', true);
    else if (!quiet) $('#form-alert').prop('hidden', false);
    return { errors: errors, title: title, years: years || 0, total: total };
  }

  function payload(v) {
    Object.keys(tags).forEach(function (k) { tags[k].flush(); });
    return {
      title: v.title,
      department: $.trim($('#f-department').val()),
      location: $.trim($('#f-location').val()),
      employment_type: $('#f-employment').val(),
      required_years: v.years,
      required_skills: tags.required_skills.get(),
      nice_skills: tags.nice_skills.get(),
      education_req: $('#f-education').val(),
      languages_req: tags.languages_req.get(),
      description: $desc.val(),
      weights: getWeights()
    };
  }

  function setSaving(on) {
    saving = on;
    $('#btn-save, #btn-save-top').prop('disabled', on);
    var key = on ? 'jobs.saving' : (jobId ? 'jobs.save' : 'jobs.create');
    $('#btn-save span, #btn-save-top span').attr('data-i18n', key).text(App.t(key));
  }

  $form.on('submit', function (e) {
    e.preventDefault();
    if (saving) return;
    Object.keys(tags).forEach(function (k) { tags[k].flush(); });
    var v = validate(false);
    if (v.errors.length) {
      if (v.total !== 100) App.toast('error', App.t('jobs.err_weights', { total: v.total }));
      else App.toast('error', 'jobs.err_fix');
      $(v.errors[0]).trigger('focus');
      return;
    }
    setSaving(true);
    var req = jobId ? App.api('PUT', '/api/jobs/' + jobId, payload(v)) : App.api('POST', '/api/jobs', payload(v));
    req.then(function (job) {
      dirty = false;
      var id = (job && (job.id || (job.job && job.job.id))) || jobId;
      App.flash('success', jobId ? 'jobs.updated_toast' : 'jobs.created_toast');
      location.href = '/jobs/' + id;
    }).catch(function () { setSaving(false); });
  });

  window.addEventListener('beforeunload', function (e) {
    if (dirty && !saving) { e.preventDefault(); e.returnValue = ''; }
  });

  // ------------------------------------------------------------------ load
  function fill(job) {
    $('#f-title').val(job.title || '');
    $('#f-department').val(job.department || '');
    $('#f-location').val(job.location || '');
    if (job.employment_type && $('#f-employment option[value="' + job.employment_type + '"]').length) $('#f-employment').val(job.employment_type);
    $('#f-years').val(job.required_years != null ? job.required_years : 0);
    tags.required_skills.set(job.required_skills);
    tags.nice_skills.set(job.nice_skills);
    if (job.education_req && $('#f-education option[value="' + job.education_req + '"]').length) $('#f-education').val(job.education_req);
    tags.languages_req.set(job.languages_req);
    $desc.val(job.description || '');
    var w = $.extend({}, DEFAULT_WEIGHTS, job.weights || {});
    setWeights(w);
    paintDesc();
    dirty = false;
  }

  setWeights(DEFAULT_WEIGHTS);
  paintDesc();
  if (jobId) {
    App.api('GET', '/api/jobs/' + jobId).then(function (job) {
      fill(job || {});
      $('#form-loading').prop('hidden', true);
      $form.prop('hidden', false);
      paintDesc();
      $('#f-title').trigger('focus');
    }).catch(function (err) {
      if (err && err.status === 404) setTimeout(function () { location.href = '/jobs'; }, 1200);
    });
  } else {
    $('#f-title').trigger('focus');
  }
});
