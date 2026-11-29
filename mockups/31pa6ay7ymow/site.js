// Edinstvo Dance Studio: мобильное меню, появление блоков, плавная прокрутка, копирование телефона.
(function () {
  var doc = document.documentElement;
  doc.classList.add('js');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Мобильное меню
  var btn = document.querySelector('.menu-btn');
  var nav = document.getElementById('nav');
  var shade = document.querySelector('.nav-shade');
  var close = document.querySelector('.nav-close');
  function setOpen(open) {
    if (!nav) return;
    nav.classList.toggle('open', open);
    if (shade) shade.classList.toggle('open', open);
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open && close) close.focus();
    if (!open && btn && nav.contains(document.activeElement)) btn.focus();
  }
  if (btn) btn.addEventListener('click', function () { setOpen(!nav.classList.contains('open')); });
  if (close) close.addEventListener('click', function () { setOpen(false); });
  if (shade) shade.addEventListener('click', function () { setOpen(false); });
  if (nav) nav.addEventListener('click', function (e) { if (e.target.closest('a')) setOpen(false); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && nav && nav.classList.contains('open')) setOpen(false);
  });

  // Появление блоков
  var items = document.querySelectorAll('.reveal');
  if (!reduce && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('shown'); io.unobserve(en.target); }
      });
    }, { rootMargin: '0px 0px -8% 0px' });
    items.forEach(function (el) { io.observe(el); });
  } else {
    items.forEach(function (el) { el.classList.add('shown'); });
  }

  // Плавная прокрутка к якорям
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a) return;
    var id = a.getAttribute('href').slice(1);
    var target = id && document.getElementById(id);
    if (!target) return;
    e.preventDefault();
    target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    history.replaceState(null, '', location.pathname + location.search);
  });

  // Скопировать телефон (кнопка скрыта, пока номера нет)
  document.querySelectorAll('[data-copy-phone]').forEach(function (b) {
    b.addEventListener('click', function () {
      var phone = b.getAttribute('data-copy-phone');
      if (!phone || !navigator.clipboard) return;
      navigator.clipboard.writeText(phone).then(function () {
        var old = b.textContent; b.textContent = 'Скопировано';
        setTimeout(function () { b.textContent = old; }, 1800);
      });
    });
  });
})();
