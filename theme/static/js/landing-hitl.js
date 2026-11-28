// Interactive "human in the loop" walkthrough on the landing page.
// A stepper picks which demo to show; each demo is small and runs entirely in the browser.
// Autoplay advances when the selected step's progress bar finishes (see app.css), pauses while
// the section is hovered, focused or off screen, and stops for good after the first interaction.
(function () {
  var root = document.getElementById('hitl-process');
  if (!root) return;

  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var tabs = Array.prototype.slice.call(root.querySelectorAll('[role="tab"]'));
  var panels = Array.prototype.slice.call(root.querySelectorAll('[role="tabpanel"]'));
  var current = 0;
  var stopped = reduce;
  var visible = false;
  var hovering = false;
  var focused = false;

  if (stopped) root.setAttribute('data-autoplay', 'off');

  function updatePaused() {
    root.setAttribute('data-paused', (!visible || hovering || focused) ? 'true' : 'false');
  }

  function stopAutoplay() {
    stopped = true;
    root.setAttribute('data-autoplay', 'off');
  }

  function select(i, moveFocus) {
    current = (i + tabs.length) % tabs.length;
    tabs.forEach(function (tab, n) {
      var on = n === current;
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
      tab.tabIndex = on ? 0 : -1;
    });
    panels.forEach(function (panel, n) { panel.hidden = n !== current; });
    if (moveFocus) tabs[current].focus();
  }

  tabs.forEach(function (tab, i) {
    tab.addEventListener('click', function () { stopAutoplay(); select(i, false); });
    tab.addEventListener('keydown', function (e) {
      var next = null;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') next = i + 1;
      else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') next = i - 1;
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = tabs.length - 1;
      if (next !== null) { e.preventDefault(); stopAutoplay(); select(next, true); }
    });
  });

  // advance when the progress bar of the selected step completes
  root.addEventListener('animationend', function (e) {
    if (!stopped && e.target.classList && e.target.classList.contains('hitl-bar')) select(current + 1, false);
  });

  root.addEventListener('mouseenter', function () { hovering = true; updatePaused(); });
  root.addEventListener('mouseleave', function () { hovering = false; updatePaused(); });
  root.addEventListener('focusin', function () { focused = true; updatePaused(); });
  root.addEventListener('focusout', function () { focused = false; updatePaused(); });
  panels.forEach(function (panel) { panel.addEventListener('click', stopAutoplay); });

  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      updatePaused();
    }, { threshold: 0.35 }).observe(root);
  } else {
    visible = true;
    updatePaused();
  }

  // ---- Demo 1: the AI suggests, you override
  var override = root.querySelector('[data-demo="override"]');
  if (override) {
    var ratingButtons = Array.prototype.slice.call(override.querySelectorAll('[data-score]'));
    var overrideText = override.querySelector('[data-override-text]');
    var aiScore = 3;
    var setScore = function (n) {
      ratingButtons.forEach(function (b) { b.setAttribute('aria-pressed', Number(b.getAttribute('data-score')) === n ? 'true' : 'false'); });
      if (n === aiScore) {
        override.setAttribute('data-state', 'ai');
      } else {
        override.setAttribute('data-state', 'you');
        overrideText.textContent = 'You changed it to ' + n + '. Your score counts, not the AI’s.';
      }
    };
    ratingButtons.forEach(function (b) {
      b.addEventListener('click', function () { setScore(Number(b.getAttribute('data-score'))); });
    });
    override.querySelector('[data-reset]').addEventListener('click', function () { setScore(aiScore); });
  }

  // ---- Demo 2: agents plan, you approve
  var approve = root.querySelector('[data-demo="approve"]');
  if (approve) {
    var items = Array.prototype.slice.call(approve.querySelectorAll('[data-steps] li'));
    var timers = [];
    var clearTimers = function () { timers.forEach(window.clearTimeout); timers = []; };
    var resetPlan = function () {
      clearTimers();
      items.forEach(function (li) { li.setAttribute('data-done', 'false'); });
      approve.setAttribute('data-state', 'pending');
    };
    approve.querySelector('[data-approve]').addEventListener('click', function () {
      approve.setAttribute('data-state', 'running');
      items.forEach(function (li, n) {
        timers.push(window.setTimeout(function () { li.setAttribute('data-done', 'true'); }, (reduce ? 0 : 500) * (n + 1)));
      });
      timers.push(window.setTimeout(function () { approve.setAttribute('data-state', 'done'); }, (reduce ? 0 : 500) * (items.length + 1)));
    });
    approve.querySelector('[data-reject]').addEventListener('click', function () {
      clearTimers();
      approve.setAttribute('data-state', 'rejected');
    });
    Array.prototype.forEach.call(approve.querySelectorAll('[data-reset]'), function (b) { b.addEventListener('click', resetPlan); });
  }

  // ---- Demo 3: the numbers stay fixed, AI figures stay drafts until confirmed
  var fixed = root.querySelector('[data-demo="fixed"]');
  if (fixed) {
    var runs = fixed.querySelector('[data-runs]');
    var runButton = fixed.querySelector('[data-run]');
    var count = 1;
    runButton.addEventListener('click', function () {
      runButton.disabled = true;
      runButton.textContent = 'Scoring…';
      window.setTimeout(function () {
        count += 1;
        var pill = document.createElement('span');
        pill.className = 'rounded-full bg-gray-100 px-3 py-1 text-sm font-semibold text-gray-800';
        pill.textContent = 'Run ' + count + ' · 65';
        runs.appendChild(pill);
        while (runs.children.length > 6) runs.removeChild(runs.firstChild);
        runButton.disabled = false;
        runButton.textContent = 'Score these answers again';
      }, reduce ? 0 : 450);
    });
    fixed.querySelector('[data-confirm]').addEventListener('click', function () { fixed.setAttribute('data-state', 'confirmed'); });
    fixed.querySelector('[data-unconfirm]').addEventListener('click', function () { fixed.setAttribute('data-state', 'draft'); });
  }
})();
