/* ==========================================================================
   Админка GOLDENTOMORROW

   1. Порядок фотографий — перетаскиванием за ручку ⠿. Номера в поле
      «порядок» переписываются сами и сохраняются вместе с товаром.
   2. Первая фотография подписана «обложка» — она и стоит на витрине.
   3. У поля «Загрузить фото» — превью выбранных файлов, чтобы до
      сохранения было видно, что уйдёт на сайт.

   Без скрипта всё продолжает работать: порядок можно вписать числом.
   ========================================================================== */

(function () {
  'use strict';

  var GROUP = '#photos-group';

  function formRows(group) {
    return Array.prototype.filter.call(
      group.querySelectorAll('tbody tr.form-row'),
      function (tr) { return !tr.classList.contains('empty-form'); }
    );
  }

  function isDeleted(tr) {
    var box = tr.querySelector('input[type="checkbox"][name$="-DELETE"]');
    return !!(box && box.checked);
  }

  function hasPicture(tr) {
    if (tr.classList.contains('has_original')) return true;
    var file = tr.querySelector('input[type="file"]');
    return !!(file && file.files && file.files.length);
  }

  /* Нумерует фото по порядку в таблице и отмечает обложку */
  function refresh(group) {
    var n = 0;
    formRows(group).forEach(function (tr) {
      tr.classList.remove('is-cover');
      if (!hasPicture(tr) || isDeleted(tr)) return;
      n += 1;
      var position = tr.querySelector('input[name$="-position"]');
      if (position) position.value = n;
      if (n === 1) tr.classList.add('is-cover');
    });
  }

  function addHandle(tr) {
    if (tr.classList.contains('empty-form') || tr.querySelector('.shop-drag')) return;
    var cell = tr.querySelector('td');
    if (!cell) return;
    var handle = document.createElement('span');
    handle.className = 'shop-drag';
    handle.title = 'Перетащите, чтобы поменять порядок';
    handle.textContent = '⠿';
    cell.insertBefore(handle, cell.firstChild);
    /* Строка перетаскивается только за ручку: иначе мешала бы выделять
       текст в поле «описание фото» */
    handle.addEventListener('mousedown', function () { tr.draggable = true; });
  }

  function setup(group) {
    var dragged = null;
    formRows(group).forEach(addHandle);

    group.addEventListener('dragstart', function (event) {
      var tr = event.target.closest && event.target.closest('tr.form-row');
      if (!tr || !tr.draggable) return;
      dragged = tr;
      tr.classList.add('is-dragging');
      event.dataTransfer.effectAllowed = 'move';
      try { event.dataTransfer.setData('text/plain', ''); } catch (err) { /* старые браузеры */ }
    });

    group.addEventListener('dragover', function (event) {
      if (!dragged) return;
      var tr = event.target.closest && event.target.closest('tr.form-row');
      if (!tr || tr === dragged || tr.classList.contains('empty-form')) return;
      event.preventDefault();
      var box = tr.getBoundingClientRect();
      var below = event.clientY > box.top + box.height / 2;
      tr.parentNode.insertBefore(dragged, below ? tr.nextSibling : tr);
    });

    group.addEventListener('drop', function (event) {
      if (dragged) event.preventDefault();
    });

    group.addEventListener('dragend', function () {
      if (!dragged) return;
      dragged.classList.remove('is-dragging');
      dragged.draggable = false;
      dragged = null;
      refresh(group);
    });

    group.addEventListener('change', function () { refresh(group); });
    refresh(group);
  }

  /* Превью выбранных файлов у поля «Загрузить фото» */
  function showPicked(input) {
    var box = input.parentNode.querySelector('.shop-picked');
    if (!box) {
      box = document.createElement('div');
      box.className = 'shop-picked';
      input.parentNode.appendChild(box);
    }
    box.textContent = '';

    var files = Array.prototype.slice.call(input.files || []);
    if (!files.length) return;

    var note = document.createElement('p');
    note.className = 'shop-picked__note';
    note.textContent = 'Выбрано файлов: ' + files.length +
      '. Загрузятся при сохранении и встанут после уже загруженных.';
    box.appendChild(note);

    files.forEach(function (file) {
      if (!/^image\//.test(file.type)) return;
      var img = document.createElement('img');
      img.alt = file.name;
      img.title = file.name;
      img.src = URL.createObjectURL(file);
      img.addEventListener('load', function () { URL.revokeObjectURL(img.src); });
      box.appendChild(img);
    });
  }

  document.addEventListener('change', function (event) {
    var input = event.target;
    if (input.matches && input.matches('input[type="file"][name="new_photos"]')) {
      showPicked(input);
    }
  });

  /* Строка, добавленная кнопкой «Добавить ещё», тоже получает ручку */
  document.addEventListener('formset:added', function (event) {
    if (!event.detail || event.detail.formsetName !== 'photos') return;
    addHandle(event.target);
    var group = document.querySelector(GROUP);
    if (group) refresh(group);
  });

  function init() {
    var group = document.querySelector(GROUP);
    if (group) setup(group);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
