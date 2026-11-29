// Мобильное меню, появление блоков, плавная прокрутка, кнопка «Скопировать телефон».
(function () {
  var doc = document.documentElement;
  doc.classList.add('js');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var body = document.body;
  var toggle = document.querySelector('.nav-toggle');
  var nav = document.getElementById('nav');
  var close = document.querySelector('.nav-close');
  var scrim = document.querySelector('.scrim');

  function menu(open) {
    body.classList.toggle('menu-open', open);
    if (toggle) toggle.setAttribute('aria-expanded', String(open));
    if (open && close) close.focus();
    else if (toggle && nav && nav.contains(document.activeElement)) toggle.focus();
  }
  if (toggle) toggle.addEventListener('click', function () { menu(!body.classList.contains('menu-open')); });
  if (close) close.addEventListener('click', function () { menu(false); });
  if (scrim) scrim.addEventListener('click', function () { menu(false); });
  if (nav) nav.addEventListener('click', function (e) { if (e.target.closest('a')) menu(false); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && body.classList.contains('menu-open')) menu(false);
  });
  window.matchMedia('(min-width: 1024px)').addEventListener('change', function (m) { if (m.matches) menu(false); });

  var blocks = document.querySelectorAll('.reveal');
  if (reduce || !('IntersectionObserver' in window)) {
    blocks.forEach(function (b) { b.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (list) {
      list.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); }
      });
    }, { threshold: 0.1 });
    blocks.forEach(function (b) { io.observe(b); });
  }

  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a) return;
    var el = document.getElementById(a.getAttribute('href').slice(1));
    if (!el) return;
    e.preventDefault();
    el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
  });

  // Кнопка показывается, только когда в data-phone есть номер
  document.querySelectorAll('[data-copy-phone]').forEach(function (btn) {
    var phone = btn.getAttribute('data-copy-phone') || '';
    if (phone.replace(/\D/g, '').length < 10) { btn.hidden = true; return; }
    btn.hidden = false;
    btn.addEventListener('click', function () {
      if (!navigator.clipboard) return;
      var label = btn.textContent;
      navigator.clipboard.writeText(phone).then(function () {
        btn.textContent = 'Скопировано';
        setTimeout(function () { btn.textContent = label; }, 1800);
      }, function () {});
    });
  });
})();
