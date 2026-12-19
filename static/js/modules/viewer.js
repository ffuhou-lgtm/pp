/* ==========================================================================
   modules/viewer.js — фото товара на весь экран

   Нажали на фото в карточке — открывается окно во весь экран с теми же
   кадрами (data-photo): листать свайпом, стрелками на экране или на
   клавиатуре, закрыть крестиком или Esc. Внизу «3 / 7».

   На компьютере щелчок по фото увеличивает его вдвое, и фото следует за
   мышью — можно рассмотреть ткань и шов; второй щелчок возвращает как было.
   На телефоне фото увеличивают двумя пальцами — это умеет сам браузер.

   Окно — <dialog>: фокус остаётся внутри, Esc закрывает, страница под
   ним недоступна. Картинки — копии тех, что уже на странице, поэтому
   браузер берёт их из кэша. Ролики сюда не входят — они и так в кадре.
   ========================================================================== */
(function () {
  'use strict';

  var photos = Array.prototype.slice.call(document.querySelectorAll('[data-photo]'));
  if (!photos.length || typeof HTMLDialogElement !== 'function') return;

  var ARROW = '<svg viewBox="0 0 14 14" aria-hidden="true" focusable="false"><path d="M9 2 4 7l5 5"/></svg>';
  var CROSS = '<svg viewBox="0 0 14 14" aria-hidden="true" focusable="false"><path d="M2 2l10 10M12 2 2 12"/></svg>';

  var dialog = document.createElement('dialog');
  dialog.className = 'viewer';
  dialog.setAttribute('aria-label', 'Фото товара');
  dialog.innerHTML =
    '<div class="viewer__track"></div>' +
    '<p class="viewer__count" aria-live="polite"></p>' +
    '<button class="viewer__close" type="button" aria-label="Закрыть">' + CROSS + '</button>' +
    '<button class="viewer__nav viewer__nav--prev" type="button" aria-label="Предыдущее фото">' + ARROW + '</button>' +
    '<button class="viewer__nav viewer__nav--next" type="button" aria-label="Следующее фото">' + ARROW + '</button>';
  document.body.appendChild(dialog);

  var track = dialog.querySelector('.viewer__track');
  var count = dialog.querySelector('.viewer__count');
  var prev = dialog.querySelector('.viewer__nav--prev');
  var next = dialog.querySelector('.viewer__nav--next');
  var total = photos.length;
  var at = 0;            // какой кадр сейчас на экране
  var finePointer = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;

  photos.forEach(function (figure, index) {
    var source = figure.querySelector('picture') || figure.querySelector('img');
    if (!source) return;
    var slide = document.createElement('figure');
    slide.className = 'viewer__slide';
    var copy = source.cloneNode(true);
    copy.querySelectorAll('img').forEach(function (img) {
      img.removeAttribute('fetchpriority');
      img.setAttribute('loading', 'lazy');
    });
    if (copy.tagName === 'IMG') {
      copy.removeAttribute('fetchpriority');
      copy.setAttribute('loading', 'lazy');
    }
    slide.appendChild(copy);
    track.appendChild(slide);

    // Кнопка во весь кадр: открывает окно и видна программам чтения с экрана
    var open = document.createElement('button');
    open.type = 'button';
    open.className = 'product__open';
    open.setAttribute('aria-label', 'Открыть фото ' + (index + 1) + ' из ' + total + ' на весь экран');
    open.addEventListener('click', function () { show(index); });
    figure.appendChild(open);
  });

  function current() {
    return track.clientWidth ? Math.round(track.scrollLeft / track.clientWidth) : 0;
  }

  function update() {
    var index = at = current();
    count.textContent = Math.min(index + 1, total) + ' / ' + total;
    prev.disabled = index <= 0;
    next.disabled = index >= total - 1;
  }

  function unzoom() {
    dialog.classList.remove('is-zoomed');
    track.querySelectorAll('.viewer__slide.is-zoomed').forEach(function (slide) {
      slide.classList.remove('is-zoomed');
    });
  }

  function go(step) {
    unzoom();
    var index = Math.max(0, Math.min(total - 1, current() + step));
    // Без плавной прокрутки: если посреди неё догружалась картинка
    // соседнего кадра, Chrome возвращал ленту на прежний кадр
    track.scrollLeft = index * track.clientWidth;
    update();
  }

  function show(index) {
    // Окно открыли, чтобы листать, — все кадры грузим сразу
    track.querySelectorAll('img[loading="lazy"]').forEach(function (img) {
      img.loading = 'eager';
    });
    dialog.showModal();
    document.documentElement.classList.add('is-viewing');
    // Сразу на нужный кадр, без прокрутки через все предыдущие
    track.scrollLeft = index * track.clientWidth;
    update();
    dialog.querySelector('.viewer__close').focus();
  }

  dialog.addEventListener('close', function () {
    unzoom();
    document.documentElement.classList.remove('is-viewing');
  });

  dialog.querySelector('.viewer__close').addEventListener('click', function () { dialog.close(); });
  prev.addEventListener('click', function () { go(-1); });
  next.addEventListener('click', function () { go(1); });

  dialog.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowLeft') { event.preventDefault(); go(-1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); go(1); }
  });

  var pending = false;
  track.addEventListener('scroll', function () {
    if (pending) return;
    pending = true;
    window.requestAnimationFrame(function () { pending = false; update(); });
  }, { passive: true });

  // Повернули телефон или изменили окно — остаёмся на том же кадре
  window.addEventListener('resize', function () {
    if (dialog.open) track.scrollLeft = at * track.clientWidth;
  });

  /* --- Увеличение на компьютере ---------------------------------------- */
  if (!finePointer) return;

  function aim(slide, event) {
    var img = slide.querySelector('img');
    if (!img) return;
    var box = img.getBoundingClientRect();
    var x = Math.max(0, Math.min(100, (event.clientX - box.left) / box.width * 100));
    var y = Math.max(0, Math.min(100, (event.clientY - box.top) / box.height * 100));
    img.style.transformOrigin = x + '% ' + y + '%';
  }

  track.addEventListener('click', function (event) {
    var slide = event.target.closest('.viewer__slide');
    if (!slide || !event.target.closest('img')) return;
    var zoomed = !slide.classList.contains('is-zoomed');
    unzoom();
    if (zoomed) {
      aim(slide, event);
      slide.classList.add('is-zoomed');
      dialog.classList.add('is-zoomed');
    }
  });

  track.addEventListener('mousemove', function (event) {
    var slide = event.target.closest('.viewer__slide.is-zoomed');
    if (slide) aim(slide, event);
  });
})();
