/*!
 * HR CV Screener - shared client runtime.  Defines window.App (see docs/ARCHITECTURE.md, Frontend).
 * Page scripts must use this API and wrap their code in App.onReady(...).
 */
(function (window, document, $) {
  'use strict';

  var LANGS = ['en', 'ar', 'ckb'];
  var RTL_LANGS = ['ar', 'ckb'];
  var LS_LANG = 'hrcv_lang';
  var LS_THEME = 'hrcv_theme';
  var LS_SIDEBAR = 'hrcv_sidebar';
  var SS_SYNC = 'hrcv_lang_sync';
  var SS_FLASH = 'hrcv_flash';

  var html = document.documentElement;
  var body = document.body;
  var App = (window.App = {});

  // ---------------------------------------------------------------- storage helpers
  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function ssGet(k) { try { return window.sessionStorage.getItem(k); } catch (e) { return null; } }
  function ssSet(k, v) { try { window.sessionStorage.setItem(k, v); } catch (e) { /* ignore */ } }
  function ssDel(k) { try { window.sessionStorage.removeItem(k); } catch (e) { /* ignore */ } }

  // ---------------------------------------------------------------- identity / language state
  var authed = body.getAttribute('data-auth') === '1';
  var serverLang = html.getAttribute('lang') || 'en';
  if (LANGS.indexOf(serverLang) < 0) serverLang = 'en';
  var storedLang = lsGet(LS_LANG);
  if (LANGS.indexOf(storedLang) < 0) storedLang = null;

  App.user = authed ? {
    id: parseInt(body.getAttribute('data-user-id'), 10) || null,
    username: body.getAttribute('data-username') || '',
    role: body.getAttribute('data-role') || 'hr'
  } : null;

  App.lang = serverLang;
  // Anonymous pages (login) cannot persist the language server side: the browser copy wins there.
  if (!authed && storedLang && storedLang !== serverLang) {
    App.lang = storedLang;
    applyDirection(storedLang);
  }
  App.dir = RTL_LANGS.indexOf(App.lang) >= 0 ? 'rtl' : 'ltr';
  App.isRTL = App.dir === 'rtl';

  function applyDirection(lang) {
    var rtl = RTL_LANGS.indexOf(lang) >= 0;
    html.setAttribute('lang', lang);
    html.setAttribute('dir', rtl ? 'rtl' : 'ltr');
    var link = document.getElementById('bs-css');
    if (link) {
      var want = link.getAttribute(rtl ? 'data-rtl' : 'data-ltr');
      if (want && link.getAttribute('href') !== want) link.setAttribute('href', want);
    }
  }

  // ---------------------------------------------------------------- tiny utilities
  App.csrf = function () {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  };
  var ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  App.escape = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return ESC[c]; });
  };
  App.debounce = function (fn, ms) {
    var t;
    return function () {
      var ctx = this, args = arguments;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(ctx, args); }, ms || 250);
    };
  };
  function parseJson(text) {
    if (!text) return null;
    try { return JSON.parse(text); } catch (e) { return null; }
  }

  // ---------------------------------------------------------------- i18n
  var dict = {};
  var fallback = {};
  var ready = false;
  var queue = [];
  var KEY_RE = /^[a-z][a-z0-9_]*(\.[A-Za-z0-9_]+)+$/;

  App.has = function (key) { return dict[key] != null || fallback[key] != null; };
  App.t = function (key, params) {
    var s = dict[key];
    if (s == null) s = fallback[key];
    if (s == null || typeof s !== 'string') return key;
    if (params) {
      s = s.replace(/\{(\w+)\}/g, function (m, k) { return params[k] != null ? String(params[k]) : m; });
    }
    return s;
  };
  // translate when the value looks like an i18n key that exists, otherwise return it unchanged
  App.tk = function (s) {
    return (typeof s === 'string' && KEY_RE.test(s) && App.has(s)) ? App.t(s) : s;
  };
  function paramsOf(el) {
    var raw = el.getAttribute('data-i18n-params');
    return raw ? parseJson(raw) : null;
  }
  App.applyI18n = function (root) {
    var $root = $(root || document);
    var pick = function (sel) { return $root.is(sel) ? $root.add($root.find(sel)) : $root.find(sel); };
    pick('[data-i18n]').each(function () {
      this.textContent = App.t(this.getAttribute('data-i18n'), paramsOf(this));
    });
    ['placeholder', 'title', 'aria-label'].forEach(function (attr) {
      pick('[data-i18n-' + attr + ']').each(function () {
        this.setAttribute(attr, App.t(this.getAttribute('data-i18n-' + attr), paramsOf(this)));
      });
    });
    return root;
  };
  App.onReady = function (fn) {
    if (ready) {
      try { fn.call(App, App); } catch (e) { if (window.console) console.error(e); }
    } else {
      queue.push(fn);
    }
  };

  function loadDict(lang) {
    var base = body.getAttribute('data-i18n-base') || '/static/i18n/';
    return new Promise(function (resolve) {
      $.getJSON(base + lang + '.json').done(resolve).fail(function () { resolve({}); });
    });
  }

  // ---------------------------------------------------------------- locale formatting
  var localeCache = {};
  App.locale = function () {
    if (localeCache[App.lang]) return localeCache[App.lang];
    var cands = [App.lang + '-u-nu-latn'];
    if (App.lang === 'ckb') cands.push('ckb', 'ar-u-nu-latn');
    var loc = 'en';
    try { loc = Intl.DateTimeFormat.supportedLocalesOf(cands)[0] || 'en'; } catch (e) { /* old browser */ }
    localeCache[App.lang] = loc;
    return loc;
  };
  function parseDate(iso) {
    if (!iso) return null;
    if (iso instanceof Date) return iso;
    var s = String(iso);
    // API timestamps are UTC without a designator
    if (/^\d{4}-\d{2}-\d{2}T[\d:.]+$/.test(s)) s += 'Z';
    var d = new Date(s);
    return isNaN(d.getTime()) ? null : d;
  }
  App.fmtDate = function (iso) {
    var d = parseDate(iso);
    if (!d) return '–';
    return new Intl.DateTimeFormat(App.locale(), { year: 'numeric', month: 'short', day: 'numeric' }).format(d);
  };
  App.fmtDateTime = function (iso) {
    var d = parseDate(iso);
    if (!d) return '–';
    return new Intl.DateTimeFormat(App.locale(), {
      year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
    }).format(d);
  };
  App.fmtNumber = function (n) {
    if (n == null || isNaN(n)) return '–';
    return new Intl.NumberFormat(App.locale()).format(n);
  };
  App.relTime = function (iso) {
    var d = parseDate(iso);
    if (!d) return '';
    var sec = Math.round((d.getTime() - Date.now()) / 1000);
    var abs = Math.abs(sec);
    if (abs < 45) return App.t('common.just_now');
    var rtf;
    try { rtf = new Intl.RelativeTimeFormat(App.locale(), { numeric: 'auto' }); } catch (e) { return App.fmtDateTime(iso); }
    if (abs < 3600) return rtf.format(Math.round(sec / 60), 'minute');
    if (abs < 86400) return rtf.format(Math.round(sec / 3600), 'hour');
    if (abs < 86400 * 30) return rtf.format(Math.round(sec / 86400), 'day');
    return App.fmtDate(iso);
  };
  App.parseDate = parseDate;

  // ---------------------------------------------------------------- scores & badges
  App.scoreClass = function (score) {
    var n = Number(score);
    if (score == null || score === '' || isNaN(n)) return 'score-none';
    if (n >= 80) return 'score-green';
    if (n >= 60) return 'score-blue';
    if (n >= 40) return 'score-orange';
    return 'score-red';
  };
  App.scoreColor = function (score) {
    var cls = App.scoreClass(score);
    var v = getComputedStyle(html).getPropertyValue('--' + cls).trim();
    return v || '#888888';
  };
  App.cssVar = function (name) { return getComputedStyle(html).getPropertyValue(name).trim(); };
  App.fmtScore = function (n) {
    if (n == null || n === '' || isNaN(Number(n))) return '–';
    return (Math.round(Number(n) * 10) / 10).toFixed(1);
  };
  function badge(cls, icon, text) {
    return '<span class="hr-badge ' + cls + '"><i class="bi bi-' + icon + '" aria-hidden="true"></i><span>' +
      App.escape(text) + '</span></span>';
  }
  var DASH = '<span class="text-muted" aria-hidden="true">–</span>';
  var REC = { strong_hire: ['b-green', 'stars'], interview: ['b-blue', 'chat-dots'], maybe: ['b-orange', 'question-circle'], reject: ['b-red', 'x-circle'] };
  var SEV = { none: ['b-muted', 'dash-circle'], low: ['b-blue', 'info-circle'], medium: ['b-orange', 'exclamation-triangle'], high: ['b-red', 'exclamation-octagon'] };
  var STATUS = { queued: ['b-muted', 'hourglass-split'], extracting: ['b-blue', 'file-earmark-text'], analyzing: ['b-blue', 'cpu'], done: ['b-green', 'check-circle'], failed: ['b-red', 'x-octagon'] };
  var HRS = { new: ['b-muted', 'circle'], shortlisted: ['b-blue', 'bookmark-star'], rejected: ['b-red', 'hand-thumbs-down'], hired: ['b-green', 'person-check'] };
  function enumBadge(map, prefix, v) {
    if (!v || !map[v]) return DASH;
    return badge(map[v][0], map[v][1], App.t(prefix + v));
  }
  App.recBadge = function (rec) { return enumBadge(REC, 'rec.', rec); };
  App.sevBadge = function (sev) { return enumBadge(SEV, 'sev.', sev); };
  App.statusBadge = function (st) { return enumBadge(STATUS, 'status.', st); };
  App.hrBadge = function (hr) { return enumBadge(HRS, 'hr.', hr); };

  // ---------------------------------------------------------------- skeleton / empty state
  App.skeleton = function (rows) {
    rows = rows || 3;
    var widths = [92, 78, 64, 85, 55];
    var out = '<div class="skeleton-group" role="status" aria-live="polite"><span class="visually-hidden">' +
      App.escape(App.t('common.loading')) + '</span>';
    for (var i = 0; i < rows; i++) {
      out += '<div class="skeleton skeleton-line" aria-hidden="true" style="width:' + widths[i % widths.length] + '%"></div>';
    }
    return out + '</div>';
  };
  App.emptyState = function (o) {
    o = o || {};
    var out = '<div class="empty-state' + (o.compact ? ' compact' : '') + '">';
    out += '<div class="empty-icon"><i class="bi bi-' + App.escape(o.icon || 'inbox') + '" aria-hidden="true"></i></div>';
    if (o.title) out += '<h2 class="h5">' + App.escape(App.tk(o.title)) + '</h2>';
    if (o.text) out += '<p>' + App.escape(App.tk(o.text)) + '</p>';
    if (o.ctaText) {
      if (o.ctaHref) {
        out += '<a class="btn btn-primary tap-target" href="' + App.escape(o.ctaHref) + '"' +
          (o.ctaId ? ' id="' + App.escape(o.ctaId) + '"' : '') + '><i class="bi bi-' + App.escape(o.ctaIcon || 'plus-lg') +
          '" aria-hidden="true"></i><span>' + App.escape(App.tk(o.ctaText)) + '</span></a>';
      } else {
        out += '<button type="button" class="btn btn-primary tap-target"' + (o.ctaId ? ' id="' + App.escape(o.ctaId) + '"' : '') +
          '><span>' + App.escape(App.tk(o.ctaText)) + '</span></button>';
      }
    }
    return out + '</div>';
  };

  // ---------------------------------------------------------------- toasts, dialogs
  var swalBtn = { confirmButton: 'btn btn-primary', cancelButton: 'btn btn-outline-secondary', denyButton: 'btn btn-danger' };
  var ToastMixin = null;
  function toastMixin() {
    if (!window.Swal) return null;
    if (!ToastMixin) {
      ToastMixin = window.Swal.mixin({
        toast: true,
        position: 'top-end',
        showConfirmButton: false,
        timer: 3500,
        timerProgressBar: true,
        didOpen: function (el) {
          el.addEventListener('mouseenter', window.Swal.stopTimer);
          el.addEventListener('mouseleave', window.Swal.resumeTimer);
        }
      });
    }
    return ToastMixin;
  }
  App.toast = function (type, message) {
    var icon = { success: 'success', error: 'error', info: 'info', warning: 'warning' }[type] || 'info';
    var m = toastMixin();
    if (!m) return;
    m.fire({ icon: icon, title: App.escape(App.tk(message)), timer: type === 'error' ? 6500 : 3500 });
  };
  App.flash = function (type, message) {
    ssSet(SS_FLASH, JSON.stringify({ type: type, message: message }));
  };
  App.confirm = function (o) {
    o = o || {};
    return window.Swal.fire({
      title: App.escape(App.tk(o.title || 'common.confirm_title')),
      text: App.tk(o.text || ''),
      icon: o.danger ? 'warning' : 'question',
      showCancelButton: true,
      focusCancel: !!o.danger,
      confirmButtonText: App.tk(o.confirmText || 'common.confirm'),
      cancelButtonText: App.t('common.cancel'),
      buttonsStyling: false,
      customClass: {
        confirmButton: o.danger ? 'btn btn-danger' : 'btn btn-primary',
        cancelButton: swalBtn.cancelButton
      }
    }).then(function (r) { return !!r.isConfirmed; });
  };
  App.prompt = function (o) {
    o = o || {};
    var type = o.input || 'text';
    var attrs = {};
    if (o.min != null) attrs.min = o.min;
    if (o.max != null) attrs.max = o.max;
    if (o.label) attrs['aria-label'] = App.tk(o.label);
    return window.Swal.fire({
      title: App.escape(App.tk(o.title || '')),
      input: type,
      inputLabel: App.tk(o.label || ''),
      inputValue: o.value != null ? o.value : '',
      inputAttributes: attrs,
      showCancelButton: true,
      confirmButtonText: App.tk(o.confirmText || 'common.save'),
      cancelButtonText: App.t('common.cancel'),
      buttonsStyling: false,
      customClass: { confirmButton: swalBtn.confirmButton, cancelButton: swalBtn.cancelButton },
      inputValidator: function (v) {
        if (o.required && (v == null || String(v).trim() === '')) return App.t('common.required_field');
        if (type === 'number' && v !== '') {
          var n = Number(v);
          if (isNaN(n) || (o.min != null && n < o.min) || (o.max != null && n > o.max)) {
            return App.t('common.invalid_number', { min: o.min != null ? o.min : '', max: o.max != null ? o.max : '' });
          }
        }
        return null;
      }
    }).then(function (r) {
      if (!r.isConfirmed) return null;
      return type === 'number' ? Number(r.value) : r.value;
    });
  };

  // ---------------------------------------------------------------- HTTP
  function redirectToLogin() {
    if (location.pathname === '/login') return;
    location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
  }
  // Human readable (translated) message for a rejected App.api / App.upload call
  App.errorMessage = function (err) {
    err = err || {};
    if (err.reason && App.has('err.reason.' + err.reason)) return App.t('err.reason.' + err.reason);
    var e = err.error;
    if (typeof e === 'string' && KEY_RE.test(e) && App.has(e)) return App.t(e);
    switch (err.status) {
      case 0: return App.t('err.network');
      case 403: return App.t('err.forbidden');
      case 404: return App.t('err.not_found');
      case 413: return App.t('err.too_large');
      case 429: return App.t('err.rate_limited');
      case 500: return App.t('err.server');
      default: break;
    }
    if (err.status >= 500 && !e) return App.t('err.server');
    return (typeof e === 'string' && e) ? e : App.t('err.generic');
  };
  function failure(status, text) {
    var data = parseJson(text);
    return {
      status: status,
      error: data && typeof data === 'object' ? data.error : null,
      reason: data && typeof data === 'object' ? data.reason : null,
      data: data
    };
  }
  App.api = function (method, url, data, opts) {
    opts = opts || {};
    method = String(method || 'GET').toUpperCase();
    var settings = {
      url: url,
      type: method,
      dataType: 'text',
      headers: { 'X-CSRFToken': App.csrf(), 'Accept': 'application/json' }
    };
    if (opts.timeout) settings.timeout = opts.timeout;
    if (data != null) {
      if (method === 'GET' || method === 'HEAD') {
        settings.data = data;
      } else if (typeof FormData !== 'undefined' && data instanceof FormData) {
        settings.data = data;
        settings.processData = false;
        settings.contentType = false;
      } else {
        settings.data = JSON.stringify(data);
        settings.processData = false;
        settings.contentType = 'application/json; charset=UTF-8';
      }
    }
    return new Promise(function (resolve, reject) {
      $.ajax(settings).done(function (text) {
        resolve(parseJson(text));
      }).fail(function (xhr, textStatus) {
        var err = failure(textStatus === 'abort' ? -1 : xhr.status, xhr.responseText);
        if (xhr.status === 401) {
          redirectToLogin();
        } else if (!opts.silent && err.status !== -1) {
          App.toast('error', App.errorMessage(err));
        }
        reject(err);
      });
    });
  };
  App.upload = function (url, file, onProgress) {
    var xhr = new XMLHttpRequest();
    var p = new Promise(function (resolve, reject) {
      var fd = new FormData();
      fd.append('file', file, file.name);
      xhr.open('POST', url);
      xhr.setRequestHeader('X-CSRFToken', App.csrf());
      xhr.setRequestHeader('Accept', 'application/json');
      if (xhr.upload && onProgress) {
        xhr.upload.onprogress = function (e) {
          if (e.lengthComputable) onProgress(Math.min(100, Math.round((e.loaded / e.total) * 100)));
        };
      }
      xhr.onload = function () {
        if (xhr.status >= 200 && xhr.status < 300) {
          if (onProgress) onProgress(100);
          resolve(parseJson(xhr.responseText));
        } else {
          if (xhr.status === 401) redirectToLogin();
          reject(failure(xhr.status, xhr.responseText));
        }
      };
      xhr.onerror = function () { reject({ status: 0, error: 'network', reason: null, data: null }); };
      xhr.onabort = function () { reject({ status: -1, error: 'aborted', reason: null, data: null }); };
      xhr.send(fd);
    });
    p.abort = function () { xhr.abort(); };
    p.xhr = xhr;
    return p;
  };
  // safety net for code that calls $.ajax directly
  $.ajaxPrefilter(function (options, orig, jqXHR) {
    if (!options.crossDomain && !/^(GET|HEAD|OPTIONS)$/i.test(options.type || 'GET')) {
      jqXHR.setRequestHeader('X-CSRFToken', App.csrf());
    }
  });

  // ---------------------------------------------------------------- DataTables / Chart.js helpers
  App.dtLanguage = function () {
    return {
      search: App.t('dt.search'),
      lengthMenu: App.t('dt.lengthMenu'),
      info: App.t('dt.info'),
      infoEmpty: App.t('dt.infoEmpty'),
      infoFiltered: App.t('dt.infoFiltered'),
      zeroRecords: App.t('dt.zeroRecords'),
      emptyTable: App.t('dt.emptyTable'),
      loadingRecords: App.t('dt.loadingRecords'),
      processing: App.t('dt.loadingRecords'),
      paginate: {
        first: App.t('dt.first'),
        last: App.t('dt.last'),
        next: App.t('dt.next'),
        previous: App.t('dt.previous')
      }
    };
  };
  App.chartDefaults = function () {
    var C = window.Chart;
    if (!C) return;
    var d = C.defaults;
    d.font.family = getComputedStyle(body).fontFamily;
    d.font.size = 13;
    d.color = App.cssVar('--hr-muted') || '#555';
    d.borderColor = App.cssVar('--hr-border') || '#ddd';
    d.responsive = true;
    d.maintainAspectRatio = false;
    d.plugins.legend.rtl = App.isRTL;
    d.plugins.legend.textDirection = App.dir;
    d.plugins.legend.labels.usePointStyle = true;
    d.plugins.legend.labels.boxWidth = 10;
    d.plugins.tooltip.rtl = App.isRTL;
    d.plugins.tooltip.textDirection = App.dir;
    d.plugins.tooltip.padding = 10;
    d.plugins.tooltip.cornerRadius = 8;
    d.plugins.tooltip.titleColor = '#fff';
    d.plugins.tooltip.bodyColor = '#fff';
    d.plugins.tooltip.backgroundColor = 'rgba(12, 28, 31, 0.94)';
    d.animation = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches ? false : d.animation;
  };

  // ---------------------------------------------------------------- polling
  App.poll = function (fn, ms) {
    var stopped = false, busy = false, missed = false;
    function run() {
      if (stopped || busy) return;
      if (document.hidden) { missed = true; return; }
      missed = false;
      var r;
      try { r = fn(); } catch (e) { if (window.console) console.error(e); return; }
      if (r && typeof r.then === 'function') {
        busy = true;
        var done = function () { busy = false; };
        r.then(done, done);
      }
    }
    var id = setInterval(run, ms || 5000);
    function onVis() { if (!document.hidden && missed) run(); }
    document.addEventListener('visibilitychange', onVis);
    return {
      stop: function () {
        stopped = true;
        clearInterval(id);
        document.removeEventListener('visibilitychange', onVis);
      }
    };
  };

  // ---------------------------------------------------------------- theme
  var mql = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  var themePref = lsGet(LS_THEME) || html.getAttribute('data-theme-default') || 'auto';
  if (['light', 'dark', 'auto'].indexOf(themePref) < 0) themePref = 'auto';
  function resolveTheme(pref) {
    return pref === 'dark' || (pref === 'auto' && mql && mql.matches) ? 'dark' : 'light';
  }
  App.themePref = themePref;
  App.theme = resolveTheme(themePref);
  function paintThemeMenu() {
    var icon = { light: 'sun', dark: 'moon-stars', auto: 'circle-half' }[App.themePref] || 'circle-half';
    $('.theme-icon').attr('class', 'bi bi-' + icon + ' theme-icon');
    $('[data-theme-pref]').each(function () {
      var on = this.getAttribute('data-theme-pref') === App.themePref;
      if (on) this.setAttribute('aria-current', 'true'); else this.removeAttribute('aria-current');
    });
  }
  function applyTheme(fire) {
    App.theme = resolveTheme(App.themePref);
    html.setAttribute('data-bs-theme', App.theme);
    paintThemeMenu();
    App.chartDefaults();
    if (fire) $(document).trigger('app:theme-changed', [App.theme]);
  }
  App.setTheme = function (pref) {
    if (['light', 'dark', 'auto'].indexOf(pref) < 0) return;
    App.themePref = pref;
    lsSet(LS_THEME, pref);
    applyTheme(true);
    if (authed && App.user && App.user.role === 'admin') {
      App.api('PUT', '/api/settings', { theme: pref }, { silent: true }).catch(function () { /* local choice still applies */ });
    }
  };
  if (mql) {
    var onScheme = function () { if (App.themePref === 'auto') applyTheme(true); };
    if (mql.addEventListener) mql.addEventListener('change', onScheme); else if (mql.addListener) mql.addListener(onScheme);
  }

  // ---------------------------------------------------------------- language switching
  App.setLang = function (lang) {
    if (LANGS.indexOf(lang) < 0) return Promise.resolve();
    lsSet(LS_LANG, lang);
    ssSet(SS_SYNC, lang);
    if (authed) {
      return App.api('PUT', '/api/settings', { language: lang }, { silent: true })
        .catch(function () { /* the reload below shows whatever the server decided */ })
        .then(function () { location.reload(); });
    }
    // anonymous page (login): switch client side, no reload needed
    App.lang = lang;
    App.dir = RTL_LANGS.indexOf(lang) >= 0 ? 'rtl' : 'ltr';
    App.isRTL = App.dir === 'rtl';
    applyDirection(lang);
    return Promise.all([loadDict(lang), lang === 'en' ? null : loadDict('en')]).then(function (r) {
      dict = r[0];
      fallback = r[1] || r[0];
      finishI18n(false);
      $(document).trigger('app:lang-changed', [lang]);
    });
  };
  function paintLangMenu() {
    $('[data-lang]').each(function () {
      var on = this.getAttribute('data-lang') === App.lang;
      if (on) this.setAttribute('aria-current', 'true'); else this.removeAttribute('aria-current');
      if (on) $('.lang-current').text($(this).find('span').first().text());
    });
  }

  // ---------------------------------------------------------------- chrome (sidebar, menus)
  function initChrome() {
    $(document).on('click', '[data-lang]', function () { App.setLang(this.getAttribute('data-lang')); });
    $(document).on('click', '[data-theme-pref]', function () { App.setTheme(this.getAttribute('data-theme-pref')); });
    paintThemeMenu();
    $('#sidebar-collapse').on('click', function () {
      var collapsed = html.getAttribute('data-sidebar') === 'collapsed';
      if (collapsed) html.removeAttribute('data-sidebar'); else html.setAttribute('data-sidebar', 'collapsed');
      lsSet(LS_SIDEBAR, collapsed ? 'open' : 'collapsed');
    });
    // close the mobile menu when a link is chosen (page navigation follows)
    $('#sidebar').on('click', 'a.side-link', function () {
      var el = document.getElementById('sidebar');
      var inst = window.bootstrap && window.bootstrap.Offcanvas.getInstance(el);
      if (inst) inst.hide();
    });
  }

  // ---------------------------------------------------------------- bootstrap sequence
  function updateTitle() {
    var raw = App._titleRaw;
    var name = App.t('common.app_name');
    var txt = App.tk(raw);
    document.title = (!raw || raw === 'common.app_name' || txt === name) ? name : txt + ' · ' + name;
  }
  function finishI18n(first) {
    updateTitle();
    App.applyI18n(document);
    paintLangMenu();
    if (!first) return;
    ready = true;
    applyTheme(false);
    $(document).trigger('app:i18n-ready');
    html.classList.remove('i18n-loading');
    var q = queue; queue = [];
    q.forEach(function (fn) { App.onReady(fn); });
    var flash = ssGet(SS_FLASH);
    if (flash) {
      ssDel(SS_FLASH);
      var f = parseJson(flash);
      if (f && f.message) App.toast(f.type || 'info', f.message);
    }
  }

  function syncLanguage() {
    if (!authed) return;
    // Once logged in, the DB setting is the source of truth (the page was rendered with it) and localStorage
    // just mirrors it. The only exception: a language picked in this tab that is not saved yet (for example
    // on the login page) is pushed to the server exactly once.
    var pending = ssGet(SS_SYNC);
    ssDel(SS_SYNC);
    if (pending && LANGS.indexOf(pending) >= 0 && pending !== serverLang) {
      App.api('PUT', '/api/settings', { language: pending }, { silent: true })
        .then(function () { lsSet(LS_LANG, pending); location.reload(); },
              function () { lsSet(LS_LANG, serverLang); });
      return;
    }
    lsSet(LS_LANG, serverLang);
  }

  App._titleRaw = document.title;
  if (lsGet(LS_SIDEBAR) === 'collapsed') html.setAttribute('data-sidebar', 'collapsed');
  $(function () {
    initChrome();
    syncLanguage();
    Promise.all([loadDict(App.lang), App.lang === 'en' ? null : loadDict('en')]).then(function (r) {
      dict = r[0] || {};
      fallback = r[1] || dict;
      finishI18n(true);
    });
  });
})(window, document, window.jQuery);
