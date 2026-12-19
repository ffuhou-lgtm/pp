/* js/modules/drawer.js */
/* ==========================================================================
   modules/drawer.js — боковые шторки (меню, вход, контакты, фильтры)

   Разметка:
     <button data-drawer-open="menu">…</button>
     <aside class="drawer" id="menu" data-drawer>…</aside>
     <div class="overlay" data-scrim></div>
   ========================================================================== */

(function () {
  'use strict';

  var overlay = document.querySelector('[data-scrim]');
  var drawers = Array.prototype.slice.call(document.querySelectorAll('[data-drawer]'));
  if (!drawers.length) return;

  var lastFocused = null;

  function lockScroll(locked) {
    var body = document.body;
    // Шапка поверх кадра позиционируется от окна, а не от потока,
    // поэтому отступ под исчезнувшую полосу прокрутки ей нужен отдельно.
    var fixedHead = document.querySelector('.masthead--over');

    if (locked) {
      var scrollbar = window.innerWidth - document.documentElement.clientWidth;
      body.style.overflow = 'hidden';
      if (scrollbar > 0) {
        body.style.paddingRight = scrollbar + 'px';
        if (fixedHead) fixedHead.style.paddingRight = scrollbar + 'px';
      }
    } else {
      body.style.overflow = '';
      body.style.paddingRight = '';
      if (fixedHead) fixedHead.style.paddingRight = '';
    }
  }

  function closeAll() {
    var wasOpen = false;
    drawers.forEach(function (drawer) {
      if (drawer.classList.contains('is-open')) wasOpen = true;
      drawer.classList.remove('is-open');
      drawer.setAttribute('aria-hidden', 'true');
    });
    if (overlay) overlay.classList.remove('is-open');
    lockScroll(false);
    if (wasOpen && lastFocused && typeof lastFocused.focus === 'function') {
      lastFocused.focus();
    }
  }

  function open(id, trigger) {
    var drawer = document.getElementById(id);
    if (!drawer) return;
    lastFocused = trigger || document.activeElement;
    closeAll();
    drawer.classList.add('is-open');
    drawer.setAttribute('aria-hidden', 'false');
    if (overlay) overlay.classList.add('is-open');
    lockScroll(true);
    var focusable = drawer.querySelector(
      'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    if (focusable) focusable.focus({ preventScroll: true });
  }

  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-drawer-open]');
    if (opener) {
      event.preventDefault();
      open(opener.getAttribute('data-drawer-open'), opener);
      return;
    }
    if (event.target.closest('[data-drawer-close]')) {
      event.preventDefault();
      closeAll();
    }
  });

  if (overlay) overlay.addEventListener('click', closeAll);

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeAll();
  });

  // Ловушка фокуса внутри открытой шторки
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Tab') return;
    var drawer = document.querySelector('[data-drawer].is-open');
    if (!drawer) return;
    var items = drawer.querySelectorAll(
      'a[href], button:not([disabled]), input:not([type="hidden"]), select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    if (!items.length) return;
    var first = items[0];
    var last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
})();

/* js/modules/search.js */
/* ==========================================================================
   modules/search.js — панель поиска под шапкой + история запросов
   ========================================================================== */

(function () {
  'use strict';

  var panel = document.querySelector('[data-search-panel]');
  if (!panel) return;

  var input = panel.querySelector('input[type="search"], input[name="q"]');
  var historyList = panel.querySelector('[data-search-history]');
  var clearBtn = panel.querySelector('[data-search-clear]');
  var STORAGE_KEY = 'gt:search-history';

  /* Куда ведёт поиск, спрашиваем у самой формы.

     Раньше здесь стояло 'search.html' — адрес статической версии, да ещё
     относительный. На Django страница поиска живёт по /search/, и каждая
     строка в «Вы искали» вела в никуда. В статической версии было не
     лучше: со страницы в подпапке ссылка указывала на несуществующий
     файл рядом с ней. */
  var form = panel.querySelector('form');
  var searchUrl = (form && form.getAttribute('action')) || 'search.html';

  function readHistory() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY)) || [];
    } catch (e) {
      return [];
    }
  }

  function writeHistory(items) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, 6)));
    } catch (e) {
      /* приватный режим — просто игнорируем */
    }
  }

  function renderHistory() {
    if (!historyList) return;
    var items = readHistory();
    historyList.innerHTML = '';
    items.forEach(function (value) {
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = searchUrl + '?q=' + encodeURIComponent(value);
      a.textContent = value;
      li.appendChild(a);
      historyList.appendChild(li);
    });
  }

  function toggle(force) {
    var isOpen = typeof force === 'boolean' ? force : !panel.classList.contains('is-open');
    panel.classList.toggle('is-open', isOpen);
    panel.setAttribute('aria-hidden', isOpen ? 'false' : 'true');
    if (isOpen && input) input.focus({ preventScroll: true });
  }

  document.addEventListener('click', function (event) {
    if (event.target.closest('[data-search-open]')) {
      event.preventDefault();
      toggle();
      return;
    }
    if (event.target.closest('[data-search-close]')) {
      event.preventDefault();
      toggle(false);
      return;
    }
    if (panel.classList.contains('is-open') && !event.target.closest('[data-search-panel]')) {
      toggle(false);
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') toggle(false);
  });

  if (form) {
    form.addEventListener('submit', function () {
      if (!input || !input.value.trim()) return;
      var items = readHistory().filter(function (v) {
        return v !== input.value.trim();
      });
      items.unshift(input.value.trim());
      writeHistory(items);
    });
  }

  if (clearBtn) {
    clearBtn.addEventListener('click', function () {
      writeHistory([]);
      renderHistory();
    });
  }

  renderHistory();
})();

