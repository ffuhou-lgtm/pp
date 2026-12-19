/* ==========================================================================
   modules/store.js — корзина и избранное переживают перезагрузку

   Раньше сердечко и счётчик в шапке были чистой декорацией: человек
   собирал корзину, обновлял страницу — и всё исчезало.

   Держим состояние в localStorage. Разметка для всех товаров уже лежит
   на странице (карточки избранного, строки корзины) и просто спрятана —
   здесь мы решаем, что показать. Поэтому нет второго набора шаблонов в
   JS, который со временем разошёлся бы с тем, что собирает build.py.

   Ключи хранилища намеренно с версией: если формат изменится, старые
   данные не сломают страницу.
   ========================================================================== */

(function () {
  'use strict';

  var WISH_KEY = 'gt.wish.v1';
  var CART_KEY = 'gt.cart.v1';

  /* Приватный режим и запрет хранилища не должны ронять сайт */
  function load(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (err) {
      return fallback;
    }
  }

  function save(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (err) {
      /* переполнено или запрещено — состояние живёт до перезагрузки */
    }
  }

  var wish = load(WISH_KEY, []);
  var cart = load(CART_KEY, {});

  if (!Array.isArray(wish)) wish = [];
  if (!cart || typeof cart !== 'object') cart = {};

  function plural(n) {
    var ten = n % 100;
    if (ten > 10 && ten < 20) return 'позиций';
    var one = n % 10;
    if (one === 1) return 'позиция';
    if (one >= 2 && one <= 4) return 'позиции';
    return 'позиций';
  }

  function keyOf(node) {
    var host = node.closest('[data-key]');
    return host ? host.getAttribute('data-key') : null;
  }

  function cartCount() {
    var total = 0;
    for (var key in cart) {
      if (Object.prototype.hasOwnProperty.call(cart, key)) total += cart[key];
    }
    return total;
  }

  /* Корзиной может ведать сервер: тогда счётчик приходит уже готовым в
     разметке, и трогать его нельзя — иначе значение из localStorage
     затрёт настоящее. Признак — атрибут data-server-cart. */
  var serverCart = !!document.querySelector('[data-cart-count][data-server-cart]');

  /* --- Счётчики в шапке --------------------------------------------------- */
  function paintCounters() {
    var goods = cartCount();
    if (!serverCart) {
      document.querySelectorAll('[data-cart-count]').forEach(function (node) {
        node.textContent = String(goods);
        node.hidden = goods === 0;
      });
    }
    document.querySelectorAll('[data-wish-count]').forEach(function (node) {
      node.textContent = String(wish.length);
      node.hidden = wish.length === 0;
    });
  }

  /* --- Избранное ---------------------------------------------------------- */
  function paintHearts() {
    document.querySelectorAll('[data-wish]').forEach(function (button) {
      var key = keyOf(button);
      var active = key ? wish.indexOf(key) !== -1 : false;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
      button.setAttribute('aria-label', active ? 'Убрать из избранного' : 'Отложить');
    });
  }

  function toggleWish(key) {
    var at = wish.indexOf(key);
    if (at === -1) wish.push(key);
    else wish.splice(at, 1);
    save(WISH_KEY, wish);
  }

  /* Страница избранного: показываем только отложенное.

     Отметку ставим атрибутом, а не одним лишь hidden: на этой же
     странице работает catalog.js со своими фильтрами, и он должен
     видеть наше решение, иначе перекроет его своим. */
  function paintWishPage() {
    var page = document.querySelector('[data-wish-page]');
    if (!page) return;

    var shown = 0;
    page.querySelectorAll('[data-look]').forEach(function (card) {
      var keep = wish.indexOf(card.getAttribute('data-key')) !== -1;
      if (keep) {
        card.removeAttribute('data-wish-hidden');
        shown++;
      } else {
        card.setAttribute('data-wish-hidden', '');
      }
      card.hidden = !keep;
    });

    var empty = document.querySelector('[data-empty]');
    if (empty) empty.hidden = shown > 0;
    var emptyAction = document.querySelector('[data-empty-action]');
    if (emptyAction) emptyAction.hidden = shown > 0;

    /* Счётчик приходит с сервера и считает весь каталог. На этой
       странице показано только отложенное — поправляем, иначе он
       уверяет, что позиций пятнадцать, когда видно две. */
    var counter = document.querySelector('[data-count]');
    if (counter) counter.textContent = shown + ' ' + plural(shown);

    document.dispatchEvent(new CustomEvent('gt:wish-changed'));
  }

  /* --- Корзина ------------------------------------------------------------ */
  function paintCartPage() {
    if (serverCart) return;          /* строки корзины пришли с сервера */
    var root = document.querySelector('[data-cart]');
    if (!root) return;

    var shown = 0;
    root.querySelectorAll('[data-cart-item]').forEach(function (line) {
      var key = line.getAttribute('data-key');
      var qty = cart[key];
      line.hidden = !qty;
      if (!qty) return;
      shown++;
      var input = line.querySelector('[data-qty-input]');
      if (input) input.value = qty;
    });

    var filled = root.querySelector('[data-cart-filled]');
    var empty = root.querySelector('[data-cart-empty]');
    if (filled) filled.hidden = shown === 0;
    if (empty) empty.hidden = shown > 0;

    /* пересчёт сумм живёт в cart.js — просим его пересчитать */
    document.dispatchEvent(new CustomEvent('gt:cart-changed'));
  }

  function addToCart(key, qty) {
    cart[key] = (cart[key] || 0) + (qty || 1);
    save(CART_KEY, cart);
  }

  /* --- События ------------------------------------------------------------ */
  document.addEventListener('click', function (event) {
    var heart = event.target.closest('[data-wish]');
    if (heart) {
      var wishKey = keyOf(heart);
      if (!wishKey) return;
      event.preventDefault();
      toggleWish(wishKey);
      paintHearts();
      paintCounters();
      paintWishPage();
      return;
    }

    var add = event.target.closest('[data-add-to-cart]');
    if (add && !serverCart && !add.hasAttribute('aria-disabled')) {
      var addKey = add.getAttribute('data-key') || keyOf(add);
      if (!addKey) return;
      event.preventDefault();
      addToCart(addKey, 1);
      paintCounters();
      add.textContent = 'В корзине';
      add.setAttribute('aria-live', 'polite');
      return;
    }

    /* Очистить корзину целиком: убирать по одной позиции долго, а
       корзина живёт между заходами — накопленное всплывает суммой при
       оформлении. */
    if (event.target.closest('[data-cart-clear]')) {
      event.preventDefault();
      cart = {};
      save(CART_KEY, cart);
      paintCounters();
      paintCartPage();
      return;
    }

    var drop = event.target.closest('[data-cart-remove]');
    if (drop) {
      var line = drop.closest('[data-cart-item]');
      if (!line) return;
      delete cart[line.getAttribute('data-key')];
      save(CART_KEY, cart);
      paintCounters();
      paintCartPage();
    }
  });

  /* Количество меняют кнопки степпера и само поле — слушаем итог */
  document.addEventListener('change', syncQuantities);
  document.addEventListener('gt:qty-step', syncQuantities);

  function syncQuantities() {
    var root = document.querySelector('[data-cart]');
    if (!root) return;
    root.querySelectorAll('[data-cart-item]').forEach(function (line) {
      if (line.hidden) return;
      var input = line.querySelector('[data-qty-input]');
      if (!input) return;
      var qty = Math.max(1, parseInt(input.value, 10) || 1);
      cart[line.getAttribute('data-key')] = qty;
    });
    save(CART_KEY, cart);
    paintCounters();
  }

  paintCounters();
  paintHearts();
  paintWishPage();
  paintCartPage();
})();
