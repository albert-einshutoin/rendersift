/* RenderSift P0.5 layout detector. Engine-agnostic: plain DOM + CSSOM, no engine APIs.
 *
 * The harness evaluates this whole file as ONE expression (WebView::evaluate_javascript on
 * Servo, page.evaluate on Chromium) after the settled screenshot, with __RS_OPTS__ replaced by
 * a JSON object. It returns a JSON string:
 *   { meta: {...}, findings: [{type, selector, ids, rect, related, related_ids, detail}], probes: {sel: rect} }
 * It only reads layout; it never changes the page.
 *
 * APIs used (all checked on Servo 0.8 and Chromium): getBoundingClientRect, getComputedStyle,
 * elementFromPoint, scrollWidth/scrollHeight/clientWidth/clientHeight, HTMLImageElement.naturalWidth.
 * Deliberately NOT used: Range.getBoundingClientRect (Servo returns the whole block box, not
 * the text box), getAnimations / checkVisibility (missing on Servo).
 */
(function (OPTS) {
  'use strict';
  var t0 = Date.now();
  var VW = window.innerWidth, VH = window.innerHeight;
  var root = document.scrollingElement || document.documentElement;
  var TOL = 1;          // px slack for rounding
  var ALIGN_TOL = 2;    // px slack for alignment checks
  var MIN_OVERLAP = 2;  // px in each dimension before two boxes "overlap"
  var INK_TOL = 2;      // px of text ink past a box that inkRect ignores (engines differ by ~1 px)
  var ASPECT_TOL = 0.05;
  var SKIP = { SCRIPT: 1, STYLE: 1, TEMPLATE: 1, NOSCRIPT: 1, BR: 1, WBR: 1, LINK: 1, META: 1, TITLE: 1, HEAD: 1, SOURCE: 1, TRACK: 1 };
  var REPLACED = { IMG: 1, SVG: 1, VIDEO: 1, CANVAS: 1, IFRAME: 1, INPUT: 1, BUTTON: 1, SELECT: 1, TEXTAREA: 1, PICTURE: 0 };
  var CLIPPING = { hidden: 1, clip: 1 };
  var SCROLLING = { auto: 1, scroll: 1 };

  // ---- element table -------------------------------------------------------------------
  var all = document.body ? document.body.querySelectorAll('*') : [];
  var info = new Map();
  var list = [];
  for (var i = 0; i < all.length; i++) {
    var el = all[i];
    var tag = el.tagName.toUpperCase();
    if (SKIP[tag]) continue;
    var parent = el.parentElement;
    var pinfo = parent ? info.get(parent) : null;
    if (parent && parent !== document.body && !pinfo) continue;  // under a skipped node
    if (pinfo && pinfo.inSvg) { info.set(el, { inSvg: true, hidden: true }); continue; }
    var cs = getComputedStyle(el);
    var r = el.getBoundingClientRect();
    var hidden = (pinfo && pinfo.hidden) || cs.display === 'none';
    var transparent = (pinfo && pinfo.transparent) || parseFloat(cs.opacity) === 0;
    var item = {
      el: el, tag: tag, cs: cs, r: r, parent: pinfo, inSvg: tag === 'SVG',
      hidden: hidden, transparent: transparent,
      invisible: hidden || transparent || cs.visibility !== 'visible',
      pos: cs.position,
      layer: (pinfo && pinfo.layer) || ((cs.position === 'fixed' || cs.position === 'sticky') ? el : null),
      ownText: hasOwnText(el), replaced: !!REPLACED[tag],
    };
    item.content = item.ownText || item.replaced;
    info.set(el, item);
    list.push(item);
  }
  var visible = list.filter(function (it) { return !it.invisible && it.cs.display !== 'contents'; });

  function hasOwnText(el) {
    for (var n = el.firstChild; n; n = n.nextSibling) {
      if (n.nodeType === 3 && /\S/.test(n.nodeValue)) return true;
    }
    return false;
  }
  function hasContent(el) {
    if (/\S/.test(el.textContent || '')) return true;
    return !!el.querySelector('img,svg,video,canvas,iframe,input,button,select,textarea');
  }
  function srOnly(it) {
    return it.r.width <= 1 && it.r.height <= 1 && it.pos === 'absolute';
  }
  function contains(a, b) { return a === b || a.contains(b); }
  function related(a, b) { return a.contains(b) || b.contains(a); }

  // ---- output helpers ------------------------------------------------------------------
  function selector(el) {
    if (!el || el === document.body) return 'body';
    if (el.id) return '#' + el.id;
    var parts = [];
    var cur = el;
    while (cur && cur !== document.body && cur.nodeType === 1) {
      if (cur.id) { parts.unshift('#' + cur.id); break; }
      var tag = cur.tagName.toLowerCase();
      var n = 1;
      for (var s = cur.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === cur.tagName) n++;
      parts.unshift(tag + ':nth-of-type(' + n + ')');
      cur = cur.parentElement;
    }
    if (!cur || cur === document.body) parts.unshift('body');
    return parts.join(' > ');
  }
  function ids(el) {
    var out = [];
    for (var cur = el; cur && cur !== document.body; cur = cur.parentElement) if (cur.id) out.push(cur.id);
    return out;
  }
  function rect(r) {
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
  }
  var findings = [];
  var seen = {};
  function report(type, el, r, detail, rel) {
    var sel = selector(el);
    var key = type + '|' + sel;
    if (seen[key]) return;
    seen[key] = true;
    findings.push({
      type: type, selector: sel, ids: ids(el), rect: rect(r || el.getBoundingClientRect()),
      related: rel ? selector(rel) : null, related_ids: rel ? ids(rel) : [], detail: detail || {},
    });
  }
  function clippedByAncestor(it, horizontal) {
    // True if some ancestor clips overflow on that axis (so the element can't leak out of it).
    for (var p = it.parent; p; p = p.parent) {
      var ov = horizontal ? p.cs.overflowX : p.cs.overflowY;
      if (CLIPPING[ov] || SCROLLING[ov]) return p;
    }
    return null;
  }
  function inter(a, b) {
    var w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    var h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    return (w >= MIN_OVERLAP && h >= MIN_OVERLAP) ? { left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom), width: w, height: h } : null;
  }
  // Box including visible text spill (overflow: visible + content taller/wider than the box).
  function inkRect(it) {
    var r = it.r, el = it.el;
    if (it.cs.overflowX !== 'visible' && it.cs.overflowY !== 'visible') return r;
    var sw = el.scrollWidth, sh = el.scrollHeight;
    var right = r.right, bottom = r.bottom;
    if (it.cs.overflowX === 'visible' && sw > el.clientWidth + INK_TOL && el.clientWidth > 0) right = r.left + sw;
    if (it.cs.overflowY === 'visible' && sh > el.clientHeight + INK_TOL && el.clientHeight > 0) bottom = r.top + sh;
    return { left: r.left, top: r.top, right: right, bottom: bottom, width: right - r.left, height: bottom - r.top };
  }

  // ---- 1. horizontal overflow ------------------------------------------------------------
  var docW = Math.max(root.scrollWidth, document.body ? document.body.scrollWidth : 0);
  if (docW > VW + TOL) {
    visible.forEach(function (it) {
      if (it.layer && it.pos === 'fixed') return;
      if (it.r.width <= 0 || it.r.height <= 0) return;
      if (!(it.r.right > VW + TOL || it.r.left < -TOL)) return;
      if (clippedByAncestor(it, true)) return;
      var p = it.parent;
      if (p && !p.invisible && (p.r.right > VW + TOL || p.r.left < -TOL)) return;  // report the outermost
      report('horizontal-overflow', it.el, it.r, { scope: 'page', doc_scroll_width: docW, viewport: VW, overflow_px: Math.round(Math.max(it.r.right - VW, -it.r.left)) });
    });
  }
  // Element-level: content spilling sideways out of a visible-overflow box.
  visible.forEach(function (it) {
    if (it.cs.overflowX !== 'visible' || !/block|flex|grid|list-item|table-cell|flow-root/.test(it.cs.display)) return;
    var cw = it.el.clientWidth;
    if (cw <= 0 || !hasContent(it.el)) return;
    var spill = it.el.scrollWidth - cw;
    if (spill > TOL + 1) report('horizontal-overflow', it.el, it.r, { scope: 'element', scroll_width: it.el.scrollWidth, client_width: cw, overflow_px: spill });
  });

  // ---- 2. clipped / truncated text -------------------------------------------------------
  visible.forEach(function (it) {
    var ox = it.cs.overflowX, oy = it.cs.overflowY;
    if (!CLIPPING[ox] && !CLIPPING[oy]) return;
    if (srOnly(it) || !/\S/.test(it.el.textContent || '')) return;
    var el = it.el;
    var cutX = CLIPPING[ox] && el.scrollWidth > el.clientWidth + TOL;
    var cutY = CLIPPING[oy] && el.scrollHeight > el.clientHeight + TOL;
    if (!cutX && !cutY) return;
    if (el.clientWidth < 1 || el.clientHeight < 1) return;  // fully collapsed: reported as `collapsed`
    report('clipped-text', el, it.r, { scroll_width: el.scrollWidth, client_width: el.clientWidth, scroll_height: el.scrollHeight, client_height: el.clientHeight, ellipsis: it.cs.textOverflow === 'ellipsis' });
  });

  // ---- 3. off-screen ---------------------------------------------------------------------
  var offscreen = [];
  visible.forEach(function (it) {
    if (!hasContent(it.el) || srOnly(it) || it.r.width <= 0 || it.r.height <= 0) return;
    var r = it.r;
    var out = r.right <= TOL || r.bottom <= TOL || r.left >= VW - TOL;
    if (!out) return;
    if (offscreen.some(function (o) { return o.contains(it.el); })) return;
    if (clippedByAncestor(it, r.left >= VW - TOL || r.right <= TOL)) return;  // e.g. carousel slides
    offscreen.push(it.el);
    report('offscreen', it.el, r, { side: r.right <= TOL ? 'left' : r.bottom <= TOL ? 'top' : 'right', viewport: [VW, VH] });
  });

  // ---- 4. zero-size / collapsed ----------------------------------------------------------
  var collapsed = [];
  visible.forEach(function (it) {
    var r = it.r;
    if (!(r.width < 1 || r.height < 1)) return;
    if (srOnly(it) || /^inline/.test(it.cs.display) && !it.replaced) return;
    if (collapsed.some(function (c) { return c.contains(it.el); })) return;
    var clips = it.cs.overflowX !== 'visible' || it.cs.overflowY !== 'visible';
    var squashedText = it.ownText && r.width < 1;
    if (!(it.replaced || squashedText || (clips && hasContent(it.el)))) return;
    collapsed.push(it.el);
    report('collapsed', it.el, r, { width: Math.round(r.width * 10) / 10, height: Math.round(r.height * 10) / 10, clips: clips });
  });

  // ---- content leaves used by overlap / cover / occlusion -------------------------------
  var leaves = visible.filter(function (it) {
    return it.content && it.r.width >= 2 && it.r.height >= 2 && !srOnly(it) &&
      !offscreen.some(function (o) { return o.contains(it.el); });
  });

  // ---- 5. overlap between content boxes --------------------------------------------------
  var flowLeaves = leaves.filter(function (it) { return !it.layer; });
  var ink = flowLeaves.map(inkRect);
  for (var a = 0; a < flowLeaves.length; a++) {
    for (var b = a + 1; b < flowLeaves.length; b++) {
      var A = flowLeaves[a], B = flowLeaves[b];
      if (related(A.el, B.el)) continue;
      var x = inter(ink[a], ink[b]);
      if (!x) continue;
      report('overlap', A.el, A.r, { with: selector(B.el), area_px: Math.round(x.width * x.height), box: rect(x) }, B.el);
    }
  }

  // ---- hit testing helper ----------------------------------------------------------------
  var canHit = typeof document.elementFromPoint === 'function';
  function hit(x, y) {
    if (x < 0 || y < 0 || x >= VW || y >= VH) return undefined;
    return document.elementFromPoint(x, y);
  }

  // ---- 6. content covered by fixed/sticky layers ----------------------------------------
  var layers = visible.filter(function (it) { return (it.pos === 'fixed' || it.pos === 'sticky') && it.r.width > 0 && it.r.height > 0; });
  layers.forEach(function (L) {
    flowLeaves.forEach(function (C) {
      if (related(L.el, C.el)) return;
      var x = inter(L.r, C.r);
      if (!x) return;
      if (canHit) {
        var h = hit(x.left + x.width / 2, x.top + x.height / 2);
        if (h === undefined || !h || !contains(L.el, h)) return;
      }
      report('covered-by-fixed', C.el, C.r, { layer: selector(L.el), position: L.pos, area_px: Math.round(x.width * x.height) }, L.el);
    });
  });

  // ---- 7. occluded by a later-painted / higher z-index box ------------------------------
  // All content leaves, including ones inside fixed/sticky layers (a dialog under its own
  // backdrop). A flow leaf hit by a fixed/sticky layer is left to covered-by-fixed.
  if (canHit) {
    leaves.forEach(function (C) {
      var r = C.r;
      var pts = [[0.5, 0.5], [0.25, 0.25], [0.75, 0.25], [0.25, 0.75], [0.75, 0.75]];
      var covered = 0, tested = 0, by = null;
      pts.forEach(function (p) {
        var h = hit(r.left + r.width * p[0], r.top + r.height * p[1]);
        if (h === undefined) return;  // outside the viewport: no answer
        tested++;
        if (!h || contains(C.el, h) || h.contains(C.el)) return;
        var hi = info.get(h);
        if (hi && hi.layer && (!C.layer || hi.layer === C.layer)) return;
        covered++;
        by = by || h;
      });
      if (tested >= 3 && covered * 2 > tested) report('occluded', C.el, r, { covered_points: covered, tested_points: tested, by: selector(by) }, by);
    });
  }

  // ---- 8. navigation wrapping ------------------------------------------------------------
  visible.forEach(function (it) {
    if (!(it.tag === 'NAV' || it.el.getAttribute('role') === 'navigation')) return;
    var items = Array.prototype.filter.call(it.el.querySelectorAll('a,button'), function (e) {
      var ii = info.get(e); return ii && !ii.invisible && ii.r.width > 0 && ii.r.height > 0;
    }).map(function (e) { return info.get(e); });
    if (items.length < 2) return;
    var rows = rowsOf(items);
    if (rows.length > 1) report('nav-wrap', it.el, it.r, { rows: rows.length, items: items.length });
    items.forEach(function (ii) {
      var lh = parseFloat(ii.cs.lineHeight);
      if (!(lh > 0)) lh = parseFloat(ii.cs.fontSize) * 1.2;
      var pad = parseFloat(ii.cs.paddingTop) + parseFloat(ii.cs.paddingBottom) + parseFloat(ii.cs.borderTopWidth) + parseFloat(ii.cs.borderBottomWidth);
      if (ii.r.height - pad > lh * 1.6) report('nav-wrap', ii.el, ii.r, { text_lines: Math.round((ii.r.height - pad) / lh * 10) / 10 }, it.el);
    });
  });
  function rowsOf(items) {
    var sorted = items.slice().sort(function (p, q) { return p.r.top - q.r.top; });
    var rows = [];
    sorted.forEach(function (ii) {
      var row = rows.find(function (rw) {
        var ov = Math.min(rw.bottom, ii.r.bottom) - Math.max(rw.top, ii.r.top);
        return ov > Math.min(rw.bottom - rw.top, ii.r.height) * 0.5;
      });
      if (row) { row.items.push(ii); row.top = Math.min(row.top, ii.r.top); row.bottom = Math.max(row.bottom, ii.r.bottom); }
      else rows.push({ top: ii.r.top, bottom: ii.r.bottom, items: [ii] });
    });
    return rows;
  }

  // ---- 9. grid / flex misalignment -------------------------------------------------------
  visible.forEach(function (it) {
    var d = it.cs.display;
    var isGrid = /grid/.test(d), isFlexRow = /flex/.test(d) && /^row/.test(it.cs.flexDirection);
    if (!isGrid && !isFlexRow) return;
    var kids = [];
    for (var c = it.el.firstElementChild; c; c = c.nextElementSibling) {
      var ki = info.get(c);
      if (ki && !ki.invisible && ki.cs.display !== 'contents' && ki.pos !== 'absolute' && ki.pos !== 'fixed' && ki.r.width > 0 && ki.r.height > 0) kids.push(ki);
    }
    if (kids.length < 2) return;
    var rows = rowsOf(kids);
    rows.forEach(function (row) {
      if (row.items.length < 2) return;
      var groups = { start: [], center: [], end: [] };
      row.items.forEach(function (ki) {
        var a = ki.cs.alignSelf;
        if (a === 'auto' || a === 'normal') a = it.cs.alignItems;
        if (/center/.test(a)) groups.center.push(ki);
        else if (/end/.test(a)) groups.end.push(ki);
        else if (/baseline/.test(a)) return;
        else groups.start.push(ki);
      });
      [['start', function (r) { return r.top; }], ['center', function (r) { return (r.top + r.bottom) / 2; }], ['end', function (r) { return r.bottom; }]].forEach(function (g) {
        var items = groups[g[0]];
        if (items.length < 2) return;
        var vals = items.map(function (ki) { return g[1](ki.r); }).sort(function (p, q) { return p - q; });
        var median = vals[Math.floor(vals.length / 2)];
        items.forEach(function (ki) {
          var off = g[1](ki.r) - median;
          if (Math.abs(off) > ALIGN_TOL) report('misaligned', ki.el, ki.r, { axis: 'vertical', align: g[0], offset_px: Math.round(off * 10) / 10, container: selector(it.el) }, it.el);
        });
      });
    });
    if (isGrid && kids.length > 2) {
      // Every item should start on a column line. Lines come from items of the most common
      // width (a stray margin or offset shrinks/moves the odd item, not its neighbours).
      var counts = {};
      kids.forEach(function (ki) { var k = Math.round(ki.r.width); counts[k] = (counts[k] || 0) + 1; });
      var modal = +Object.keys(counts).sort(function (p, q) { return counts[q] - counts[p]; })[0];
      var lines = kids.filter(function (ki) { return Math.abs(ki.r.width - modal) <= ALIGN_TOL; }).map(function (ki) { return ki.r.left; });
      if (lines.length < 2) return;
      kids.forEach(function (ki) {
        var dmin = Math.min.apply(null, lines.map(function (x) { return Math.abs(ki.r.left - x); }));
        if (dmin > ALIGN_TOL) report('misaligned', ki.el, ki.r, { axis: 'horizontal', offset_px: Math.round(dmin * 10) / 10, container: selector(it.el) }, it.el);
      });
    }
  });

  // ---- 10. image aspect ratio --------------------------------------------------------------
  visible.forEach(function (it) {
    if (it.tag !== 'IMG' || !it.el.complete || !it.el.naturalWidth || !it.el.naturalHeight) return;
    if (it.r.width < 2 || it.r.height < 2) return;
    var fit = it.cs.objectFit;
    if (fit && fit !== 'fill') return;
    var natural = it.el.naturalWidth / it.el.naturalHeight;
    var shown = it.r.width / it.r.height;
    var dev = shown / natural - 1;
    if (Math.abs(dev) > ASPECT_TOL) report('aspect-ratio', it.el, it.r, { natural: Math.round(natural * 1000) / 1000, rendered: Math.round(shown * 1000) / 1000, deviation: Math.round(dev * 1000) / 1000 });
  });

  // ---- probes requested by the harness (for localisation) -------------------------------
  var probes = {};
  (OPTS.probe || []).forEach(function (sel) {
    var el = document.querySelector(sel);
    probes[sel] = el ? rect(el.getBoundingClientRect()) : null;
  });

  return JSON.stringify({
    meta: { viewport: [VW, VH], doc_scroll_width: docW, doc_scroll_height: root.scrollHeight, elements: list.length, hit_test: canHit, ms: Date.now() - t0 },
    findings: findings, probes: probes,
  });
})(__RS_OPTS__)
