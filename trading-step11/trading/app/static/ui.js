/* Step 11: one menu for every page (bottom on phones, side on PC). notify.js adds the Notifications link to it. */
(function () {
  var nav = document.createElement('nav'), here = location.pathname;
  nav.id = 'appnav';
  nav.setAttribute('aria-label', 'Main menu');
  [['/', 'Home'], ['/upcoming', 'Upcoming'], ['/history', 'History'], ['/research', 'Research', 1],
   ['/reports', 'Reports', 1], ['/learning', 'Learning', 1], ['/knowledge', 'Knowledge', 1]].forEach(function (p) {
    var a = document.createElement('a');
    a.href = p[0];
    a.textContent = p[1];
    if (p[2]) a.className = 'more';
    if (here === p[0]) a.setAttribute('aria-current', 'page');
    nav.appendChild(a);
  });
  var more = document.createElement('button');
  more.type = 'button';
  more.textContent = 'More';
  more.setAttribute('aria-expanded', 'false');
  more.onclick = function () { more.setAttribute('aria-expanded', nav.classList.toggle('open')); };
  nav.appendChild(more);
  document.body.prepend(nav);
  document.addEventListener('DOMContentLoaded', function () {
    var link = document.getElementById('ptn-link');
    if (link && here === '/notifications') link.setAttribute('aria-current', 'page');
  });
})();
