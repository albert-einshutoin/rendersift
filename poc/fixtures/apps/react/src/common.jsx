import { useEffect, useState } from 'react';
import './app.css';

export function Shell({ active, children }) {
  return (
    <>
      <header className="site">
        <span className="brand">Fieldnotes</span>
        <nav aria-label="Main">
          {['Overview', 'Signup', 'Workspace', 'Catalog'].map((n) => (
            <a key={n} href="#" aria-current={n === active ? 'page' : undefined}>{n}</a>
          ))}
        </nav>
      </header>
      <main>{children}</main>
    </>
  );
}

// Fetch JSON from the fixture server's /api (served with a fixed delay).
export function useApi(path) {
  const [state, setState] = useState({ data: null, error: null });
  useEffect(() => {
    let live = true;
    fetch(path)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${path}: HTTP ${r.status}`))))
      .then((data) => live && setState({ data, error: null }))
      .catch((error) => live && setState({ data: null, error: String(error) }));
    return () => { live = false; };
  }, [path]);
  return state;
}

// Signal "app finished" once `done` becomes true (after React has committed).
export function useMarkReady(done) {
  useEffect(() => {
    if (done) window.__p0WhenLoaded().then(window.__p0MarkReady);
  }, [done]);
}