/* js/modules/lookcard.js */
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

/* js/modules/masthead.js */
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

/* js/modules/film.js */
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

/* js/modules/store.js */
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

/* js/main.js */
/* ==========================================================================
   main.js — общие сценарии сайта GOLDENTOMORROW
   ========================================================================== */

(function () {
  'use strict';

  /* --- Год в подвале -------------------------------------------------- */
  document.querySelectorAll('[data-year]').forEach(function (node) {
    node.textContent = String(new Date().getFullYear());
  });

  /* Избранное и корзина живут в modules/store.js: там они ещё и
     сохраняются между заходами. */

  /* Выбор размера на карточке товара — modules/product.js. Прежний
     обработчик здесь подсвечивал и распроданный размер, если по нему
     нажать, хотя выбрать его нельзя. */

  /* Ярлыки разделов каталога — обычные ссылки: раздел выбирает сервер.
     Прежний обработчик отменял переход и только красил ярлык. */

  /* --- Мягкая валидация форм ------------------------------------------- */
  document.querySelectorAll('form[data-validate]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (form.checkValidity()) return;
      event.preventDefault();
      var invalid = form.querySelector(':invalid');
      if (invalid) invalid.focus();
      form.classList.add('was-validated');
    });
  });

  /* --- Подстановка поискового запроса из адресной строки ---------------- */
  var params = new URLSearchParams(window.location.search);
  var query = params.get('q');
  if (query) {
    document.querySelectorAll('[data-query]').forEach(function (node) {
      node.textContent = query;
    });
    document.querySelectorAll('input[name="q"]').forEach(function (node) {
      node.value = query;
    });
  }
})();

/* --- Подсветка текущего раздела в навигации ---------------------------- */
(function () {
  'use strict';

  var here = location.pathname.split('/').pop() || 'index.html';

  document.querySelectorAll('.masthead__link, .mainnav__link, .colophon__link').forEach(function (link) {
    var href = (link.getAttribute('href') || '').split('/').pop().split('?')[0].split('#')[0];
    if (href && href === here) {
      link.setAttribute('aria-current', 'page');
    }
  });
})();

/* js/modules/catalog.js */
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

/* js/modules/accordion.js */
/* ==========================================================================
   modules/accordion.js — раскрывающиеся блоки

   Разметка: <button data-accordion aria-expanded="false" aria-controls="id">
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-accordion]');
    if (!trigger) return;

    event.preventDefault();
    var panel = document.getElementById(trigger.getAttribute('aria-controls'));
    var expanded = trigger.getAttribute('aria-expanded') === 'true';

    trigger.setAttribute('aria-expanded', expanded ? 'false' : 'true');
    if (panel) panel.hidden = expanded;
  });
})();

/* js/modules/dropdown.js */
/* ==========================================================================
   modules/dropdown.js — выпадающий список сортировки каталога
   ========================================================================== */

(function () {
  'use strict';

  function closeAll(except) {
    document.querySelectorAll('.dropdown__menu.is-open').forEach(function (menu) {
      if (menu === except) return;
      menu.classList.remove('is-open');
      var trigger = menu.parentElement.querySelector('[data-dropdown-trigger]');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
    });
  }

  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-dropdown-trigger]');

    if (trigger) {
      event.preventDefault();
      var menu = trigger.parentElement.querySelector('.dropdown__menu');
      if (!menu) return;
      var willOpen = !menu.classList.contains('is-open');
      closeAll(menu);
      menu.classList.toggle('is-open', willOpen);
      trigger.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      return;
    }

    var item = event.target.closest('.dropdown__item');
    if (item) {
      var box = item.closest('.dropdown');
      var label = box && box.querySelector('[data-dropdown-label]');
      if (label) label.textContent = item.textContent.trim();
      closeAll();
      return;
    }

    closeAll();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeAll();
  });
})();

/* js/modules/checkout.js */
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

/* js/modules/autosubmit.js */
/* ==========================================================================
   modules/autosubmit.js — отправка формы при изменении поля

   Раньше в корзине стоял onchange="this.form.submit()". Обработчики прямо
   в разметке запрещает политика безопасности содержимого, поэтому поле
   помечается атрибутом data-autosubmit, а отправку делает этот модуль.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('change', function (event) {
    var field = event.target.closest && event.target.closest('[data-autosubmit]');
    if (!field || !field.form) return;
    if (typeof field.form.requestSubmit === 'function') {
      field.form.requestSubmit();
    } else {
      field.form.submit();
    }
  });
})();

/* js/modules/orderpicks.js */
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

