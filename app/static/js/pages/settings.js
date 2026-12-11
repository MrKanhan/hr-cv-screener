/* Settings page: shared helpers + General and Account tabs. Other tabs live in settings_*.js and register
   themselves in SettingsPage.tabs[<name>] (called once, the first time the tab is shown). */
(function ($) {
  'use strict';
  const S = window.SettingsPage = { tabs: {}, state: {} };

  S.esc = (v) => App.escape(v == null ? '' : String(v));
  S.t = (k, p) => App.t(k, p);

  /* Error text: backend errors may be i18n keys (e.g. "prov.paid_blocked"). */
  S.errText = function (e) {
    const m = e && (e.error || e.message);
    if (m && /^[a-z]+\.[a-z0-9_.]+$/.test(m) && App.t(m) !== m) return App.t(m);
    if (m && e.status !== 404 && e.status !== 403 && e.status !== 500) return String(m);
    return App.errorMessage ? App.errorMessage(e) : (m ? String(m) : App.t('settings.err_generic'));
  };

  /* App.api wrapper: silent in App (we translate keys ourselves) + one error toast. */
  S.api = function (method, url, data, opts) {
    opts = opts || {};
    return App.api(method, url, data, { silent: true }).catch(function (e) {
      if (!opts.noToast) App.toast('error', S.errText(e));
      throw e;
    });
  };

  S.busy = function ($btn, on) {
    $btn.prop('disabled', !!on).attr('aria-busy', on ? 'true' : 'false');
    $btn.find('.spinner-border').remove();
    if (on) $btn.prepend('<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>');
  };

  S.isAdmin = function () { return App.user && App.user.role === 'admin'; };

  S.fmtPct = function (v) {
    if (v == null || isNaN(v)) return '–';
    const n = Number(v);
    return (n <= 1 ? n * 100 : n).toFixed(1) + '%';
  };
  S.fmtNum = function (v, d) { return v == null || isNaN(v) ? '–' : Number(v).toFixed(d == null ? 1 : d); };

  /* ------------------------------------------------------------------ General */
  function loadSettings() {
    return S.api('GET', '/api/settings').then(function (s) { S.state.settings = s; return s; });
  }
  S.loadSettings = loadSettings;

  /* Visual only: the value is already persisted by the PUT /api/settings above (no second PUT). */
  function applyTheme(theme) {
    try { localStorage.setItem('hrcv_theme', theme); } catch (e) { /* ignore */ }
    App.themePref = theme;
    const dark = theme === 'dark' || (theme === 'auto' && window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches);
    App.theme = dark ? 'dark' : 'light';
    document.documentElement.setAttribute('data-bs-theme', App.theme);
    if (App.chartDefaults) App.chartDefaults();
    $(document).trigger('app:theme-changed', [App.theme]);
  }

  S.tabs.general = function () {
    const $sk = $('#generalSkeleton').html(App.skeleton(5));
    loadSettings().then(function (s) {
      const langs = s.languages || { en: 'English', ar: 'العربية', ckb: 'کوردی' };
      $('#setLanguage').html(Object.keys(langs).map(function (k) {
        return '<option value="' + S.esc(k) + '" lang="' + S.esc(k) + '">' + S.esc(langs[k]) + '</option>';
      }).join('')).val(s.language);
      $('#setTheme').val(s.theme);
      $('#setMaxFile').val(s.max_file_mb);
      $('#setWorkers').val(s.max_workers);
      $('#setTemp').val(s.temperature);
      $('#setTempRange').val(s.temperature);
      $sk.empty();
      $('#generalFields').removeClass('d-none');
    }).catch(function () { $sk.empty(); });

    $('#setTempRange').on('input', function () { $('#setTemp').val(this.value); });
    $('#setTemp').on('input', function () { $('#setTempRange').val(this.value); });

    $('#generalForm').on('submit', function (ev) {
      ev.preventDefault();
      const payload = {
        language: $('#setLanguage').val(),
        theme: $('#setTheme').val(),
        max_file_mb: Number($('#setMaxFile').val()),
        max_workers: Number($('#setWorkers').val()),
        temperature: Number($('#setTemp').val())
      };
      const bad = [];
      if (!(payload.max_file_mb >= 1 && payload.max_file_mb <= 100)) bad.push('#setMaxFile');
      if (!(payload.max_workers >= 1 && payload.max_workers <= 8)) bad.push('#setWorkers');
      if (!(payload.temperature >= 0 && payload.temperature <= 2)) bad.push('#setTemp');
      if (bad.length) {
        App.toast('warning', App.t('settings.err_range'));
        $(bad[0]).trigger('focus');
        return;
      }
      const langChanged = payload.language !== (S.state.settings && S.state.settings.language);
      const $btn = $('#generalSave');
      S.busy($btn, true);
      S.api('PUT', '/api/settings', payload).then(function (s) {
        S.state.settings = s;
        App.toast('success', App.t('settings.saved'));
        applyTheme(payload.theme);
        if (langChanged) setTimeout(function () { App.setLang(payload.language); }, 400);
      }).finally(function () { S.busy($btn, false); });
    });
  };

  /* ------------------------------------------------------------------ Account (change my own password) */
  S.tabs.account = function () {
    $('#pwdSelfForm').on('submit', function (ev) {
      ev.preventDefault();
      const pw = $('#pwdNew').val(), pw2 = $('#pwdConfirm').val();
      $('#pwdConfirm').removeClass('is-invalid');
      if (pw.length < 8) { App.toast('warning', App.t('users.password_rules')); $('#pwdNew').trigger('focus'); return; }
      if (pw !== pw2) { $('#pwdConfirm').addClass('is-invalid').trigger('focus'); return; }
      const $btn = $('#pwdSelfSave');
      S.busy($btn, true);
      S.api('POST', '/api/users/' + encodeURIComponent(App.user.id) + '/password', { password: pw }).then(function () {
        App.toast('success', App.t('users.password_changed'));
        $('#pwdNew, #pwdConfirm').val('');
      }).finally(function () { S.busy($btn, false); });
    });
  };

  S.tabs.privacy = function () { /* static content */ };
})(jQuery);
