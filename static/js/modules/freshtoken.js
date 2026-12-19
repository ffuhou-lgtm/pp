/* ==========================================================================
   modules/freshtoken.js — свежий токен для форм на странице из памяти

   «Назад» и восстановленная вкладка показывают страницу такой, какой она
   была, — вместе с токеном защиты (CSRF) в формах. Если за это время
   человек вошёл или вышел, токен сменился, и вход или регистрация из
   шторки получали отказ «Форма устарела». Поэтому на такой странице
   берём у сайта свежий токен (/csrf-token/) и подставляем во все формы.

   Не получилось — не страшно: на входе и регистрации отказ теперь не
   тупик, сайт сам откроет форму заново (csrf_failure в main/views.py).
   ========================================================================== */
(function () {
  'use strict';

  function refresh() {
    var inputs = document.querySelectorAll('input[name="csrfmiddlewaretoken"]');
    if (!inputs.length || !window.fetch) return;
    fetch('/csrf-token/', { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        if (!data || !data.token) return;
        inputs.forEach(function (input) { input.value = data.token; });
      })
      .catch(function () { /* сеть пропала — сработает запасной путь на сервере */ });
  }

  // Страница загружена переходом «Назад»/«Вперёд» из кэша браузера
  var nav = window.performance && performance.getEntriesByType &&
    performance.getEntriesByType('navigation')[0];
  if (nav && nav.type === 'back_forward') refresh();

  // Страница достана целиком из памяти (bfcache) — скрипты при этом не
  // запускаются заново, поэтому ловим событие показа
  window.addEventListener('pageshow', function (event) {
    if (event.persisted) refresh();
  });
})();
