/* ==========================================================================
   modules/clip.js — видео на странице товара

   Ролик идёт без звука и по кругу, пока его видно на экране. Ушёл с
   экрана — пауза: не тратим батарею и трафик. Кнопка в углу ставит на
   паузу и запускает снова — движение дольше пяти секунд должно
   останавливаться по желанию человека. Остановил сам — ролик больше сам
   не запустится, даже если пролистать к нему снова.

   Человек просил меньше движения или включил экономию трафика — ролик
   сам не идёт, остаются обычные кнопки браузера. Без скрипта так же.
   ========================================================================== */
(function () {
  'use strict';

  var videos = document.querySelectorAll('[data-product-video]');
  if (!videos.length || !('IntersectionObserver' in window)) return;

  var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var saveData = navigator.connection && navigator.connection.saveData;
  if (calm || saveData) return;

  var ICONS = '<svg viewBox="0 0 14 14" aria-hidden="true" focusable="false">' +
    '<path class="product__video-pause" d="M3.5 2h2.5v10H3.5zM8 2h2.5v10H8z"/>' +
    '<path class="product__video-play" d="M3.5 1.8 12 7l-8.5 5.2z"/></svg>';

  var observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      var clip = entry.target.clip;
      if (!clip) return;
      clip.visible = entry.isIntersecting;
      if (clip.visible && !clip.held) clip.start();
      else if (!clip.visible && !entry.target.paused) entry.target.pause();
    });
  }, { threshold: 0.4 });

  videos.forEach(function (video) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'product__video-toggle';
    button.setAttribute('aria-label', 'Пауза');
    button.innerHTML = ICONS;

    var clip = {
      held: false,       // остановил человек
      visible: false,
      start: function () {
        var playing = video.play();
        if (playing && typeof playing.catch === 'function') {
          playing.catch(function (error) {
            // Пауза посреди загрузки (AbortError) — не отказ. Отказ —
            // например, режим энергосбережения на айфоне: тогда пусть
            // человек запускает сам, обычными кнопками
            if (error && error.name === 'AbortError') return;
            video.controls = true;
            if (button.parentNode) button.parentNode.removeChild(button);
          });
        }
      }
    };

    function sync() {
      button.setAttribute('aria-pressed', video.paused && clip.held ? 'true' : 'false');
    }

    button.addEventListener('click', function () {
      clip.held = !video.paused;
      if (clip.held) video.pause();
      else clip.start();
      sync();
    });
    video.addEventListener('play', sync);
    video.addEventListener('pause', sync);

    video.controls = false;
    video.muted = true;
    video.clip = clip;
    video.parentNode.appendChild(button);
    sync();
    observer.observe(video);
  });
})();
