/* ==========================================================================
   main.js — общие сценарии сайта GOLDENTOMORROW
   ========================================================================== */

(function () {
  'use strict';

  /* --- Год в подвале -------------------------------------------------- */
  document.querySelectorAll('[data-year]').forEach(function (node) {
    node.textContent = String(new Date().getFullYear());
  });

  /* Избранное и корзина живут в modules/store.js: там они ещё и
     сохраняются между заходами. */

  /* Выбор размера на карточке товара — modules/product.js. Прежний
     обработчик здесь подсвечивал и распроданный размер, если по нему
     нажать, хотя выбрать его нельзя. */

  /* Ярлыки разделов каталога — обычные ссылки: раздел выбирает сервер.
     Прежний обработчик отменял переход и только красил ярлык. */

  /* --- Мягкая валидация форм ------------------------------------------- */
  document.querySelectorAll('form[data-validate]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (form.checkValidity()) return;
      event.preventDefault();
      var invalid = form.querySelector(':invalid');
      if (invalid) invalid.focus();
      form.classList.add('was-validated');
    });
  });

  /* --- Подстановка поискового запроса из адресной строки ---------------- */
  var params = new URLSearchParams(window.location.search);
  var query = params.get('q');
  if (query) {
    document.querySelectorAll('[data-query]').forEach(function (node) {
      node.textContent = query;
    });
    document.querySelectorAll('input[name="q"]').forEach(function (node) {
      node.value = query;
    });
  }
})();

/* --- Подсветка текущего раздела в навигации ---------------------------- */
(function () {
  'use strict';

  var here = location.pathname.split('/').pop() || 'index.html';

  document.querySelectorAll('.masthead__link, .mainnav__link, .colophon__link').forEach(function (link) {
    var href = (link.getAttribute('href') || '').split('/').pop().split('?')[0].split('#')[0];
    if (href && href === here) {
      link.setAttribute('aria-current', 'page');
    }
  });
})();
