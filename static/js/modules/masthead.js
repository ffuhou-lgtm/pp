/* ==========================================================================
   modules/masthead.js — состояние шапки, которая лежит поверх кадра

   На главной и «О бренде» шапка прозрачная и белым текстом стоит на
   фотографии. Когда кадр уходит вверх, под шапкой оказывается белая
   страница, поэтому в этот момент она набирает бумажный фон и волосок.

   Наблюдаем сам кадр, а не позицию прокрутки: так работает и при
   изменении высоты первого экрана, и при переходе по якорю.
   ========================================================================== */

(function () {
  'use strict';

  var masthead = document.querySelector('.masthead--over');
  if (!masthead) return;

  var main = document.getElementById('main');
  if (!main) return;

  /* Берём именно кадр, а не первый узел подряд: перед ним может стоять
     заголовок для скринридеров высотой в пиксель. */
  var hero = main.querySelector('.stage, .about-hero, .band-hero, .gallery');
  if (!hero) {
    hero = main.firstElementChild;
    while (hero && hero.getBoundingClientRect().height < 40) {
      hero = hero.nextElementSibling;
    }
  }
  if (!hero) return;

  function setSolid(on) {
    masthead.classList.toggle('is-solid', on);
  }

  if (!('IntersectionObserver' in window)) {
    setSolid(false);
    return;
  }

  var observer = new IntersectionObserver(function (entries) {
    setSolid(!entries[0].isIntersecting);
  }, {
    // нижняя кромка наблюдения проходит ровно по высоте шапки
    rootMargin: '-' + masthead.offsetHeight + 'px 0px 0px 0px',
    threshold: 0
  });

  observer.observe(hero);
})();
