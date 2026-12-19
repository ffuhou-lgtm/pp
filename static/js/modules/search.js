/* ==========================================================================
   modules/search.js — панель поиска под шапкой + история запросов
   ========================================================================== */

(function () {
  'use strict';

  var panel = document.querySelector('[data-search-panel]');
  if (!panel) return;

  var input = panel.querySelector('input[type="search"], input[name="q"]');
  var historyList = panel.querySelector('[data-search-history]');
  var clearBtn = panel.querySelector('[data-search-clear]');
  var STORAGE_KEY = 'gt:search-history';

  /* Куда ведёт поиск, спрашиваем у самой формы.

     Раньше здесь стояло 'search.html' — адрес статической версии, да ещё
     относительный. На Django страница поиска живёт по /search/, и каждая
     строка в «Вы искали» вела в никуда. В статической версии было не
     лучше: со страницы в подпапке ссылка указывала на несуществующий
     файл рядом с ней. */
  var form = panel.querySelector('form');
  var searchUrl = (form && form.getAttribute('action')) || 'search.html';

  function readHistory() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY)) || [];
    } catch (e) {
      return [];
    }
  }

  function writeHistory(items) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, 6)));
    } catch (e) {
      /* приватный режим — просто игнорируем */
    }
  }

  function renderHistory() {
    if (!historyList) return;
    var items = readHistory();
    historyList.innerHTML = '';
    items.forEach(function (value) {
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = searchUrl + '?q=' + encodeURIComponent(value);
      a.textContent = value;
      li.appendChild(a);
      historyList.appendChild(li);
    });
  }

  function toggle(force) {
    var isOpen = typeof force === 'boolean' ? force : !panel.classList.contains('is-open');
    panel.classList.toggle('is-open', isOpen);
    panel.setAttribute('aria-hidden', isOpen ? 'false' : 'true');
    if (isOpen && input) input.focus({ preventScroll: true });
  }

  document.addEventListener('click', function (event) {
    if (event.target.closest('[data-search-open]')) {
      event.preventDefault();
      toggle();
      return;
    }
    if (event.target.closest('[data-search-close]')) {
      event.preventDefault();
      toggle(false);
      return;
    }
    if (panel.classList.contains('is-open') && !event.target.closest('[data-search-panel]')) {
      toggle(false);
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') toggle(false);
  });

  if (form) {
    form.addEventListener('submit', function () {
      if (!input || !input.value.trim()) return;
      var items = readHistory().filter(function (v) {
        return v !== input.value.trim();
      });
      items.unshift(input.value.trim());
      writeHistory(items);
    });
  }

  if (clearBtn) {
    clearBtn.addEventListener('click', function () {
      writeHistory([]);
      renderHistory();
    });
  }

  renderHistory();
})();
