/* Settings -> Users tab (admin). Table on desktop, stacked cards on mobile (CSS .stack-table). */
(function ($) {
  'use strict';
  const S = window.SettingsPage;
  let users = [], resetId = null;

  function row(u) {
    const me = u.id === App.user.id;
    const name = S.esc(u.username);
    const roleSel = '<select class="form-select form-select-sm u-role" ' + (me ? 'disabled ' : '') + 'aria-label="' + S.esc(App.t('users.role')) + ': ' + name + '">' +
      ['hr', 'admin'].map(function (r) { return '<option value="' + r + '"' + (u.role === r ? ' selected' : '') + '>' + S.esc(App.t(`users.role_${r}`)) + '</option>'; }).join('') + '</select>';
    return '<tr data-id="' + S.esc(u.id) + '">' +
      '<td data-label="' + S.esc(App.t('users.username')) + '"><strong dir="auto">' + name + '</strong>' +
      (me ? ' <span class="badge text-bg-info">' + S.esc(App.t('users.you')) + '</span>' : '') + '</td>' +
      '<td data-label="' + S.esc(App.t('users.role')) + '">' + roleSel + '</td>' +
      '<td data-label="' + S.esc(App.t('users.status')) + '"><div class="form-check form-switch mb-0"><input class="form-check-input u-active" type="checkbox" role="switch" id="uact-' + S.esc(u.id) + '" ' +
      (u.active ? 'checked ' : '') + (me ? 'disabled ' : '') + '><label class="form-check-label" for="uact-' + S.esc(u.id) + '">' +
      S.esc(App.t(u.active ? 'users.active' : 'users.inactive')) + '</label></div></td>' +
      '<td data-label="' + S.esc(App.t('users.created')) + '">' + S.esc(u.created_at ? App.fmtDate(u.created_at) : '–') + '</td>' +
      '<td data-label="' + S.esc(App.t('users.last_login')) + '">' + S.esc(u.last_login ? App.fmtDateTime(u.last_login) : '–') + '</td>' +
      '<td class="actions"><button type="button" class="btn btn-outline-secondary btn-sm tap-target u-reset" aria-label="' + S.esc(App.t('users.reset_password')) + ': ' + name + '">' +
      '<i class="bi bi-key" aria-hidden="true"></i> <span>' + S.esc(App.t('users.reset_password')) + '</span></button>' +
      '<button type="button" class="btn btn-outline-danger btn-sm tap-target u-del" ' + (me ? 'disabled ' : '') + 'aria-label="' + S.esc(App.t('users.delete')) + ': ' + name + '">' +
      '<i class="bi bi-trash" aria-hidden="true"></i> <span>' + S.esc(App.t('users.delete')) + '</span></button></td></tr>';
  }

  function render() {
    if (!users.length) { $('#usersBox').html(App.emptyState({ icon: 'people', title: App.t('users.empty'), text: '' })); return; }
    $('#usersBox').html('<div class="table-responsive"><table class="table align-middle stack-table mb-0"><thead><tr>' +
      ['username', 'role', 'status', 'created', 'last_login'].map(function (k) { return '<th scope="col">' + S.esc(App.t('users.' + k)) + '</th>'; }).join('') +
      '<th scope="col"><span class="visually-hidden">' + S.esc(App.t('users.actions')) + '</span></th></tr></thead><tbody>' +
      users.map(row).join('') + '</tbody></table></div>');
  }

  function load() {
    $('#usersBox').html(App.skeleton(4));
    return S.api('GET', '/api/users').then(function (list) { users = list || []; render(); })
      .catch(function () { $('#usersBox').empty(); });
  }

  function find(el) { const id = Number($(el).closest('tr').attr('data-id')); return users.filter(function (u) { return u.id === id; })[0]; }

  function modal(id) { return bootstrap.Modal.getOrCreateInstance(document.getElementById(id)); }

  S.tabs.users = function () {
    load();

    $('#usersBox').on('change', '.u-active', function () {
      const u = find(this), $cb = $(this), want = this.checked;
      S.api('PUT', '/api/users/' + u.id, { active: want }).then(function (res) {
        u.active = res && res.active !== undefined ? res.active : want;
        App.toast('success', App.t(u.active ? 'users.activated' : 'users.deactivated'));
        render();
      }).catch(function () { $cb.prop('checked', !want); });
    });
    $('#usersBox').on('change', '.u-role', function () {
      const u = find(this), $sel = $(this), want = this.value;
      S.api('PUT', '/api/users/' + u.id, { role: want }).then(function () {
        u.role = want; App.toast('success', App.t('settings.saved'));
      }).catch(function () { $sel.val(u.role); });
    });
    $('#usersBox').on('click', '.u-del', function () {
      const u = find(this);
      App.confirm({ title: App.t('users.delete_title'), text: App.t('users.delete_text', { name: u.username }),
        confirmText: App.t('users.delete'), danger: true }).then(function (ok) {
        if (!ok) return;
        S.api('DELETE', '/api/users/' + u.id).then(function () {
          App.toast('success', App.t('users.deleted'));
          users = users.filter(function (x) { return x.id !== u.id; });
          render();
        });
      });
    });
    $('#usersBox').on('click', '.u-reset', function () {
      const u = find(this);
      resetId = u.id;
      $('#resetUserName').text(u.username);
      $('#resetPassword').val('');
      modal('resetModal').show();
    });

    $('#userAddBtn').on('click', function () {
      $('#userForm')[0].reset();
      modal('userModal').show();
    });
    $('#userModal, #resetModal').on('shown.bs.modal', function () { $(this).find('input:visible').first().trigger('focus'); });

    $('#userForm').on('submit', function (ev) {
      ev.preventDefault();
      const body = { username: $('#newUsername').val().trim(), password: $('#newPassword').val(), role: $('#newRole').val() };
      if (!body.username) { $('#newUsername').trigger('focus'); App.toast('warning', App.t('users.username_required')); return; }
      if (body.password.length < 8) { $('#newPassword').trigger('focus'); App.toast('warning', App.t('users.password_rules')); return; }
      const $b = $('#userSave');
      S.busy($b, true);
      S.api('POST', '/api/users', body).then(function (u) {
        users.push(u);
        render();
        modal('userModal').hide();
        App.toast('success', App.t('users.created_ok', { name: body.username }));
      }).finally(function () { S.busy($b, false); });
    });

    $('#resetForm').on('submit', function (ev) {
      ev.preventDefault();
      const pw = $('#resetPassword').val();
      if (pw.length < 8) { $('#resetPassword').trigger('focus'); App.toast('warning', App.t('users.password_rules')); return; }
      const $b = $('#resetSave');
      S.busy($b, true);
      S.api('POST', '/api/users/' + resetId + '/password', { password: pw }).then(function () {
        modal('resetModal').hide();
        App.toast('success', App.t('users.password_changed'));
      }).finally(function () { S.busy($b, false); });
    });
  };
})(jQuery);
