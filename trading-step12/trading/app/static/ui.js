/* Step 12: one floating menu for every page (bottom bar on phone and on PC), a "More" sheet on phones, and the dark / light switch.
   notify.js adds the Notifications link to the first <nav> of the page, which is this menu. Display only. */
(function () {
  var root = document.documentElement, here = location.pathname;
  var LINKS = [['/', 'Home'], ['/upcoming', 'Upcoming'], ['/history', 'History'], ['/research', 'Research', 1],
               ['/reports', 'Reports', 1], ['/learning', 'Learning', 1], ['/knowledge', 'Knowledge', 1]];
  var themeButtons = [];

  function current() { return root.getAttribute('data-theme') === 'light' ? 'light' : 'dark'; }
  function paintThemeButtons() {
    var light = current() === 'light';
    themeButtons.forEach(function (b) {
      b.textContent = light ? 'Dark mode' : 'Light mode';
      b.setAttribute('aria-label', light ? 'Switch to dark theme' : 'Switch to light theme');
    });
    document.querySelectorAll('meta[name=theme-color]').forEach(function (m) {
      m.removeAttribute('media');
      m.setAttribute('content', light ? '#eef1fa' : '#070b17');
    });
  }
  function setTheme(t) {
    root.setAttribute('data-theme', t);
    try { localStorage.theme = t; } catch (e) { /* private mode: the choice just is not remembered */ }
    paintThemeButtons();
    window.dispatchEvent(new Event('ptheme'));        // the chart on the coin page repaints itself
  }
  function themeButton(extra) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'themebtn' + (extra ? ' ' + extra : '');
    b.onclick = function () { setTheme(current() === 'light' ? 'dark' : 'light'); };
    themeButtons.push(b);
    return b;
  }
  function link(p, extra) {
    var a = document.createElement('a');
    a.href = p[0];
    a.textContent = p[1];
    a.title = p[1];
    if (extra) a.className = extra;
    if (here === p[0] || (p[0] === '/' && here.indexOf('/coin/') === 0)) a.setAttribute('aria-current', 'page');
    return a;
  }

  var nav = document.createElement('nav');
  nav.id = 'appnav';
  nav.setAttribute('aria-label', 'Main menu');
  LINKS.forEach(function (p) { nav.appendChild(link(p, p[2] ? 'more' : '')); });

  var sheet = document.createElement('div');            // phone only: the pages that do not fit in the bar
  sheet.id = 'moresheet';
  sheet.setAttribute('aria-label', 'More pages');
  LINKS.forEach(function (p) { if (p[2]) sheet.appendChild(link(p)); });
  sheet.appendChild(themeButton());

  var more = document.createElement('button');
  more.type = 'button';
  more.className = 'morebtn';
  more.textContent = 'More';
  more.setAttribute('aria-expanded', 'false');
  more.setAttribute('aria-controls', 'moresheet');
  function toggle(open) {
    var on = typeof open === 'boolean' ? open : !sheet.classList.contains('open');
    sheet.classList.toggle('open', on);
    more.setAttribute('aria-expanded', String(on));
  }
  more.onclick = function (e) { e.stopPropagation(); toggle(); };
  sheet.onclick = function (e) { if (e.target.closest('a')) toggle(false); };
  document.addEventListener('click', function (e) { if (!sheet.contains(e.target)) toggle(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') toggle(false); });
  nav.appendChild(more);
  nav.appendChild(themeButton());

  document.body.prepend(nav);
  document.body.appendChild(sheet);
  paintThemeButtons();
  document.addEventListener('DOMContentLoaded', function () {
    var l = document.getElementById('ptn-link');
    if (l && here === '/notifications') l.setAttribute('aria-current', 'page');
  });
})();
