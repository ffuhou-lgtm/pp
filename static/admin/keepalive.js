/* Панель управления: не терять набранное, когда истекло подтверждение пароля.

   Подтверждение панели гаснет через час без запросов к серверу, а набор
   текста запросов не шлёт. Раньше «Сохранить» после долгой работы над
   описанием товара уводило на страницу пароля, и форма возвращалась пустой.

   Что делает скрипт:
   - пока на странице печатают или щёлкают, раз в пять минут обращается к
     серверу — это продлевает подтверждение. Оставленную страницу он не
     трогает: час простоя по-прежнему закрывает панель;
   - перед отправкой любой формы проверяет, что панель ещё открыта. Если
     нет — форму не отправляет и показывает, как войти в соседней вкладке,
     не теряя набранного;
   - на одно нажатие «Сохранить» отправляет форму один раз: пока идёт
     проверка и пока страница не сменилась, повторные нажатия не принимает.

   В браузере без form.requestSubmit (Safari до 16) скрипт форму не трогает:
   там нельзя переотправить её с той же кнопкой, а без имени кнопки
   («Сохранить», «Сохранить и продолжить») панель поняла бы запрос не так. */
(function () {
  'use strict';

  var script = document.currentScript;
  if (!script || !window.fetch) return;
  var pingUrl = script.getAttribute('data-ping');
  var enterUrl = script.getAttribute('data-enter');
  if (!pingUrl) return;

  var PERIOD = 5 * 60 * 1000;
  var TIMEOUT = 8000;       // дольше не ждём: кнопка не должна молчать
  var RELEASE = 4000;       // форма ушла, а страница не сменилась — отпускаем
  var active = false;

  ['keydown', 'pointerdown', 'input', 'change'].forEach(function (name) {
    document.addEventListener(name, function () { active = true; }, true);
  });

  /* Три исхода:
     open   — ответ 200 с ключом формы, панель открыта;
     closed — переадресация на вход (redirect: 'manual' отдаёт её ответом без статуса);
     down   — сервер не ответил или ответил ошибкой: о пароле тут речи нет. */
  function ping() {
    var controller = window.AbortController ? new AbortController() : null;
    var timer = controller ? setTimeout(function () { controller.abort(); }, TIMEOUT) : null;
    var options = { credentials: 'same-origin', redirect: 'manual', cache: 'no-store',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' } };
    if (controller) options.signal = controller.signal;

    return fetch(pingUrl, options)
      .then(function (response) {
        if (response.type === 'opaqueredirect' || response.status === 0 ||
            (response.status >= 300 && response.status < 400)) {
          return { state: 'closed' };
        }
        if (response.status !== 200) return { state: 'down' };
        return response.json().then(function (data) { return { state: 'open', data: data }; });
      })
      .catch(function () { return { state: 'down' }; })
      .then(function (result) {
        if (timer) clearTimeout(timer);
        return result;
      });
  }

  /* Плашка у верхнего края. focus — только по нажатию «Сохранить»: при
     фоновой проверке фокус из поля, где печатают, не забираем. */
  function show(state, focus) {
    var box = document.querySelector('.shop-expired');
    if (!box) {
      box = document.createElement('p');
      box.className = 'shop-expired';
      box.setAttribute('role', 'alert');
      box.setAttribute('tabindex', '-1');
      document.body.insertBefore(box, document.body.firstChild);
    }
    box.textContent = '';

    var title = document.createElement('strong');
    box.appendChild(title);
    if (state === 'closed') {
      title.textContent = 'Панель закрылась: час не было действий. Набранное на месте — не обновляйте страницу.';
      var link = document.createElement('a');
      link.href = enterUrl || '#';
      link.target = '_blank';
      link.rel = 'noopener';
      link.textContent = 'Введите пароль в новой вкладке';
      box.appendChild(link);
      box.appendChild(document.createTextNode(', вернитесь сюда и нажмите «Сохранить» ещё раз.'));
    } else {
      title.textContent = 'Сервер не ответил, форма не отправлена. Набранное на месте — не обновляйте страницу.';
      box.appendChild(document.createTextNode(
        'Проверьте интернет и нажмите «Сохранить» ещё раз: форма отправится без проверки.'));
    }
    if (focus) box.focus();
  }

  function hide() {
    var box = document.querySelector('.shop-expired');
    if (box) box.remove();
  }

  function lock(form) {
    form.setAttribute('data-keepalive-busy', '');
    form.classList.add('shop-busy');
  }

  function unlock(form) {
    form.removeAttribute('data-keepalive-busy');
    form.classList.remove('shop-busy');
  }

  setInterval(function () {
    if (!active || document.hidden) return;
    active = false;
    ping().then(function (result) {
      if (result.state === 'open') hide();
      else if (result.state === 'closed') show('closed', false);
      // down — молчим: связь могла моргнуть, а человек печатает
    });
  }, PERIOD);

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || !form.getAttribute || !form.requestSubmit) return;
    if ((form.getAttribute('method') || 'get').toLowerCase() !== 'post') return;
    // Выход работает и из закрывшейся панели (свой адрес в main/admin_site.py)
    if (form.id === 'logout-form') return;
    // Наша собственная повторная отправка после проверки
    if (form.hasAttribute('data-keepalive-ok')) return;

    event.preventDefault();
    event.stopImmediatePropagation();
    // Проверка уже идёт или форма уже ушла: второе нажатие не принимаем
    if (form.hasAttribute('data-keepalive-busy')) return;

    var submitter = event.submitter || null;
    lock(form);

    function send(data) {
      // После повторного входа ключ формы новый: со старым сервер её отверг бы
      var field = form.querySelector('input[name="csrfmiddlewaretoken"]');
      if (field && data && data.csrf) field.value = data.csrf;
      form.setAttribute('data-keepalive-ok', '');
      try {
        form.requestSubmit(submitter);
      } catch (error) {
        form.requestSubmit();
      } finally {
        form.removeAttribute('data-keepalive-ok');
      }
      // Обычно страница сейчас сменится. Если нет (отправку остановил другой
      // обработчик) — через несколько секунд форма снова принимает нажатия.
      setTimeout(function () { unlock(form); }, RELEASE);
    }

    // Прошлая проверка осталась без ответа, а человек нажал ещё раз: не держим
    // форму заложницей неработающей проверки, отправляем как есть
    if (form.hasAttribute('data-keepalive-skip')) {
      form.removeAttribute('data-keepalive-skip');
      // Не сразу: пока браузер разбирает это событие отправки, новую отправку
      // той же формы он молча отбрасывает
      setTimeout(function () { send(null); }, 0);
      return;
    }

    ping().then(function (result) {
      if (result.state === 'open') {
        hide();
        send(result.data);
        return;
      }
      unlock(form);
      if (result.state === 'down') form.setAttribute('data-keepalive-skip', '');
      show(result.state, true);
    });
  }, true);

  // Вернулись на страницу кнопкой «Назад»: браузер достал её из памяти такой,
  // какой она ушла, — с заблокированной формой
  window.addEventListener('pageshow', function () {
    var forms = document.querySelectorAll('form[data-keepalive-busy]');
    for (var i = 0; i < forms.length; i++) unlock(forms[i]);
  });
})();
