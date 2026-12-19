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
