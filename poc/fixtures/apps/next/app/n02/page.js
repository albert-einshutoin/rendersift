import { Suspense } from 'react';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import Ready from './Ready';

export const dynamic = 'force-dynamic';
const STREAM_DELAY_MS = 150;

// Streams: the shell flushes first, the incident list arrives after a fixed delay.
async function Incidents() {
  const [raw] = await Promise.all([
    readFile(join(process.cwd(), 'incidents.json'), 'utf8'),
    new Promise((r) => setTimeout(r, STREAM_DELAY_MS)),
  ]);
  const { incidents } = JSON.parse(raw);
  return (
    <section>
      {incidents.map((i) => (
        <div className="inc" key={i.id}>
          <div><span className={`sev sev-${i.sev}`}>SEV-{i.sev}</span><br /><small className="muted">{i.started}</small></div>
          <div><strong>{i.title}</strong><p>{i.summary}</p></div>
        </div>
      ))}
      <Ready />
    </section>
  );
}

export default function Page() {
  return (
    <>
      <h1>Incident history</h1>
      <p className="muted">Streaming SSR with a Suspense boundary.</p>
      <Suspense fallback={<div className="fallback" aria-busy="true" />}>
        <Incidents />
      </Suspense>
    </>
  );
}
