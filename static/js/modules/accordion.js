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