/* js/modules/reveal.js */
/* ==========================================================================
   modules/reveal.js — пароль: «показать» и «совпадает ли второй ввод»

   Глазок рядом с полем пароля показывает набранное и прячет обратно.
   Кнопка в разметке скрыта и появляется только со скриптом: без него
   она ничего бы не делала.

   Перед отправкой формы поля снова становятся «парольными»: браузер
   предлагает сохранить пароль только из такого поля.

   Поле «Пароль ещё раз» (data-match="id первого поля") сверяется с первым:
   пока пароли разные, браузер форму не отправит, а под полем появится
   пояснение. Окончательно совпадение проверяет сервер.
   ========================================================================== */
(function () {
  'use strict';

  document.querySelectorAll('[data-reveal]').forEach(function (button) {
    var input = document.getElementById(button.getAttribute('data-reveal'));
    if (!input) return;
    button.hidden = false;

    button.addEventListener('click', function () {
      var show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      button.setAttribute('aria-pressed', show ? 'true' : 'false');
      button.setAttribute('aria-label', show ? 'Скрыть пароль' : 'Показать пароль');
      // Курсор остаётся в конце поля — можно продолжать набирать
      input.focus();
      var end = input.value.length;
      try { input.setSelectionRange(end, end); } catch (error) { /* не все типы полей это умеют */ }
    });

    var form = input.form;
    if (form && !form.hasAttribute('data-reveal-form')) {
      form.setAttribute('data-reveal-form', '');
      form.addEventListener('submit', function () {
        form.querySelectorAll('[data-reveal]').forEach(function (other) {
          var field = document.getElementById(other.getAttribute('data-reveal'));
          if (field) field.type = 'password';
          other.setAttribute('aria-pressed', 'false');
          other.setAttribute('aria-label', 'Показать пароль');
        });
      });
    }
  });

  document.querySelectorAll('[data-match]').forEach(function (input) {
    var original = document.getElementById(input.getAttribute('data-match'));
    if (!original) return;
    var field = input.closest('.field');
    var touched = false;

    // Пояснение добавляем и убираем целиком: стиль поля с ошибкой
    // включается от одного присутствия .field__error
    function note(show) {
      var current = field && field.querySelector('[data-match-error]');
      if (show && !current && field) {
        var span = document.createElement('span');
        span.className = 'field__error';
        span.setAttribute('data-match-error', '');
        span.setAttribute('role', 'status');
        span.textContent = 'Пароли не совпадают';
        field.appendChild(span);
      } else if (!show && current) {
        current.remove();
      }
    }

    function check() {
      var differ = input.value !== '' && input.value !== original.value;
      input.setCustomValidity(differ ? 'Пароли не совпадают' : '');
      // Пока человек набирает второй пароль, не ругаемся на каждую букву
      note(differ && (touched || input.value.length >= original.value.length));
    }

    input.addEventListener('input', check);
    input.addEventListener('blur', function () { touched = true; check(); });
    original.addEventListener('input', function () { if (input.value) check(); });
  });
})();

/* js/modules/clip.js */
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

/* js/modules/product.js */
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

/* js/modules/viewer.js */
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

/* js/modules/freshtoken.js */
/* ==========================================================================
   modules/freshtoken.js — свежий токен для форм на странице из памяти

   «Назад» и восстановленная вкладка показывают страницу такой, какой она
   была, — вместе с токеном защиты (CSRF) в формах. Если за это время
   человек вошёл или вышел, токен сменился, и вход или регистрация из
   шторки получали отказ «Форма устарела». Поэтому на такой странице
   берём у сайта свежий токен (/csrf-token/) и подставляем во все формы.

   Не получилось — не страшно: на входе и регистрации отказ теперь не
   тупик, сайт сам откроет форму заново (csrf_failure в main/views.py).
   ========================================================================== */
(function () {
  'use strict';

  function refresh() {
    var inputs = document.querySelectorAll('input[name="csrfmiddlewaretoken"]');
    if (!inputs.length || !window.fetch) return;
    fetch('/csrf-token/', { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        if (!data || !data.token) return;
        inputs.forEach(function (input) { input.value = data.token; });
      })
      .catch(function () { /* сеть пропала — сработает запасной путь на сервере */ });
  }

  // Страница загружена переходом «Назад»/«Вперёд» из кэша браузера
  var nav = window.performance && performance.getEntriesByType &&
    performance.getEntriesByType('navigation')[0];
  if (nav && nav.type === 'back_forward') refresh();

  // Страница достана целиком из памяти (bfcache) — скрипты при этом не
  // запускаются заново, поэтому ловим событие показа
  window.addEventListener('pageshow', function (event) {
    if (event.persisted) refresh();
  });
})();
