/* The Chat link of the owner's menu (step 15; step 21: inside More on mobile and desktop, not in the bottom bar). Loaded only on the owner's pages, after ui.js.
   It lives in its own file so that the public ui.js and the viewer menu never mention the chat: viewers cannot load this file. */
(function () {
  'use strict';
  var nav = document.getElementById('appnav');
  if (!nav || document.getElementById('chatlink')) return;
  var a = document.createElement('a');
  a.id = 'chatlink';
  a.href = '/chat';
  a.textContent = 'Chat';
  a.className = 'more desk';
  a.style.setProperty('--i', 'url("data:image/svg+xml,' + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='#000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><path d='M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-5.4A8 8 0 1 1 21 12z'/><path d='M8.5 11h.01M12 11h.01M15.5 11h.01'/></svg>") + '")');
  if (location.pathname === '/chat') a.setAttribute('aria-current', 'page');
  var history = nav.querySelector('a[href="/history"]');
  if (history && history.nextSibling) nav.insertBefore(a, history.nextSibling);
  else nav.insertBefore(a, nav.querySelector('button') || null);
})();
