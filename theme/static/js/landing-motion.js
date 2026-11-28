// Landing page motion that goes beyond the shared scroll reveal (scroll-reveal.js):
// scroll progress bar, nav state, active nav link, hero background drift and the
// dashboard number count-up. Only transform and opacity are animated, scroll work
// is throttled to one requestAnimationFrame per frame, and everything that moves
// on its own is skipped when the visitor prefers reduced motion.
(function () {
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var nav = document.querySelector('nav');
  var bar = document.getElementById('scroll-progress');
  var drifting = Array.prototype.slice.call(document.querySelectorAll('[data-parallax]'));
  var ticking = false;

  function frame() {
    ticking = false;
    var y = window.pageYOffset || document.documentElement.scrollTop || 0;
    var max = document.documentElement.scrollHeight - window.innerHeight;

    if (nav) nav.setAttribute('data-scrolled', y > 8 ? 'true' : 'false');
    if (bar) bar.style.transform = 'scaleX(' + (max > 0 ? Math.min(1, y / max) : 0).toFixed(4) + ')';

    if (!reduce) {
      drifting.forEach(function (el) {
        var host = el.parentElement.getBoundingClientRect();
        if (host.bottom < 0) return; // hero is out of view: leave it alone
        var f = parseFloat(el.getAttribute('data-parallax')) || 0.15;
        el.style.transform = 'translate3d(0,' + Math.min(y * f, 140).toFixed(1) + 'px,0)';
      });
    }
  }

  function onScroll() {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(frame);
    }
  }

  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  frame();

  // Highlight the nav link for the section that is currently mid-screen.
  var links = {};
  Array.prototype.forEach.call(document.querySelectorAll('nav a[href^="#"]'), function (a) {
    var id = a.getAttribute('href').slice(1);
    if (!id) return;
    (links[id] = links[id] || []).push(a);
  });
  var ids = Object.keys(links);
  if (ids.length && 'IntersectionObserver' in window) {
    var current = null;
    var paint = function () {
      ids.forEach(function (id) {
        links[id].forEach(function (a) {
          if (id === current) a.setAttribute('aria-current', 'true');
          else a.removeAttribute('aria-current');
        });
      });
    };
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) current = e.target.id;
        else if (current === e.target.id) current = null;
      });
      paint();
    }, { rootMargin: '-45% 0px -50% 0px' });
    ids.forEach(function (id) {
      var section = document.getElementById(id);
      if (section) io.observe(section);
    });
  }

  // Count the dashboard numbers up from zero once, shortly after the hero appears.
  if (!reduce) {
    Array.prototype.forEach.call(document.querySelectorAll('[data-count]'), function (el) {
      var target = parseInt(el.getAttribute('data-count'), 10);
      if (!isFinite(target)) return;
      el.textContent = '0';
      window.setTimeout(function () {
        var start = null;
        var duration = 900;
        var step = function (ts) {
          if (start === null) start = ts;
          var t = Math.min(1, (ts - start) / duration);
          el.textContent = String(Math.round(target * (1 - Math.pow(1 - t, 3))));
          if (t < 1) window.requestAnimationFrame(step);
        };
        window.requestAnimationFrame(step);
      }, 350);
    });
  }
})();
