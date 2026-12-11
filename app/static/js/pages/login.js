/* Login page: client side required-field hints, password reveal, double-submit guard. */
App.onReady(function () {
  'use strict';

  var $form = $('#login-form');
  var $user = $('#username');
  var $pass = $('#password');

  $('#toggle-password').on('click', function () {
    var show = $pass.attr('type') === 'password';
    $pass.attr('type', show ? 'text' : 'password');
    var key = show ? 'auth.hide_password' : 'auth.show_password';
    $(this).attr('aria-pressed', show ? 'true' : 'false')
      .attr('aria-label', App.t(key)).attr('title', App.t(key))
      .attr('data-i18n-aria-label', key).attr('data-i18n-title', key)
      .find('i').attr('class', 'bi ' + (show ? 'bi-eye-slash' : 'bi-eye'));
  });

  $form.on('input', 'input', function () { $(this).removeClass('is-invalid').removeAttr('aria-invalid'); });

  $form.on('submit', function (e) {
    var bad = [];
    [$user, $pass].forEach(function ($el) {
      var empty = !$.trim($el.val());
      $el.toggleClass('is-invalid', empty);
      if (empty) { $el.attr('aria-invalid', 'true'); bad.push($el); }
    });
    if (bad.length) {
      e.preventDefault();
      bad[0].trigger('focus');
      return;
    }
    $('#btn-login').prop('disabled', true);
    $('#btn-login-label').text(App.t('auth.signing_in'));
  });

  // refresh the CSRF token if the page was restored from the bfcache after a long time
  window.addEventListener('pageshow', function (ev) {
    if (ev.persisted) location.reload();
  });

  ($user.val() ? $pass : $user).trigger('focus');
});
