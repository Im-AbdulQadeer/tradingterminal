/* Menu for viewer accounts (step 14, step 24 look). Used instead of ui.js and notify.js on every page a viewer opens:
   the menu has only the pages a viewer may see, a Notifications page (step 18, drawn by valerts.js), a Log out button and no install prompt.
   It looks and folds exactly like the owner's menu. The light / dark icon sits beside the Simple / Pro button.
   Text can be selected and copied here, so a viewer can copy a trade plan into their own Binance. */
(function () {
  'use strict';
  window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); });
  var here = location.pathname, root = document.documentElement, nav = document.createElement('nav');
  nav.id = 'appnav';
  nav.setAttribute('aria-label', 'Main menu');
  [['/', 'Home'], ['/trades', 'Trades'], ['/history', 'History'], ['/research', 'Research', 1], ['/reports', 'Reports', 1], ['/performance', 'Performance', 1], ['/notifications', 'Notifications', 1], ['/about', 'About', 1]].forEach(function (p) {
    var a = document.createElement('a');
    a.href = p[0];
    a.textContent = p[1];
    a.title = p[1];
    if (p[2]) a.className = 'more';
    if (here === p[0] || (p[0] === '/' && here.indexOf('/coin/') === 0) || (p[0] === '/trades' && here === '/upcoming')) a.setAttribute('aria-current', 'page');
    nav.appendChild(a);
  });

  var out = document.createElement('a');
  out.href = '/login?as=viewer';
  out.id = 'vlogout';
  out.className = 'more';
  out.textContent = 'Log out';
  out.title = 'Log out';
  out.style.setProperty('--i', 'url("data:image/svg+xml,' + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='#000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><path d='M9 21H5V3h4M16 17l5-5-5-5M21 12H9'/></svg>") + '")');
  out.onclick = function (e) {
    e.preventDefault();
    fetch('/logout', { method: 'POST' }).catch(function () {}).then(function () { location.href = '/login?as=viewer'; });
  };
  nav.appendChild(out);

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

  var more = document.createElement('button');
  more.type = 'button';
  more.id = 'morebtn';
  more.textContent = 'More';
  more.setAttribute('aria-expanded', 'false');
  more.onclick = function () { more.setAttribute('aria-expanded', nav.classList.toggle('open')); };
  nav.appendChild(more);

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
})();
