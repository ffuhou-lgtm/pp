/* ==========================================================================
   modules/lookcard.js — карточка товара «Стежок»

   Наведение держим ровно секунду (значение берём из CSS-токена
   --reveal-delay, чтобы длительность жила в дизайн-системе, а не в коде),
   затем поднимаем слой с образом на модели и включаем слайдер.

   Клавиатура: слой открывается сразу при фокусе — ждать секунду
   человеку, который не пользуется мышью, незачем.
   Сенсор: наведения нет, поэтому кадры листаются свайпом и точками.
   Кнопку «На модели» убрали по просьбе заказчицы.
   ========================================================================== */

(function () {
  'use strict';

  var cards = document.querySelectorAll('[data-look]');
  if (!cards.length) return;

  var delay = readDelay();

  /* Мышь и сенсор различаем не по ширине окна, а по возможностям ввода:
     на планшете экран широкий, а наведения нет, и синтетический
     mouseenter от тапа не должен управлять карточкой. */
  var fine = window.matchMedia('(hover: hover) and (pointer: fine)');

  function hasHover() {
    return fine.matches;
  }

  function readDelay() {
    var raw = getComputedStyle(document.documentElement).getPropertyValue('--reveal-delay').trim();
    if (raw.slice(-2) === 'ms') return parseFloat(raw);
    if (raw.slice(-1) === 's') return parseFloat(raw) * 1000;
    return 1000;
  }

  cards.forEach(function (card) {
    var frame = card.querySelector('.look__frame');
    var reveal = card.querySelector('[data-look-reveal]');
    var track = card.querySelector('[data-look-track]');
    if (!frame || !reveal || !track) return;

    var slides = track.querySelectorAll('.look__slide');
    var dots = card.querySelectorAll('[data-look-dot]');
    var prev = card.querySelector('[data-look-prev]');
    var next = card.querySelector('[data-look-next]');
    var hit = card.querySelector('.look__hit');
    var timer = null;
    var index = 0;   /* 0 — предметная съёмка, 1..n — кадры на модели */

    function paint() {
      var open = index > 0;
      frame.classList.toggle('is-open', open);
      reveal.setAttribute('aria-hidden', open ? 'false' : 'true');
      track.style.transform = 'translateX(' + -(Math.max(index, 1) - 1) * 100 + '%)';

      dots.forEach(function (dot, n) {
        dot.setAttribute('aria-current', n === index ? 'true' : 'false');
      });
    }

    function go(n) {
      index = Math.max(0, Math.min(n, slides.length));
      paint();
    }

    /* Подгружаем первый кадр заранее, чтобы слой не открылся пустым */
    function warm() {
      var img = slides[0] && slides[0].querySelector('img');
      if (img && img.decode) img.decode().catch(function () {});
    }

    function scheduleOpen() {
      if (!hasHover()) return;
      warm();
      clearTimeout(timer);
      timer = setTimeout(function () { go(1); }, delay);
    }

    function cancel() {
      clearTimeout(timer);
      go(0);
    }

    frame.addEventListener('mouseenter', scheduleOpen);
    frame.addEventListener('mouseleave', function () {
      if (!hasHover()) return;
      cancel();
    });

    card.addEventListener('focusin', function () {
      clearTimeout(timer);
      warm();
      if (index === 0) go(1);
    });

    card.addEventListener('focusout', function (event) {
      if (!card.contains(event.relatedTarget)) cancel();
    });

    if (prev) prev.addEventListener('click', function (e) { e.preventDefault(); go(index - 1); });
    if (next) next.addEventListener('click', function (e) { e.preventDefault(); go(index + 1); });

    dots.forEach(function (dot, n) {
      dot.addEventListener('click', function (e) { e.preventDefault(); go(n); });
    });

    card.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowRight') { event.preventDefault(); go(index + 1); }
      if (event.key === 'ArrowLeft') { event.preventDefault(); go(index - 1); }
      if (event.key === 'Escape') cancel();
    });

    /* --- Свайп по кадру ---------------------------------------------------
       Палец легко уходит за край карточки — в две колонки она узкая.
       Поэтому берём указатель под захват: тогда pointerup придёт нам,
       а не соседнему элементу, и жест не потеряется на полпути.        */
    var pointer = null;   /* id ведущего указателя */
    var startX = 0;
    var startY = 0;
    var swiped = false;

    function release(event) {
      if (pointer === null) return;
      if (frame.hasPointerCapture && frame.hasPointerCapture(pointer)) {
        frame.releasePointerCapture(pointer);
      }
      pointer = null;
    }

    frame.addEventListener('pointerdown', function (event) {
      if (event.pointerType === 'mouse' || !event.isPrimary) return;
      pointer = event.pointerId;
      startX = event.clientX;
      startY = event.clientY;
      swiped = false;
      warm();
      if (frame.setPointerCapture) {
        try { frame.setPointerCapture(pointer); } catch (err) { /* захват не обязателен */ }
      }
    });

    frame.addEventListener('pointermove', function (event) {
      if (pointer === null || event.pointerId !== pointer) return;
      var dx = event.clientX - startX;
      var dy = event.clientY - startY;
      /* Как только жест опознан как горизонтальный, гасим прокрутку
         и помечаем его свайпом — чтобы отпускание не сработало ссылкой. */
      if (!swiped && Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy)) {
        swiped = true;
      }
      if (swiped && event.cancelable) event.preventDefault();
    });

    frame.addEventListener('pointerup', function (event) {
      if (pointer === null || event.pointerId !== pointer) return;
      var dx = event.clientX - startX;
      var dy = event.clientY - startY;
      release();
      if (Math.abs(dx) < 40 || Math.abs(dx) < Math.abs(dy)) {
        swiped = false;
        return;
      }
      swiped = true;
      go(dx < 0 ? index + 1 : index - 1);
    });

    frame.addEventListener('pointercancel', function (event) {
      if (pointer === null || event.pointerId !== pointer) return;
      release();
      swiped = false;
    });

    /* Свайп не должен уводить на страницу товара */
    if (hit) {
      hit.addEventListener('click', function (event) {
        if (!swiped) return;
        event.preventDefault();
        swiped = false;
      });
    }

    /* Переключились с сенсора на мышь (внешняя мышь, режим отладки) —
       снимаем состояние, чтобы карточка не осталась открытой навсегда. */
    if (fine.addEventListener) {
      fine.addEventListener('change', cancel);
    } else if (fine.addListener) {
      fine.addListener(cancel);
    }

    paint();
  });
})();
