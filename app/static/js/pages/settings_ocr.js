/* Settings -> OCR tab. */
(function ($) {
  'use strict';
  const S = window.SettingsPage;
  const KNOWN = ['eng', 'ara', 'ckb'];
  let extra = [];   // languages in the stored value that have no checkbox (kept as they are)

  function parseLangs(v) { return String(v || '').split('+').map(function (x) { return x.trim(); }).filter(Boolean); }

  function currentLangs() {
    const chosen = KNOWN.filter(function (k) { return $('#ocr' + k.charAt(0).toUpperCase() + k.slice(1)).is(':checked'); });
    return chosen.concat(extra).join('+');
  }
  function syncValue() { $('#ocrLangsValue').text(currentLangs() || '–'); }

  function chips(list) {
    if (!list || !list.length) return '<span class="text-body-secondary">–</span>';
    return list.map(function (l) { return '<span class="chip me-1 mb-1 ltr" dir="ltr">' + S.esc(l) + '</span>'; }).join('');
  }

  function loadStatus() {
    $('#ocrStatus').html(App.skeleton(4));
    return S.api('GET', '/api/ocr/status').then(function (r) {
      const ok = !!r.tesseract;
      let h = '<dl class="row mb-3">' +
        '<dt class="col-sm-5">' + S.esc(App.t('ocr.tesseract')) + '</dt><dd class="col-sm-7"><span class="badge ' +
        (ok ? 'text-bg-success' : 'text-bg-danger') + '">' + S.esc(App.t(ok ? 'ocr.installed' : 'ocr.missing')) + '</span>' +
        (r.version ? ' <span class="ltr" dir="ltr">' + S.esc(r.version) + '</span>' : '') + '</dd>' +
        '<dt class="col-sm-5">' + S.esc(App.t('ocr.requested')) + '</dt><dd class="col-sm-7"><code dir="ltr">' + S.esc(r.langs_requested) + '</code></dd>' +
        '<dt class="col-sm-5">' + S.esc(App.t('ocr.resolved')) + '</dt><dd class="col-sm-7"><code dir="ltr">' + S.esc(r.langs_resolved) + '</code></dd>' +
        '<dt class="col-sm-5">' + S.esc(App.t('ocr.available')) + '</dt><dd class="col-sm-7">' + chips(r.langs_available) + '</dd></dl>';
      if (!ok) h += '<div class="alert alert-danger">' + S.esc(App.t('ocr.missing_help')) + '</div>';
      h += '<div class="alert alert-info mb-0" role="note"><i class="bi bi-info-circle me-1" aria-hidden="true"></i>' +
        S.esc(App.t('ocr.ckb_note')) + '</div>';
      $('#ocrStatus').html(h);
    }).catch(function () { $('#ocrStatus').empty(); });
  }

  S.tabs.ocr = function () {
    S.loadSettings().then(function (s) {
      const langs = parseLangs(s.ocr_langs);
      extra = langs.filter(function (l) { return KNOWN.indexOf(l) === -1; });
      $('#ocrEng').prop('checked', langs.indexOf('eng') !== -1);
      $('#ocrAra').prop('checked', langs.indexOf('ara') !== -1);
      $('#ocrCkb').prop('checked', langs.indexOf('ckb') !== -1);
      $('#ocrConf, #ocrConfRange').val(s.ocr_conf_threshold);
      syncValue();
    });
    $('#ocrLangBoxes input').on('change', syncValue);
    $('#ocrConfRange').on('input', function () { $('#ocrConf').val(this.value); });
    $('#ocrConf').on('input', function () { $('#ocrConfRange').val(this.value); });
    $('#ocrRefresh').on('click', loadStatus);
    $('#ocrForm').on('submit', function (ev) {
      ev.preventDefault();
      const langs = currentLangs(), conf = Number($('#ocrConf').val());
      if (!langs) { App.toast('warning', App.t('ocr.pick_one')); $('#ocrEng').trigger('focus'); return; }
      if (!(conf >= 0 && conf <= 100)) { App.toast('warning', App.t('settings.err_range')); $('#ocrConf').trigger('focus'); return; }
      const $b = $('#ocrSave');
      S.busy($b, true);
      S.api('PUT', '/api/settings', { ocr_langs: langs, ocr_conf_threshold: conf }).then(function (s) {
        S.state.settings = s;
        App.toast('success', App.t('settings.saved'));
        loadStatus();
      }).finally(function () { S.busy($b, false); });
    });
    loadStatus();
  };
})(jQuery);
