'use client';
import { useEffect, useState } from 'react';

// Client island: SSR shows "all"; after hydration it switches to "breaking" and marks ready.
export default function Filter({ releases }) {
  const [hydrated, setHydrated] = useState(false);
  const [mode, setMode] = useState('all');
  useEffect(() => { setHydrated(true); setMode('breaking'); }, []);
  useEffect(() => { if (hydrated) window.__p0WhenLoaded().then(window.__p0MarkReady); }, [hydrated]);
  const shown = releases.filter((r) => mode === 'all' || r.breaking);
  return (
    <>
      <div className="seg" role="group" aria-label="Filter">
        {['all', 'breaking'].map((m) => <button key={m} className={m === mode ? 'on' : ''} onClick={() => setMode(m)}>{m}</button>)}
      </div> <span className={`hydr${hydrated ? ' yes' : ''}`}>{hydrated ? 'interactive' : 'server HTML'}</span>
      {shown.map((r) => (
        <article className="release" key={r.version}>
          <h2>v{r.version} {r.breaking && <span className="tag">breaking</span>}</h2>
          <p className="muted">{r.date}</p>
          <ul>{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </article>
      ))}
    </>
  );
}
