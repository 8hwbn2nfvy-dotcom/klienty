// Стимул: мобильное меню, появление блоков, плавная прокрутка, копирование телефона.
(function () {
  var root = document.documentElement;
  root.classList.add('js');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var body = document.body;
  var toggle = document.querySelector('.nav-toggle');
  var closeBtn = document.querySelector('.nav-close');
  var scrim = document.querySelector('.scrim');
  var nav = document.getElementById('nav');

  function setMenu(open) {
    body.classList.toggle('menu-open', open);
    if (toggle) toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open && closeBtn) closeBtn.focus();
    if (!open && toggle && nav && nav.contains(document.activeElement)) toggle.focus();
  }
  if (toggle) toggle.addEventListener('click', function () { setMenu(!body.classList.contains('menu-open')); });
  if (closeBtn) closeBtn.addEventListener('click', function () { setMenu(false); });
  if (scrim) scrim.addEventListener('click', function () { setMenu(false); });
  if (nav) nav.addEventListener('click', function (e) { if (e.target.closest('a')) setMenu(false); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && body.classList.contains('menu-open')) setMenu(false);
  });
  window.matchMedia('(min-width: 1024px)').addEventListener('change', function (m) { if (m.matches) setMenu(false); });

  // Плавная прокрутка к якорям на этой же странице
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a) return;
    var id = a.getAttribute('href').slice(1);
    var target = id && document.getElementById(id);
    if (!target) return;
    e.preventDefault();
    target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    if (history.replaceState) history.replaceState(null, '', location.pathname + location.search);
  });

  // Появление блоков
  var items = document.querySelectorAll('.reveal');
  if (reduce || !('IntersectionObserver' in window)) {
    items.forEach(function (el) { el.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); }
      });
    }, { threshold: 0.12 });
    items.forEach(function (el) { io.observe(el); });
  }

  // Кнопка «Скопировать телефон» (скрыта, пока номера нет в данных)
  document.querySelectorAll('[data-copy-phone]').forEach(function (btn) {
    if (btn.hidden) return;
    btn.addEventListener('click', function () {
      var num = btn.getAttribute('data-copy-phone');
      if (!num || !navigator.clipboard) return;
      navigator.clipboard.writeText(num).then(function () {
        var old = btn.textContent;
        btn.textContent = 'Скопировано';
        setTimeout(function () { btn.textContent = old; }, 1600);
      });
    });
  });
})();
