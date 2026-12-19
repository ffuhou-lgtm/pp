/* ==========================================================================
   modules/catalog.js — теги-категории, сортировка и счётчик витрины

   Фильтр работает на уже загруженной странице, поэтому кнопки честно
   меняют то, что видно, а счётчик показывает реальное число карточек,
   а не подпись из макета.
   ========================================================================== */

(function () {
  'use strict';

  var grid = document.querySelector('[data-grid]');
  if (!grid) return;

  var cards = Array.prototype.slice.call(grid.querySelectorAll('[data-look]'));
  var tags = document.querySelector('[data-filter-tags]');
  var counter = document.querySelector('[data-filter-count]');
  var empty = document.querySelector('[data-empty]');
  var order = cards.slice();
  var active = 'all';

  /* Поиск делает сервер — по названию и по артикулу. Прежний фильтр по
     названию на странице прятал найденное по артикулу. */

  function plural(n) {
    var ten = n % 100;
    if (ten > 10 && ten < 20) return 'позиций';
    var one = n % 10;
    if (one === 1) return 'позиция';
    if (one >= 2 && one <= 4) return 'позиции';
    return 'позиций';
  }

  function apply() {
    var shown = 0;
    cards.forEach(function (card) {
      var byTag = active === 'all' || card.getAttribute('data-category') === active;
      /* На странице избранного store.js уже отсеял неотложенное —
         его решение важнее фильтра по разделу. */
      var kept = !card.hasAttribute('data-wish-hidden');
      var fits = kept && byTag;
      card.hidden = !fits;
      if (fits) shown++;
    });

    if (counter) counter.textContent = shown + ' ' + plural(shown);
    if (empty) empty.hidden = shown > 0;
  }

  /* Сердечко сняли прямо на странице избранного — пересчитываем */
  document.addEventListener('gt:wish-changed', apply);

  if (tags) {
    tags.addEventListener('click', function (event) {
      var btn = event.target.closest('[data-filter]');
      if (!btn) return;
      event.preventDefault();
      active = btn.getAttribute('data-filter');
      tags.querySelectorAll('[data-filter]').forEach(function (b) {
        b.classList.toggle('is-active', b === btn);
      });
      apply();
    });
  }

  document.querySelectorAll('[data-sort]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var mode = btn.getAttribute('data-sort');
      var list = order.slice();

      if (mode !== 'default') {
        list.sort(function (a, b) {
          var pa = price(a), pb = price(b);
          return mode === 'asc' ? pa - pb : pb - pa;
        });
      }

      list.forEach(function (card) { grid.appendChild(card); });
    });
  });

  function price(card) {
    var node = card.querySelector('.look__price');
    if (!node) return 0;
    // берём последнее число: перед ним может стоять зачёркнутая старая цена
    var nums = node.textContent.replace(/ /g, ' ').match(/[\d\s]+(?=\s*₽)/g);
    if (!nums || !nums.length) return 0;
    return parseInt(nums[nums.length - 1].replace(/\s/g, ''), 10) || 0;
  }

  apply();
})();
