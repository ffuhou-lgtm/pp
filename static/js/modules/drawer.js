/* ==========================================================================
   modules/drawer.js — боковые шторки (меню, вход, контакты, фильтры)

   Разметка:
     <button data-drawer-open="menu">…</button>
     <aside class="drawer" id="menu" data-drawer>…</aside>
     <div class="overlay" data-scrim></div>
   ========================================================================== */

(function () {
  'use strict';

  var overlay = document.querySelector('[data-scrim]');
  var drawers = Array.prototype.slice.call(document.querySelectorAll('[data-drawer]'));
  if (!drawers.length) return;

  var lastFocused = null;

  function lockScroll(locked) {
    var body = document.body;
    // Шапка поверх кадра позиционируется от окна, а не от потока,
    // поэтому отступ под исчезнувшую полосу прокрутки ей нужен отдельно.
    var fixedHead = document.querySelector('.masthead--over');

    if (locked) {
      var scrollbar = window.innerWidth - document.documentElement.clientWidth;
      body.style.overflow = 'hidden';
      if (scrollbar > 0) {
        body.style.paddingRight = scrollbar + 'px';
        if (fixedHead) fixedHead.style.paddingRight = scrollbar + 'px';
      }
    } else {
      body.style.overflow = '';
      body.style.paddingRight = '';
      if (fixedHead) fixedHead.style.paddingRight = '';
    }
  }

  function closeAll() {
    var wasOpen = false;
    drawers.forEach(function (drawer) {
      if (drawer.classList.contains('is-open')) wasOpen = true;
      drawer.classList.remove('is-open');
      drawer.setAttribute('aria-hidden', 'true');
    });
    if (overlay) overlay.classList.remove('is-open');
    lockScroll(false);
    if (wasOpen && lastFocused && typeof lastFocused.focus === 'function') {
      lastFocused.focus();
    }
  }

  function open(id, trigger) {
    var drawer = document.getElementById(id);
    if (!drawer) return;
    lastFocused = trigger || document.activeElement;
    closeAll();
    drawer.classList.add('is-open');
    drawer.setAttribute('aria-hidden', 'false');
    if (overlay) overlay.classList.add('is-open');
    lockScroll(true);
    var focusable = drawer.querySelector(
      'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    if (focusable) focusable.focus({ preventScroll: true });
  }

  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-drawer-open]');
    if (opener) {
      event.preventDefault();
      open(opener.getAttribute('data-drawer-open'), opener);
      return;
    }
    if (event.target.closest('[data-drawer-close]')) {
      event.preventDefault();
      closeAll();
    }
  });

  if (overlay) overlay.addEventListener('click', closeAll);

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeAll();
  });

  // Ловушка фокуса внутри открытой шторки
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Tab') return;
    var drawer = document.querySelector('[data-drawer].is-open');
    if (!drawer) return;
    var items = drawer.querySelectorAll(
      'a[href], button:not([disabled]), input:not([type="hidden"]), select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    if (!items.length) return;
    var first = items[0];
    var last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
})();
