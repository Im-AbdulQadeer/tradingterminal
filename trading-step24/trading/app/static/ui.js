/* The menu of the owner's pages (step 24 look). Mobile: the bottom bar with the More sheet. Desktop: a glass side menu that is either a narrow bar
   with only the icons or opens to the side with the icon and the name of every option; the choice is kept on this device. The light / dark
   icon is not in the menu: it sits beside the Simple / Pro button (or in the top corner of a page that has no such button). */
(function () {
  'use strict';
  var here = location.pathname, root = document.documentElement, nav = document.createElement('nav');
  nav.id = 'appnav';
  nav.setAttribute('aria-label', 'Main menu');
  [['/','Home'],['/trades','Trades'],['/history','History'],['/research','Research',2],['/reports','Reports',1],['/learning','Learning',2],['/strategies','Strategies',2],['/performance','Performance',1],['/knowledge','Knowledge',2],['/about','About',1]].forEach(function (p) {
    var a = document.createElement('a');
    a.href = p[0];
    a.textContent = p[1];
    a.title = p[1];
    if (p[2]) a.className = p[2] === 2 ? 'more desk' : 'more';
    if (here === p[0] || (p[0] === '/trades' && here === '/upcoming')) a.setAttribute('aria-current', 'page');
    nav.appendChild(a);
  });

  /* the light / dark icon */
  var theme = document.createElement('button');
  theme.type = 'button';
  theme.id = 'themebtn';
  function paint() {
    var light = root.dataset.theme === 'light';
    theme.setAttribute('aria-label', light ? 'Switch to dark theme' : 'Switch to light theme');
    theme.title = theme.getAttribute('aria-label');
    document.querySelectorAll('meta[name="theme-color"]').forEach(function (m) { m.content = light ? '#f2f2f7' : '#07080d'; });
  }
  theme.onclick = function () {
    root.dataset.theme = root.dataset.theme === 'light' ? 'dark' : 'light';
    try { localStorage.setItem('theme', root.dataset.theme); } catch (e) {}
    paint();
    window.dispatchEvent(new Event('themechange'));
  };
  paint();
  var mode = document.getElementById('mode'), bar = document.querySelector('header');
  if (mode) mode.insertAdjacentElement('afterend', theme);
  else if (bar) { theme.className = 'float'; bar.classList.add('has-theme'); bar.appendChild(theme); }
  else document.body.appendChild(theme);

  /* mobile: the More sheet */
  var more = document.createElement('button');
  more.type = 'button';
  more.id = 'morebtn';
  more.textContent = 'More';
  more.setAttribute('aria-expanded', 'false');
  more.onclick = function () { more.setAttribute('aria-expanded', nav.classList.toggle('open')); };
  nav.appendChild(more);

  /* desktop: narrow icon bar or open to the side */
  var side = document.createElement('button');
  side.type = 'button';
  side.id = 'sidebtn';
  function fold(min) {
    root.dataset.side = min ? 'min' : '';
    side.textContent = min ? 'Expand' : 'Collapse';
    side.setAttribute('aria-label', min ? 'Expand menu' : 'Collapse menu');
    side.setAttribute('aria-expanded', min ? 'false' : 'true');
    side.title = side.getAttribute('aria-label');
  }
  var saved = '';
  try { saved = localStorage.getItem('side'); } catch (e) {}
  fold(saved === 'min');
  side.onclick = function () {
    var min = root.dataset.side !== 'min';
    try { localStorage.setItem('side', min ? 'min' : 'full'); } catch (e) {}
    fold(min);
    window.dispatchEvent(new Event('resize'));
    setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 350);
  };
  nav.prepend(side);
  document.body.prepend(nav);
  document.addEventListener('DOMContentLoaded', function () {
    var link = document.getElementById('ptn-link');
    if (link && here === '/notifications') link.setAttribute('aria-current', 'page');
  });
})();
['contextmenu', 'copy', 'cut', 'selectstart', 'dragstart'].forEach(function (n) { document.addEventListener(n, function (e) { if (!(e.target.closest && e.target.closest('input,textarea'))) e.preventDefault(); }); });
