/* ==========================================================================
   modules/autosubmit.js — отправка формы при изменении поля

   Раньше в корзине стоял onchange="this.form.submit()". Обработчики прямо
   в разметке запрещает политика безопасности содержимого, поэтому поле
   помечается атрибутом data-autosubmit, а отправку делает этот модуль.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('change', function (event) {
    var field = event.target.closest && event.target.closest('[data-autosubmit]');
    if (!field || !field.form) return;
    if (typeof field.form.requestSubmit === 'function') {
      field.form.requestSubmit();
    } else {
      field.form.submit();
    }
  });
})();
