// Flex studio: мобильное меню, появление блоков, плавная прокрутка, копирование телефона.
(function () {
  var doc = document.documentElement;
  doc.classList.add('js');

  // Мобильное меню
  var btn = document.querySelector('.menu-btn');
  var nav = document.getElementById('nav');
  var scrim = document.querySelector('.scrim');
  var closeBtn = document.querySelector('.nav-close');
  function setOpen(open) {
    if (!nav || !btn) return;
    nav.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (scrim) scrim.hidden = !open;
    if (open && closeBtn) closeBtn.focus();
  }
  if (btn && nav) {
    btn.addEventListener('click', function () { setOpen(!nav.classList.contains('open')); });
    if (closeBtn) closeBtn.addEventListener('click', function () { setOpen(false); btn.focus(); });
    if (scrim) scrim.addEventListener('click', function () { setOpen(false); });
    nav.querySelectorAll('a').forEach(function (a) { a.addEventListener('click', function () { setOpen(false); }); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && nav.classList.contains('open')) { setOpen(false); btn.focus(); }
    });
  }

  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Появление блоков
  var items = document.querySelectorAll('.reveal');
  if (!reduce && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('shown'); io.unobserve(en.target); }
      });
    }, { threshold: 0.12 });
    items.forEach(function (el) { io.observe(el); });
  } else {
    items.forEach(function (el) { el.classList.add('shown'); });
  }

  // Плавная прокрутка к якорям
  document.querySelectorAll('a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      var id = a.getAttribute('href').slice(1);
      var target = id && document.getElementById(id);
      if (!target) return;
      e.preventDefault();
      target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
      if (history.replaceState) history.replaceState(null, '', location.pathname);
    });
  });

  // Скопировать телефон (кнопка скрыта, пока номера нет)
  document.querySelectorAll('[data-copy-phone]').forEach(function (b) {
    b.addEventListener('click', function () {
      var num = b.getAttribute('data-copy-phone');
      if (!num || !navigator.clipboard) return;
      navigator.clipboard.writeText(num).then(function () {
        var old = b.textContent; b.textContent = 'Скопировано';
        setTimeout(function () { b.textContent = old; }, 1500);
      });
    });
  });
  // Просмотр через htmlpreview.github.io: он переписывает ссылки, но не action формы.
  if (location.hostname === 'htmlpreview.github.io') {
    document.querySelectorAll('form[action]').forEach(function (f) {
      f.addEventListener('submit', function (e) {
        e.preventDefault();
        location.href = location.href.replace(/[^\/?]*$/, f.getAttribute('action'));
      });
    });
  }
})();
