/* ==========================================================================
   modules/film.js — ролики: заставка на главной и шапки коллекций

   Шапка коллекции: трёхсекундный ролик поверх картинки. Проигрывается один
   раз и замирает на последнем кадре, как заставка на главной. Меньше
   движения или экономия трафика — остаётся картинка.

   Заставка на главной:

   При каждом заходе на главную (на <body> класс page--intro) играет ролик
   на весь экран, а шапка и нижняя строка скрыты. Они появляются, когда
   ролик закончился или человек сам что-то сделал: покрутил, нажал
   клавишу, коснулся экрана. Листать можно сразу — ролик доиграет сам.
   «Пропустить» убирает ролик целиком: остаётся обложка, она же его
   последний кадр. Вернулись на главную кнопкой «Назад» — ролик снова
   играет с начала, если страница открылась вверху.

   Ролик не грузим вовсе, если человек просил меньше движения или включил
   экономию трафика. Если браузер не дал его запустить, убираем видео —
   под ним лежит обложка, и страница сразу готова.
   ========================================================================== */

/* Запуск отклонён по-настоящему — автозапуск запрещён (NotAllowedError) или
   видео не поддерживается. AbortError бывает, когда вкладка открыта в фоне:
   Chrome ставит ролик на паузу ради экономии энергии и сам продолжит его,
   когда вкладку откроют. Это не повод отказываться от ролика. */
function filmPlayBlocked(error) {
  return !error || error.name !== 'AbortError';
}

/* Открыли в фоновой вкладке — запускаем, когда её покажут. */
function filmPlayWhenVisible(video, isDone) {
  document.addEventListener('visibilitychange', function () {
    if (document.hidden || isDone() || !video.paused || !video.parentNode) return;
    var again = video.play();
    if (again && typeof again.catch === 'function') again.catch(function () {});
  });
}

/* --- Ролик в шапке коллекции ------------------------------------------ */
(function () {
  'use strict';

  var video = document.querySelector('[data-banner-video]');
  if (!video) return;

  var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var saveData = navigator.connection && navigator.connection.saveData;
  if (calm || saveData) {
    video.parentNode.removeChild(video);
    return;
  }

  // Ролик идёт один раз и остаётся на последнем кадре. Кнопка паузы не
  // нужна: её требуют для движения дольше пяти секунд, а здесь три.
  var hero = video.closest('.band-hero');
  video.addEventListener('playing', function () {
    if (hero) hero.classList.add('has-video');
  }, { once: true });
  video.muted = true;
  video.src = video.getAttribute('data-src');
  var playing = video.play();
  if (playing && typeof playing.catch === 'function') {
    playing.catch(function (error) {
      if (!filmPlayBlocked(error)) return;
      if (video.parentNode) video.parentNode.removeChild(video);
    });
  }
  filmPlayWhenVisible(video, function () { return video.ended; });
})();

(function () {
  'use strict';

  var body = document.body;
  if (!body.classList.contains('page--intro')) return;

  var film = document.querySelector('[data-film]');
  var video = document.querySelector('[data-film-video]');
  var skip = document.querySelector('[data-film-skip]');
  var shown = false;
  var done = false;      // доиграл или пропустили — снова не запускаем

  function reveal() {
    if (shown) return;
    shown = true;
    body.classList.add('is-revealed');
  }

  // Ролик закончился: на экране его последний кадр, он же обложка
  function finish() {
    done = true;
    if (skip) skip.hidden = true;
    reveal();
  }

  // Без ролика убираем и его первый кадр: под ними обложка
  function giveUp() {
    if (film && film.parentNode) film.parentNode.removeChild(film);
    finish();
  }

  var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var saveData = navigator.connection && navigator.connection.saveData;
  if (!video || calm || saveData) {
    giveUp();
    return;
  }

  // Первое действие человека открывает меню; ролик при этом идёт дальше
  function listen() {
    ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(function (name) {
      window.addEventListener(name, reveal, { passive: true, once: true });
    });
  }

  function play() {
    var playing = video.play();
    if (playing && typeof playing.catch === 'function') {
      playing.catch(function (error) {
        if (filmPlayBlocked(error)) giveUp();
      });
    }
  }

  listen();
  // Прокрутку браузер шлёт и сам (восстановил позицию, сменился размер
  // окна) — меню показываем, только когда страницу правда сдвинули
  window.addEventListener('scroll', function () {
    if (window.scrollY > 40) reveal();
  }, { passive: true });
  video.addEventListener('ended', finish);
  video.addEventListener('error', giveUp);
  video.addEventListener('playing', function () {
    video.classList.add('is-playing');
    if (skip && !done) skip.hidden = false;
  });

  if (skip) {
    skip.addEventListener('click', function () {
      // Кнопка сейчас исчезнет — фокус переводим на ссылку под кадром,
      // иначе с клавиатуры он улетел бы в начало страницы
      var hadFocus = document.activeElement === skip;
      video.pause();
      if (film) film.classList.add('is-skipped');
      finish();
      var next = document.querySelector('.stage__strip a');
      if (hadFocus && next) next.focus({ preventScroll: true });
    });
  }

  // «Назад» из каталога: браузер достаёт страницу из памяти целиком, вместе
  // с доигравшим роликом. Показываем заставку заново, но только если
  // страница открылась вверху — посреди ленты прятать меню незачем.
  window.addEventListener('pageshow', function (event) {
    if (!event.persisted || !film || !film.parentNode || window.scrollY > 40) return;
    done = false;
    shown = false;
    body.classList.remove('is-revealed');
    film.classList.remove('is-skipped');
    video.currentTime = 0;
    listen();
    play();
  });

  // Телефон стоя — вертикальная версия ролика
  var tall = window.matchMedia && window.matchMedia('(max-aspect-ratio: 3/4)').matches;
  video.muted = true;
  video.src = (tall && video.getAttribute('data-src-tall')) || video.getAttribute('data-src');
  play();
  filmPlayWhenVisible(video, function () { return done; });
})();
