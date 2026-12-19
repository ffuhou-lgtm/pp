/* ==========================================================================
   modules/checkout.js — сводка заказа на странице оформления

   Страница оформления в статической версии показывала зашитые в разметку
   числа: 48 940 ₽ независимо от того, что лежит в корзине. Человек клал
   рубашку за 2450 и на следующем шаге видел сумму, взявшуюся ниоткуда.

   Здесь сводка считается по той же корзине из localStorage, которой
   живёт страница корзины, плюс стоимость выбранной доставки.

   На версии с сервером товары считает Django и печатает их сразу в
   разметку — пересчитывать их незачем и нечем. Но выбранная доставка
   до отправки формы серверу неизвестна, а её цену человек должен
   видеть в итоге сразу: там модуль складывает присланную сервером
   сумму товаров с ценой выбранного способа. Ту же сумму сервер
   повторит при создании заказа.

   Какая это версия, показывает отметка data-server-cart — та же, что и
   в store.js.
   ========================================================================== */

(function () {
  'use strict';

  var box = document.querySelector('[data-checkout-summary]');
  if (!box) return;

  var server = !!document.querySelector('[data-cart-count][data-server-cart]');

  var CART_KEY = 'gt.cart.v1';
  var money = new Intl.NumberFormat('ru-RU');

  var itemsBox = box.querySelector('[data-checkout-items]');
  var emptyNote = box.querySelector('[data-checkout-empty]');

  function read() {
    try {
      var raw = window.localStorage.getItem(CART_KEY);
      var data = raw ? JSON.parse(raw) : {};
      return data && typeof data === 'object' ? data : {};
    } catch (err) {
      return {};
    }
  }

  /* Цены берём из разметки: на странице оформления лежат скрытые строки
     корзины со всеми товарами — те же, что и на самой корзине. */
  function catalogue() {
    var out = {};
    document.querySelectorAll('[data-cart-item]').forEach(function (line) {
      var key = line.getAttribute('data-key');
      if (!key) return;
      var name = line.querySelector('.cart-line__title');
      out[key] = {
        name: name ? name.textContent.trim() : key,
        price: parseFloat(line.getAttribute('data-price')) || 0,
        old: parseFloat(line.getAttribute('data-price-old')) || 0
      };
    });
    return out;
  }

  function shipping() {
    var picked = document.querySelector('input[name="delivery"]:checked');
    if (!picked) return 0;

    /* Серверная разметка приносит цену числом в data-price — из той же
       таблицы, по которой считается заказ. В статической версии числа
       нет, и цену приходится читать из подписи. */
    var attr = picked.getAttribute('data-price');
    if (attr !== null) return parseFloat(attr) || 0;

    var label = picked.closest('.choice');
    var price = label && label.querySelector('.choice__price');
    if (!price) return 0;
    return parseFloat(price.textContent.replace(/[^\d]/g, '')) || 0;
  }

  function set(selector, value, sign) {
    var node = box.querySelector(selector);
    if (!node) return;
    node.textContent = (sign || '') + money.format(Math.round(value)) + ' ₽';
  }

  function paint() {
    var cart = read();
    var prices = catalogue();
    var goods = 0;
    var total = 0;
    var lines = [];

    Object.keys(cart).forEach(function (key) {
      /* В браузере корзина хранится просто: код товара -> количество.
         Размер там не запоминается — это делает уже серверная версия. */
      var row = cart[key];
      var quantity = typeof row === 'object' && row
        ? parseInt(row.quantity, 10)
        : parseInt(row, 10);
      var slug = typeof row === 'object' && row && row.slug ? row.slug : key;
      var size = typeof row === 'object' && row ? row.size : '';

      var item = prices[slug];
      if (!item || !quantity || quantity < 1) return;

      total += item.price * quantity;
      goods += (item.old || item.price) * quantity;
      lines.push({ name: item.name, size: size, quantity: quantity,
                   sum: item.price * quantity });
    });

    if (itemsBox) {
      itemsBox.textContent = '';
      lines.forEach(function (line) {
        var li = document.createElement('li');
        li.textContent = line.name + (line.size ? ', ' + line.size : '') +
                         ' × ' + line.quantity;
        var span = document.createElement('span');
        span.textContent = money.format(line.sum) + ' ₽';
        li.appendChild(span);
        itemsBox.appendChild(li);
      });
    }

    var ship = lines.length ? shipping() : 0;
    var discount = goods - total;

    set('[data-sum-goods]', goods);
    set('[data-sum-ship]', ship);
    set('[data-sum-total]', total + ship);

    var discountRow = box.querySelector('[data-sum-discount-row]');
    if (discountRow) discountRow.hidden = discount <= 0;
    if (discount > 0) set('[data-sum-discount]', -discount);

    if (emptyNote) emptyNote.hidden = lines.length > 0;
    var action = box.querySelector('.summary__action');
    if (action) action.hidden = lines.length === 0;
  }

  /* Версия с сервером: товары уже посчитаны, дело за доставкой */
  function paintDelivery() {
    var base = parseFloat(box.getAttribute('data-base-total')) || 0;
    var ship = shipping();
    set('[data-sum-ship]', ship);
    set('[data-sum-total]', base + ship);
  }

  var draw = server ? paintDelivery : paint;

  document.addEventListener('change', function (event) {
    if (event.target.name === 'delivery') draw();
  });

  draw();
})();

/* --- Согласие с офертой --------------------------------------------------
   Требование банка-эквайера: кнопка подтверждения активна только после
   галочки «Я принимаю условия договора-оферты». Без скрипта кнопка
   нажимается всегда, а без галочки заказ не примет сервер (orders.py). */
(function () {
  'use strict';

  var offer = document.querySelector('[data-offer]');
  var buttons = document.querySelectorAll('[data-needs-offer]');
  if (!offer || !buttons.length) return;

  function sync() {
    buttons.forEach(function (button) {
      button.disabled = !offer.checked;
    });
  }

  offer.addEventListener('change', sync);
  // После «Назад» браузер мог вернуть отмеченную галочку
  window.addEventListener('pageshow', sync);
  sync();
})();

/* Оплата при получении только при самовывозе (настройка магазина): при
   доставке этот вариант прячем. Сервер проверяет то же самое. */
(function () {
  'use strict';

  var only = document.querySelector('[data-pickup-only]');
  if (!only) return;
  var radio = only.querySelector('input');

  function sync() {
    var picked = document.querySelector('input[name="delivery"]:checked');
    var pickup = !picked || picked.getAttribute('data-kind') === 'pickup';
    only.hidden = !pickup;
    if (!pickup && radio.checked) {
      var other = document.querySelector('input[name="payment"]:not([value="on_delivery"])');
      if (other) other.checked = true;
    }
  }

  document.querySelectorAll('input[name="delivery"]').forEach(function (input) {
    input.addEventListener('change', sync);
  });
  sync();
})();
