/* ==========================================================================
   modules/product.js — карточка товара: размер, кадры, панель покупки

   Размер. Выбор — это радиокнопки формы #buy, подсветку даёт CSS
   (:has(input:checked)). Скрипт лишь ставит класс is-picked для старых
   браузеров и держит в курсе панель внизу экрана.

   Кадры на телефоне листаются вбок — счётчик «2 / 5» показывает, где мы.

   Панель покупки (телефон). Внизу экрана: «Размер M» и «В корзину».
   Размер выбирается во всплывающем списке — это те же радиокнопки,
   поэтому в корзину уходит то же, что видно в списке на странице. Нажали
   «В корзину», не выбрав размер, — откроется список, и после выбора вещь
   сразу ляжет в корзину. Без скрипта панели нет — остаётся кнопка формы.
   ========================================================================== */
(function () {
  'use strict';

  var form = document.getElementById('buy');
  if (!form) return;

  var radios = Array.prototype.slice.call(form.querySelectorAll('input[name="size"]'));
  var bar = document.querySelector('[data-buybar]');
  var sheet = document.querySelector('[data-sheet]');
  var value = document.querySelector('[data-buybar-size]');
  var addAfterPick = false;

  function picked() {
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) return radios[i];
    }
    return null;
  }

  function sync() {
    var current = picked();
    radios.forEach(function (radio) {
      var label = radio.closest('.product__size');
      if (label) label.classList.toggle('is-picked', radio.checked);
    });
    if (value) value.textContent = current ? current.value : 'Выбрать';
    if (sheet) {
      sheet.querySelectorAll('[data-sheet-size]').forEach(function (button) {
        var on = !!current && button.getAttribute('data-sheet-size') === current.value;
        button.classList.toggle('is-picked', on);
        button.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
  }

  form.addEventListener('change', sync);
  // После «Назад» браузер мог вернуть выбранный размер
  sync();

  /* --- Счётчик кадров на телефоне -------------------------------------- */
  var gallery = document.querySelector('[data-gallery]');
  var track = gallery && gallery.querySelector('.product__gallery');
  if (track && track.children.length > 1) {
    var total = track.children.length;
    var counter = document.createElement('p');
    counter.className = 'product__count';
    counter.setAttribute('aria-hidden', 'true');
    gallery.appendChild(counter);

    var pending = false;
    var update = function () {
      pending = false;
      var index = track.clientWidth ? Math.round(track.scrollLeft / track.clientWidth) : 0;
      counter.textContent = Math.min(index + 1, total) + ' / ' + total;
    };
    track.addEventListener('scroll', function () {
      if (pending) return;
      pending = true;
      window.requestAnimationFrame(update);
    }, { passive: true });
    update();
  }

  /* --- Панель покупки и выбор размера ---------------------------------- */
  if (!bar) return;
  bar.hidden = false;
  document.body.classList.add('has-buybar');
  if (!sheet || typeof sheet.showModal !== 'function') return;

  var add = bar.querySelector('[data-buybar-add]');
  var opener = bar.querySelector('[data-sheet-open]');

  function openSheet(thenAdd) {
    addAfterPick = thenAdd;
    sheet.showModal();
    var first = sheet.querySelector('.is-picked') ||
      sheet.querySelector('[data-sheet-size]:not([disabled])');
    if (first) first.focus();
  }

  if (opener) {
    opener.addEventListener('click', function () { openSheet(false); });
  }

  if (add) {
    add.addEventListener('click', function (event) {
      if (picked()) return;            // размер выбран — форма уходит как обычно
      event.preventDefault();
      openSheet(true);
    });
  }

  sheet.addEventListener('click', function (event) {
    var choice = event.target.closest('[data-sheet-size]');
    if (choice) {
      if (choice.disabled) return;
      var label = choice.getAttribute('data-sheet-size');
      var radio = radios.filter(function (item) { return item.value === label; })[0];
      if (!radio || radio.disabled) return;
      radio.checked = true;
      sync();
      sheet.close();
      if (addAfterPick) {
        if (typeof form.requestSubmit === 'function') form.requestSubmit();
        else form.submit();
      }
      return;
    }
    // Крестик, подложка вокруг списка или «Таблица размеров» (её шторку
    // открывает modules/drawer.js) — список закрываем
    if (event.target === sheet || event.target.closest('[data-sheet-close]') ||
        event.target.closest('[data-drawer-open]')) {
      sheet.close();
    }
  });
})();
