/* Settings page bootstrap: tab navigation (nav-tabs on desktop, select on mobile), lazy tab initialisation. */
(function ($) {
  'use strict';
  App.onReady(function () {
    const S = window.SettingsPage;
    document.title = App.t('settings.title') + ' - ' + App.t('common.app_name');
    const inited = {};

    function onShown(name) {
      if (!inited[name]) {
        inited[name] = true;
        try { (S.tabs[name] || $.noop)(); } catch (e) { console.error('settings tab', name, e); }
      }
      $('#tabSelect').val(name);
      if (history.replaceState) history.replaceState(null, '', '#' + name);
    }

    function show(name) {
      const btn = document.querySelector('#settingsTabs [data-tab="' + name + '"]');
      if (!btn) return false;
      bootstrap.Tab.getOrCreateInstance(btn).show();
      return true;
    }

    $('#settingsTabs [data-bs-toggle="tab"]').on('shown.bs.tab', function (e) {
      onShown($(e.target).attr('data-tab'));
    });
    $('#tabSelect').on('change', function () { show(this.value); });

    const wanted = (location.hash || '').replace('#', '');
    const first = $('#settingsTabs [data-tab]').first().attr('data-tab');
    if (!show(wanted)) show(first);
  });
})(jQuery);
