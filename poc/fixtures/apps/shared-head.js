// Vite plugin: inject the shared probe + stylesheets as plain tags so the bundler
// leaves them alone; the fixture server serves /shared and /fonts at runtime.
export function sharedHead() {
  return {
    name: 'p0-shared-head',
    transformIndexHtml() {
      return [
        { tag: 'script', attrs: { src: '/shared/p0-probe.js' }, injectTo: 'head-prepend' },
        { tag: 'link', attrs: { rel: 'stylesheet', href: '/shared/fonts.css' }, injectTo: 'head' },
        { tag: 'link', attrs: { rel: 'stylesheet', href: '/shared/site.css' }, injectTo: 'head' },
      ];
    },
  };
}
