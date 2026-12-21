// Listings: older years shown in place, and a filter over all posts.
// Without this script a page is its lists and its links (DESIGN, "Listings").
// A `div.listing-js` says where it works:
//   data-years   the page whose list links the years ("" : the list beside it)
//   data-filter  a box that narrows every post of the page
(function () {
  'use strict';
  var AUTO = 3; // years shown by scrolling before the reader asks again
  var seen = Object.create(null);

  document.querySelectorAll('div.listing-js').forEach(function (box) {
    var d = box.dataset;
    var main = box.closest('article, main') || box.parentNode;
    var queue = null, busy = null, auto = 0, near = false, button = null, input = null, status = null, yl = null;

    function make(tag, cls, text) {
      var e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text) e.textContent = text;
      return e;
    }
    function say(text) { if (status) status.textContent = text; }
    function absolute(a, base) { a.setAttribute('href', new URL(a.getAttribute('href'), base).href); }

    // the posts the page shows already are not shown again
    main.querySelectorAll('li > a, .card a').forEach(function (a) { seen[a.href] = true; });

    // the year pages to show, newest first
    function years() {
      if (d.years === undefined) return Promise.resolve([]);
      var from = function (doc, base) {
        var found = [];
        doc.querySelectorAll('ul a').forEach(function (a) {
          var u = new URL(a.getAttribute('href'), base);
          if (/\/\d{4}\/$/.test(u.pathname)) found.push(u.href);
        });
        return found;
      };
      if (d.years === '') {
        var list = [box.previousElementSibling, box.nextElementSibling].filter(function (e) {
          return e && e.tagName === 'UL';
        })[0];
        return Promise.resolve(list ? from(list, location.href) : []);
      }
      var url = new URL(d.years, location.href).href;
      return fetch(url).then(function (r) { return r.text(); }).then(function (t) {
        return from(new DOMParser().parseFromString(t, 'text/html'), url);
      });
    }

    function label(url) { return d.lMore.replace('%s', url.replace(/\/$/, '').split('/').pop()); }

    // one more year, under the page's posts
    function next() {
      if (busy) return busy;
      if (!queue.length) return Promise.resolve(false);
      var url = queue.shift();
      busy = fetch(url).then(function (r) { return r.text(); }).then(function (t) {
        var page = new DOMParser().parseFromString(t, 'text/html');
        var year = make('section', 'listing-year');
        var h = make('h2');
        var link = make('a', '', url.replace(/\/$/, '').split('/').pop());
        link.href = url;
        h.appendChild(link);
        year.appendChild(h);
        // the page's lists, under their month's headings (not the page's own
        // title, nor its navigation)
        var from = page.querySelector('main') || page.body;
        from.querySelectorAll('h2, h3, h4, ul').forEach(function (e) {
          if (e.closest('nav, header, aside, footer') || (e.tagName === 'UL' && e.parentNode.closest('ul'))) return;
          if (e.tagName === 'UL') {
            e.querySelectorAll('li').forEach(function (li) {
              var a = li.querySelector('a');
              if (!a) return;
              absolute(a, url);
              if (seen[a.href]) { li.remove(); } else { seen[a.href] = true; }
            });
            if (e.children.length) year.appendChild(document.importNode(e, true));
          } else {
            year.appendChild(make('h3', '', e.textContent));
          }
        });
        // a month with no post left shows nothing
        Array.prototype.slice.call(year.querySelectorAll('h3')).forEach(function (m) {
          var n = m.nextElementSibling;
          if (!n || n.tagName !== 'UL') m.remove();
        });
        box.insertBefore(year, button);
        apply();
        say(link.textContent);
        return true;
      }).catch(function () { return false; }).then(function (ok) { busy = null; update(); return ok; });
      return busy;
    }

    function update() {
      if (!button) return;
      if (!queue.length) { button.remove(); button = null; return; }
      button.textContent = label(queue[0]);
    }

    function everything() {
      if (!queue || !queue.length) return Promise.resolve();
      say(d.lLoading);
      return next().then(everything);
    }

    function apply() {
      if (!input) return;
      var words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      var items = Array.prototype.filter.call(main.querySelectorAll('li'), function (li) {
        return li.querySelector(':scope > a') && !li.closest('nav, header, aside') && li.parentNode !== yl;
      });
      var shown = 0;
      items.forEach(function (li) {
        var a = li.querySelector(':scope > a');
        var text = (li.textContent + ' ' + (a.dataset.q || '')).toLowerCase();
        var ok = words.every(function (w) { return text.indexOf(w) >= 0; });
        li.hidden = !ok;
        if (ok) shown++;
      });
      main.querySelectorAll('ul').forEach(function (ul) {
        if (ul !== yl && !ul.closest('nav, header, aside') && ul.querySelector('li > a')) {
          ul.hidden = !ul.querySelector('li:not([hidden])');
        }
      });
      main.querySelectorAll('h2, h3').forEach(function (h) {
        var n = h.nextElementSibling;
        if (n && n.tagName === 'UL' && n.classList.length === 0 && !h.closest('header')) h.hidden = n.hidden;
      });
      main.querySelectorAll('section.listing-year').forEach(function (s) {
        s.hidden = !s.querySelector('li:not([hidden])') && words.length > 0;
      });
      say(words.length ? d.lCount.replace('%1', shown).replace('%2', items.length) : '');
    }

    function start() {
      var ready = Promise.resolve();
      if (d.years !== undefined) {
        ready = years().then(function (list) {
          queue = list.filter(function (u) { return u !== location.href; });
          var ul = box.previousElementSibling;
          if (!ul || ul.tagName !== 'UL') ul = box.nextElementSibling;
          if (ul && ul.tagName === 'UL' && d.years === '') yl = ul;
          if (!queue.length) return;
          // the button replaces the links to the years and to the older posts
          // (a filter finds a year by its number, as it is in the lines)
          if (yl) yl.hidden = true;
          (document.querySelector('main') || document).querySelectorAll('a[rel="next"]').forEach(function (a) { (a.closest('nav, p') || a).hidden = true; });
          button = make('button', 'listing-more', label(queue[0]));
          button.type = 'button';
          button.addEventListener('click', function () { auto = 0; next(); });
          box.appendChild(button);
          if ('IntersectionObserver' in window) {
            var again = function () { if (near && button && auto < AUTO) { auto++; next().then(again); } };
            new IntersectionObserver(function (es) {
              near = es[0].isIntersecting;
              again();
            }, { rootMargin: '400px' }).observe(button);
          }
        });
      }
      if (d.filter !== undefined) {
        input = make('input', 'listing-filter');
        input.type = 'search';
        input.placeholder = d.lFilter;
        input.setAttribute('aria-label', d.lFilter);
        status = make('p', 'listing-status');
        status.setAttribute('role', 'status');
        box.insertBefore(status, box.firstChild);
        box.insertBefore(input, box.firstChild);
        var run = function () {
          var q = input.value.trim();
          var url = new URL(location.href);
          if (q) url.searchParams.set('q', q); else url.searchParams.delete('q');
          history.replaceState(null, '', url);
          (q ? ready.then(everything) : Promise.resolve()).then(apply);
        };
        input.addEventListener('input', run);
        var q = new URL(location.href).searchParams.get('q');
        if (q) { input.value = q; run(); }
      }
    }
    start();
  });
})();
