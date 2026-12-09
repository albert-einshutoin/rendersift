// Vite plugin: inject the shared probe + stylesheets as plain tags so the bundler
// leaves them alone; the fixture server serves /shared, /fonts and /p0_5 at runtime.
// P0.5 pair pages (p5.html) use the P0.5 theme instead of the P0 site theme.
export function sharedHead() {
  return {
    name: 'p0-shared-head',
    transformIndexHtml(_html, ctx) {
      const isPair = /(^|\/)p5\.html$/.test(ctx.filename || ctx.path || '');
      return [
        { tag: 'script', attrs: { src: '/shared/p0-probe.js' }, injectTo: 'head-prepend' },
        { tag: 'link', attrs: { rel: 'stylesheet', href: '/shared/fonts.css' }, injectTo: 'head' },
        { tag: 'link', attrs: { rel: 'stylesheet', href: isPair ? '/p0_5/p5.css' : '/shared/site.css' }, injectTo: 'head' },
      ];
    },
  };
}
