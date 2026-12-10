import Filter from './Filter';

export const dynamic = 'force-dynamic';

const RELEASES = [
  { version: '2.4.0', date: '2026-11-28', breaking: true, notes: ['Viewport presets moved to config file', 'Removed --legacy-wait flag', 'Faster PNG encoding'] },
  { version: '2.3.2', date: '2026-11-14', breaking: false, notes: ['Fix diff threshold rounding', 'Docs: CI recipes'] },
  { version: '2.3.0', date: '2026-10-30', breaking: false, notes: ['Overflow detector', 'MCP tool: capture_many'] },
  { version: '2.0.0', date: '2026-09-02', breaking: true, notes: ['New result schema', 'Node 20 required', 'Dropped Windows 7 support'] },
];

export default function Page() {
  return (
    <>
      <h1>Release notes</h1>
      <p className="muted">Server-rendered per request, then hydrated.</p>
      <Filter releases={RELEASES} />
    </>
  );
}
