// Runs rs-detect.js against a tiny fake DOM so detector rules can be unit-tested without an engine.
// Usage: node fake_dom.js <detector.js> <spec.json>, where detector.js is the injected script (p0_5.detect_js);
// prints the detector's JSON output.
// Spec: {viewport: [w, h], elements: [{tag, id, text, rect: [x, y, w, h], client: [w, h], scroll: [w, h], style: {}}]}
// Every element is a direct child of <body>; elementFromPoint returns the last element under the point.
'use strict';
const fs = require('fs');
const [detectPath, specPath] = process.argv.slice(2);
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const STYLE = {
  display: 'block', opacity: '1', visibility: 'visible', position: 'static', overflowX: 'visible', overflowY: 'visible',
  alignItems: 'normal', alignSelf: 'auto', flexDirection: 'row', fontSize: '16px', lineHeight: '24px', objectFit: 'fill',
  paddingTop: '0px', paddingBottom: '0px', borderTopWidth: '0px', borderBottomWidth: '0px', textOverflow: 'clip',
};
const body = { tagName: 'BODY', nodeType: 1, parentElement: null };
const els = spec.elements.map((s) => {
  const [x, y, w, h] = s.rect;
  const text = s.text ? { nodeType: 3, nodeValue: s.text, nextSibling: null } : null;
  return {
    tagName: s.tag.toUpperCase(), id: s.id || '', nodeType: 1, parentElement: body, firstChild: text,
    firstElementChild: null, textContent: s.text || '', style: { ...STYLE, ...(s.style || {}) },
    clientWidth: (s.client || [w, h])[0], clientHeight: (s.client || [w, h])[1],
    scrollWidth: (s.scroll || s.client || [w, h])[0], scrollHeight: (s.scroll || s.client || [w, h])[1],
    getBoundingClientRect: () => ({ left: x, top: y, right: x + w, bottom: y + h, width: w, height: h, x, y }),
    getAttribute: () => null, querySelector: () => null, querySelectorAll: () => [],
    contains(o) { return o === this; },
  };
});
els.forEach((e, i) => { e.previousElementSibling = els[i - 1] || null; e.nextElementSibling = els[i + 1] || null; });
body.contains = (o) => o === body || els.includes(o);
body.querySelectorAll = () => els;
const [VW, VH] = spec.viewport;
global.window = { innerWidth: VW, innerHeight: VH };
global.innerWidth = VW; global.innerHeight = VH;
global.getComputedStyle = (el) => el.style;
const root = { scrollWidth: VW, scrollHeight: VH, clientWidth: VW, clientHeight: VH };
global.document = {
  body, documentElement: root, scrollingElement: root,
  elementFromPoint(px, py) {
    const hit = els.filter((e) => { const r = e.getBoundingClientRect(); return px >= r.left && px < r.right && py >= r.top && py < r.bottom; });
    return hit.length ? hit[hit.length - 1] : body;
  },
};
process.stdout.write((0, eval)(fs.readFileSync(detectPath, 'utf8')));
