/* ==========================================================================
   modules/dropdown.js — выпадающий список сортировки каталога
   ========================================================================== */

(function () {
  'use strict';

  function closeAll(except) {
    document.querySelectorAll('.dropdown__menu.is-open').forEach(function (menu) {
      if (menu === except) return;
      menu.classList.remove('is-open');
      var trigger = menu.parentElement.querySelector('[data-dropdown-trigger]');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
    });
  }

  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-dropdown-trigger]');

    if (trigger) {
      event.preventDefault();
      var menu = trigger.parentElement.querySelector('.dropdown__menu');
      if (!menu) return;
      var willOpen = !menu.classList.contains('is-open');
      closeAll(menu);
      menu.classList.toggle('is-open', willOpen);
      trigger.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      return;
    }

    var item = event.target.closest('.dropdown__item');
    if (item) {
      var box = item.closest('.dropdown');
      var label = box && box.querySelector('[data-dropdown-label]');
      if (label) label.textContent = item.textContent.trim();
      closeAll();
      return;
    }

    closeAll();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeAll();
  });
})();
