/* Settings -> AI providers tab. */
(function ($) {
  'use strict';
  const S = window.SettingsPage;
  const P = { providers: [], active: {}, models: [], modelMap: {}, fallback: [], freeOnly: true, seq: 0 };
  let activePicker = null, fallbackPicker = null;

  /* ------------------------------------------------------------------ model picker (accessible dropdown) */
  function ModelPicker($wrap, opts) {
    const uid = 'mp' + (++P.seq);
    const self = { value: '', models: [], freeOnly: false, id: uid + '-btn' };
    $wrap.html(
      '<div class="dropdown">' +
      '<button type="button" class="btn btn-outline-secondary w-100 d-flex justify-content-between align-items-center tap-target" ' +
      'id="' + uid + '-btn" data-bs-toggle="dropdown" data-bs-auto-close="outside" aria-expanded="false" aria-haspopup="listbox">' +
      '<span class="mp-label text-truncate"></span><i class="bi bi-chevron-down ms-2" aria-hidden="true"></i></button>' +
      '<div class="dropdown-menu w-100 p-2 mp-menu">' +
      '<input type="search" class="form-control mb-2 mp-search" autocomplete="off" placeholder="' + S.esc(App.t('prov.search_models')) +
      '" aria-label="' + S.esc(App.t('prov.search_models')) + '">' +
      '<div class="mp-list" role="listbox" aria-labelledby="' + uid + '-btn"></div></div></div>');
    const $btn = $wrap.find('button').first(), $list = $wrap.find('.mp-list'), $search = $wrap.find('.mp-search');

    function labelFor(id) {
      if (!id) return opts.allowAuto ? App.t('prov.model_auto') : App.t('prov.model_choose');
      const m = P.modelMap[id];
      return m ? m.name : id;
    }
    function renderLabel() { $wrap.find('.mp-label').text(labelFor(self.value)); }

    function item(m) {
      const paid = self.freeOnly && !m.free;
      const sel = m.id === self.value;
      return '<button type="button" class="dropdown-item mp-item' + (sel ? ' active' : '') + (paid ? ' disabled' : '') +
        '" role="option" aria-selected="' + sel + '"' + (paid ? ' disabled aria-disabled="true"' : '') +
        ' data-id="' + S.esc(m.id) + '"><span class="flex-grow-1"><span class="mp-name">' + S.esc(m.name) +
        '</span><span class="mp-id">' + S.esc(m.id) + '</span></span>' +
        (m.vision ? '<i class="bi bi-eye text-primary" title="' + S.esc(App.t('prov.vision')) + '" aria-label="' +
          S.esc(App.t('prov.vision')) + '"></i>' : '') +
        '<span class="badge ' + (m.free ? 'text-bg-success' : 'text-bg-warning') + '">' +
        S.esc(App.t(m.free ? 'prov.free' : 'prov.paid')) + '</span></button>';
    }
    function renderList() {
      const q = ($search.val() || '').toLowerCase().trim();
      let html = '';
      if (opts.allowAuto && !q) {
        html += '<button type="button" class="dropdown-item mp-item' + (!self.value ? ' active' : '') + '" role="option" data-id="" aria-selected="' +
          (!self.value) + '"><span class="flex-grow-1">' + S.esc(App.t('prov.model_auto')) + '</span></button>';
      }
      const shown = self.models.filter(function (m) { return !q || (m.name + ' ' + m.id).toLowerCase().indexOf(q) !== -1; });
      html += shown.map(item).join('');
      if (!shown.length && !html) html = '<div class="px-2 py-1 text-body-secondary small">' + S.esc(App.t('prov.no_models')) + '</div>';
      $list.html(html);
    }
    self.render = function () { renderLabel(); renderList(); };
    self.setModels = function (list) { self.models = list || []; self.render(); };
    self.setFreeOnly = function (v) { self.freeOnly = !!v; self.render(); };
    self.setValue = function (v) { self.value = v || ''; self.render(); };
    self.getValue = function () { return self.value; };
    self.loading = function () { $list.html(App.skeleton(3)); };

    $list.on('click', '.mp-item:not(.disabled)', function () {
      self.value = $(this).attr('data-id') || '';
      self.render();
      bootstrap.Dropdown.getOrCreateInstance($btn[0]).hide();
      $btn.trigger('focus');
      if (opts.onChange) opts.onChange(self.value);
    });
    $search.on('input', renderList).on('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); $list.find('.mp-item:not(.disabled)').first().trigger('focus'); }
    });
    $wrap.on('shown.bs.dropdown', function () { $search.trigger('focus'); });
    self.render();
    return self;
  }

  /* ------------------------------------------------------------------ models */
  function loadModels(refresh) {
    const url = '/api/providers/openrouter/models?refresh=' + (refresh ? 1 : 0) + '&free_only=' + (P.freeOnly ? 1 : 0);
    if (activePicker) activePicker.loading();
    if (fallbackPicker) fallbackPicker.loading();
    $('#orFetched').text('');
    return S.api('GET', url, null, { noToast: true }).then(function (res) {
      P.models = res.models || [];
      P.modelMap = {};
      P.models.forEach(function (m) { P.modelMap[m.id] = m; });
      if (activePicker) { activePicker.setFreeOnly(P.freeOnly); activePicker.setModels(P.models); }
      if (fallbackPicker) { fallbackPicker.setFreeOnly(P.freeOnly); fallbackPicker.setModels(P.models); }
      renderFallback();
      if (res.fetched_at) $('#orFetched').text(App.t('prov.fetched_at', { time: App.fmtDateTime(res.fetched_at) }));
      if (refresh) App.toast('success', App.t('prov.models_refreshed', { n: P.models.length }));
    }).catch(function (e) {
      P.models = [];
      if (activePicker) activePicker.setModels([]);
      if (fallbackPicker) fallbackPicker.setModels([]);
      App.toast('warning', App.t('prov.models_failed') + (e && e.error ? ' (' + S.errText(e) + ')' : ''));
    });
  }

  /* ------------------------------------------------------------------ fallback list */
  function renderFallback() {
    const $ol = $('#fallbackList');
    if (!P.fallback.length) {
      $ol.html('<li class="list-group-item text-body-secondary">' + S.esc(App.t('prov.fallback_empty')) + '</li>').removeClass('list-group-numbered');
      return;
    }
    $ol.addClass('list-group-numbered');
    $ol.html(P.fallback.map(function (id, i) {
      const m = P.modelMap[id];
      const unknownPaid = P.freeOnly && P.models.length && !m;
      const name = m ? m.name : id;
      return '<li class="list-group-item d-flex align-items-center gap-2 flex-wrap" data-id="' + S.esc(id) + '">' +
        '<div class="flex-grow-1 ms-2"><div class="fw-semibold">' + S.esc(name) + (m && m.vision ? ' <i class="bi bi-eye text-primary" title="' +
        S.esc(App.t('prov.vision')) + '"></i>' : '') + '</div><div class="small text-body-secondary ltr" dir="ltr">' + S.esc(id) + '</div>' +
        (unknownPaid ? '<div class="small text-danger">' + S.esc(App.t('prov.not_free_warning')) + '</div>' : '') + '</div>' +
        '<div class="btn-group" role="group" aria-label="' + S.esc(name) + '">' +
        '<button type="button" class="btn btn-outline-secondary tap-target fb-up" ' + (i === 0 ? 'disabled' : '') + ' aria-label="' +
        S.esc(App.t('prov.move_up')) + '" title="' + S.esc(App.t('prov.move_up')) + '"><i class="bi bi-arrow-up" aria-hidden="true"></i></button>' +
        '<button type="button" class="btn btn-outline-secondary tap-target fb-down" ' + (i === P.fallback.length - 1 ? 'disabled' : '') + ' aria-label="' +
        S.esc(App.t('prov.move_down')) + '" title="' + S.esc(App.t('prov.move_down')) + '"><i class="bi bi-arrow-down" aria-hidden="true"></i></button>' +
        '<button type="button" class="btn btn-outline-danger tap-target fb-del" aria-label="' + S.esc(App.t('prov.remove')) + '" title="' +
        S.esc(App.t('prov.remove')) + '"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div></li>';
    }).join(''));
  }

  function bindFallback() {
    $('#fallbackList').on('click', 'button', function () {
      const $b = $(this), id = $b.closest('li').attr('data-id'), i = P.fallback.indexOf(id);
      if (i < 0) return;
      let focusSel = null;
      if ($b.hasClass('fb-up') && i > 0) { P.fallback.splice(i - 1, 0, P.fallback.splice(i, 1)[0]); focusSel = '.fb-up'; }
      else if ($b.hasClass('fb-down') && i < P.fallback.length - 1) { P.fallback.splice(i + 1, 0, P.fallback.splice(i, 1)[0]); focusSel = '.fb-down'; }
      else if ($b.hasClass('fb-del')) { P.fallback.splice(i, 1); }
      else return;
      renderFallback();
      // keep keyboard focus on the moved item
      const $li = $('#fallbackList li').filter(function () { return $(this).attr('data-id') === id; });
      if (focusSel && $li.length) {
        const $t = $li.find(focusSel + ':not(:disabled)');
        ($t.length ? $t : $li.find('button:not(:disabled)').first()).trigger('focus');
      } else {
        $('#fallbackPickerWrap button').first().trigger('focus');
      }
    });
    $('#fallbackAdd').on('click', function () {
      const id = fallbackPicker.getValue();
      if (!id) { App.toast('info', App.t('prov.model_choose')); return; }
      if (P.fallback.indexOf(id) !== -1) { App.toast('info', App.t('prov.fallback_dup')); return; }
      P.fallback.push(id);
      fallbackPicker.setValue('');
      renderFallback();
    });
  }

  /* ------------------------------------------------------------------ active provider */
  function syncActiveModelControl() {
    const prov = $('#activeProvider').val();
    const entry = P.providers.filter(function (p) { return p.name === prov; })[0] || {};
    const isOr = prov === 'openrouter';
    $('#activeModelPicker').toggleClass('d-none', !isOr);
    $('#activeModelInput').toggleClass('d-none', isOr || prov === 'local');
    $('#activeModelLabel').attr('for', isOr ? activePicker.id : 'activeModelInput');
    $('#activeModelInput').attr('placeholder', entry.default_model || '');
    $('#activeModelHelp').text(App.t(isOr ? 'prov.model_help_or' : (prov === 'local' ? 'prov.model_help_local' : 'prov.model_help_other')));
  }

  function activeModelValue() {
    const prov = $('#activeProvider').val();
    if (prov === 'openrouter') return activePicker.getValue();
    if (prov === 'local') return '';
    return ($('#activeModelInput').val() || '').trim();
  }

  function saveActive($btn) {
    const payload = {
      provider: $('#activeProvider').val(),
      model: activeModelValue(),
      free_only: $('#freeOnly').is(':checked'),
      fallback_models: P.fallback.slice()
    };
    S.busy($btn, true);
    return S.api('PUT', '/api/providers/active', payload).then(function (a) {
      P.active = a;
      App.toast('success', App.t('settings.saved'));
      markActive();
    }).finally(function () { S.busy($btn, false); });
  }

  function markActive() {
    const act = P.active.provider;
    $('#providerCards .prov-card').each(function () {
      const on = $(this).closest('[data-prov]').attr('data-prov') === act;
      $(this).toggleClass('is-active', on);
      $(this).find('.badge-active').toggleClass('d-none', !on);
    });
  }

  /* ------------------------------------------------------------------ provider cards */
  function cardHtml(p) {
    const n = S.esc(p.name);
    const showKey = p.needs_key || p.name === 'custom';
    const showModel = p.name !== 'openrouter' && p.name !== 'local';
    let h = '<div class="col-12 col-lg-6" data-prov="' + n + '"><div class="card card-soft settings-card prov-card h-100"><div class="card-body">';
    h += '<div class="d-flex flex-wrap align-items-center gap-2 mb-3"><h3 class="h6 mb-0 me-auto">' + S.esc(p.label) + '</h3>';
    if (p.supports_vision) h += '<i class="bi bi-eye text-primary" title="' + S.esc(App.t('prov.vision')) + '" aria-label="' + S.esc(App.t('prov.vision')) + '"></i>';
    h += '<span class="badge text-bg-primary badge-active d-none">' + S.esc(App.t('prov.badge_active')) + '</span>';
    h += '<span class="badge badge-conf"></span></div>';
    if (p.name === 'local') {
      h += '<p class="small text-body-secondary">' + S.esc(App.t('prov.local_desc')) + '</p>' +
        '<p class="small"><a href="#local" class="go-local">' + S.esc(App.t('prov.local_manage')) + '</a></p>';
    }
    if (showKey) {
      h += '<div class="mb-2"><div class="small text-body-secondary">' + S.esc(App.t('prov.current_key')) + '</div>' +
        '<span class="key-masked key-shown"></span></div>';
      if (p.name === 'openrouter') h += '<div class="small text-body-secondary mb-2"><i class="bi bi-info-circle" aria-hidden="true"></i> ' + S.esc(App.t('prov.env_note')) + '</div>';
      h += '<div class="mb-3"><label class="form-label" for="key-' + n + '">' + S.esc(App.t('prov.api_key_new')) + '</label>' +
        '<input id="key-' + n + '" type="password" class="form-control f-key" autocomplete="new-password" spellcheck="false" dir="ltr" placeholder="' +
        S.esc(App.t('prov.api_key_placeholder')) + '"></div>';
    }
    if (p.needs_base_url) {
      h += '<div class="mb-3"><label class="form-label" for="url-' + n + '">' + S.esc(App.t('prov.base_url')) + '</label>' +
        '<input id="url-' + n + '" type="url" class="form-control f-url" dir="ltr" placeholder="https://host/v1" value="' + S.esc(p.base_url) + '"></div>';
    }
    if (showModel) {
      h += '<div class="mb-3"><label class="form-label" for="model-' + n + '">' + S.esc(App.t('prov.model')) + '</label>' +
        '<input id="model-' + n + '" class="form-control f-model" dir="ltr" placeholder="' + S.esc(p.default_model || '') + '" value="' + S.esc(p.model) + '"></div>';
    }
    h += '<div class="d-flex flex-wrap gap-2">';
    if (p.name !== 'local') h += '<button type="button" class="btn btn-primary tap-target b-save"><i class="bi bi-check2" aria-hidden="true"></i> ' + S.esc(App.t('settings.save')) + '</button>';
    h += '<button type="button" class="btn btn-outline-secondary tap-target b-test"><i class="bi bi-plug" aria-hidden="true"></i> ' + S.esc(App.t('prov.test')) + '</button>';
    if (showKey) h += '<button type="button" class="btn btn-outline-danger tap-target b-clear d-none"><i class="bi bi-trash" aria-hidden="true"></i> ' + S.esc(App.t('prov.clear_key')) + '</button>';
    h += '</div><div class="test-result mt-3" role="status" aria-live="polite"></div></div></div></div>';
    return h;
  }

  function updateCard($col, p) {
    $col.find('.key-shown').text(p.key_masked || App.t(p.env_key ? 'prov.key_from_env' : 'prov.no_key'));
    $col.find('.b-clear').toggleClass('d-none', !p.key_masked);
    $col.find('.badge-conf').removeClass('text-bg-success text-bg-secondary')
      .addClass(p.configured ? 'text-bg-success' : 'text-bg-secondary')
      .text(App.t(p.configured ? 'prov.configured' : 'prov.not_configured'));
  }

  function showResult($col, ok, msg) {
    $col.find('.test-result').html('<div class="alert alert-' + (ok ? 'success' : 'danger') + ' py-2 mb-0" role="alert"><i class="bi bi-' +
      (ok ? 'check-circle' : 'x-octagon') + ' me-1" aria-hidden="true"></i><span dir="auto">' + S.esc(msg) + '</span></div>');
  }

  function findProv(name) { return P.providers.filter(function (p) { return p.name === name; })[0]; }

  function bindCards() {
    const $root = $('#providerCards');
    $root.on('click', '.go-local', function (e) {
      e.preventDefault();
      bootstrap.Tab.getOrCreateInstance(document.querySelector('#settingsTabs [data-tab="local"]')).show();
    });
    $root.on('click', '.b-save', function () {
      const $b = $(this), $col = $b.closest('[data-prov]'), name = $col.attr('data-prov');
      const body = {};
      const key = $col.find('.f-key').val();
      if (key && key.trim()) body.api_key = key.trim();
      if ($col.find('.f-url').length) {
        body.base_url = $col.find('.f-url').val().trim();
        if (name === 'custom' && !body.base_url) { App.toast('warning', App.t('prov.base_url_required')); $col.find('.f-url').trigger('focus'); return; }
      }
      if ($col.find('.f-model').length) body.model = $col.find('.f-model').val().trim();
      S.busy($b, true);
      S.api('PUT', '/api/providers/' + encodeURIComponent(name), body).then(function (row) {
        const i = P.providers.findIndex(function (p) { return p.name === name; });
        if (i >= 0) P.providers[i] = $.extend({}, P.providers[i], row);
        $col.find('.f-key').val('');
        updateCard($col, P.providers[i]);
        App.toast('success', App.t('prov.saved'));
      }).finally(function () { S.busy($b, false); });
    });
    $root.on('click', '.b-clear', function () {
      const $b = $(this), $col = $b.closest('[data-prov]'), name = $col.attr('data-prov');
      App.confirm({ title: App.t('prov.clear_key_title'), text: App.t('prov.clear_key_text'), confirmText: App.t('prov.clear_key'), danger: true }).then(function (ok) {
        if (!ok) return;
        S.api('PUT', '/api/providers/' + encodeURIComponent(name), { clear_key: true }).then(function (row) {
          const i = P.providers.findIndex(function (p) { return p.name === name; });
          P.providers[i] = $.extend({}, P.providers[i], row);
          updateCard($col, P.providers[i]);
          App.toast('success', App.t('prov.key_cleared'));
        });
      });
    });
    $root.on('click', '.b-test', function () {
      const $b = $(this), $col = $b.closest('[data-prov]'), name = $col.attr('data-prov');
      const body = {};
      const key = ($col.find('.f-key').val() || '').trim();
      if (key) body.api_key = key;
      if ($col.find('.f-url').length) body.base_url = $col.find('.f-url').val().trim();
      const mdl = $col.find('.f-model').length ? $col.find('.f-model').val().trim() : '';
      if (mdl) body.model = mdl;
      S.busy($b, true);
      $col.find('.test-result').empty();
      S.api('POST', '/api/providers/' + encodeURIComponent(name) + '/test', body, { noToast: true }).then(function (r) {
        showResult($col, r.ok, r.message || App.t(r.ok ? 'prov.test_ok' : 'prov.test_failed'));
        App.toast(r.ok ? 'success' : 'error', r.ok ? App.t('prov.test_ok') : App.t('prov.test_failed'));
      }).catch(function (e) {
        showResult($col, false, S.errText(e));
        App.toast('error', App.t('prov.test_failed'));
      }).finally(function () { S.busy($b, false); });
    });
  }

  /* ------------------------------------------------------------------ init */
  S.tabs.providers = function () {
    $('#activeSkeleton').html(App.skeleton(3));
    $('#providerSkeleton').html(App.skeleton(6));

    S.api('GET', '/api/providers').then(function (res) {
      P.providers = res.providers || [];
      P.active = res.active || {};
      P.freeOnly = P.active.free_only !== false;
      P.fallback = (P.active.fallback_models || []).slice();

      // active card
      $('#activeProvider').html(P.providers.map(function (p) {
        return '<option value="' + S.esc(p.name) + '">' + S.esc(p.label) + '</option>';
      }).join('')).val(P.active.provider);
      $('#activeModelWrap').html('<div id="activeModelPicker"></div><input id="activeModelInput" class="form-control" dir="ltr" autocomplete="off">');
      activePicker = ModelPicker($('#activeModelPicker'), { allowAuto: true });
      activePicker.setFreeOnly(P.freeOnly);
      activePicker.setValue(P.active.model || '');
      $('#activeModelInput').val(P.active.model || '');
      fallbackPicker = ModelPicker($('#fallbackPickerWrap'), { allowAuto: false });
      fallbackPicker.setFreeOnly(P.freeOnly);
      $('#freeOnly').prop('checked', P.freeOnly);
      syncActiveModelControl();
      $('#activeSkeleton').empty();
      $('#activeFields').removeClass('d-none');
      renderFallback();

      // cards
      $('#providerCards').html(P.providers.map(cardHtml).join(''));
      P.providers.forEach(function (p) { updateCard($('#providerCards [data-prov="' + p.name + '"]'), p); });
      markActive();

      loadModels(false);
    }).catch(function () { $('#activeSkeleton, #providerSkeleton').empty(); });

    $('#activeProvider').on('change', syncActiveModelControl);
    $('#freeOnly').on('change', function () {
      P.freeOnly = this.checked;
      loadModels(false);
    });
    $('#orRefresh').on('click', function () {
      const $b = $(this); S.busy($b, true);
      loadModels(true).finally(function () { S.busy($b, false); });
    });
    $('#activeSave').on('click', function () { saveActive($(this)); });
    $('#orSave').on('click', function () { saveActive($(this)); });
    bindFallback();
    bindCards();
  };
})(jQuery);
