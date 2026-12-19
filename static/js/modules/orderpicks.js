/* ==========================================================================
   modules/orderpicks.js — «Напишите нам»: заказ в тему одним нажатием

   Вошедшему покупателю под полем «Тема» показаны его последние заказы.
   Нажал на плашку — в тему вписано «Вопрос по заказу № …», нажал ещё раз —
   тема очищена. Вписал тему руками — выделение с плашки снимается.

   Без скрипта плашки остаются ссылками «?order=номер»: сервер сам откроет
   страницу с заполненной темой.
   ========================================================================== */
(function () {
  'use strict';

  var box = document.querySelector('[data-order-picks]');
  if (!box) return;
  var form = box.closest('form');
  var subject = form && form.querySelector('input[name="subject"]');
  if (!subject) return;
  var items = box.querySelectorAll('[data-order-pick]');

  // Выделена та плашка, чей текст сейчас стоит в теме
  function mark() {
    Array.prototype.forEach.call(items, function (item) {
      var on = subject.value === item.getAttribute('data-order-pick');
      item.classList.toggle('is-on', on);
      if (on) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    });
  }

  box.addEventListener('click', function (event) {
    var item = event.target.closest('[data-order-pick]');
    if (!item) return;
    event.preventDefault();
    var text = item.getAttribute('data-order-pick');
    subject.value = subject.value === text ? '' : text;
    // Проверка формы следит за вводом — сообщаем ей, что поле изменилось
    subject.dispatchEvent(new Event('input', { bubbles: true }));
    mark();
  });

  subject.addEventListener('input', mark);
  mark();
})();
