import { StrictMode, useMemo } from 'react';
import { createRoot } from 'react-dom/client';
import { Shell, useApi, useMarkReady } from './common.jsx';

function Chart({ series }) {
  const max = Math.max(...series.map((p) => p.v));
  const pts = series.map((p, i) => `${(i / (series.length - 1)) * 600},${200 - (p.v / max) * 180}`).join(' ');
  return (
    <svg className="chart" viewBox="0 0 600 210" preserveAspectRatio="none" role="img" aria-label="Weekly renders">
      {[0, 1, 2, 3].map((k) => <line key={k} x1="0" x2="600" y1={20 + k * 60} y2={20 + k * 60} stroke="#eee3cc" />)}
      <polygon points={`0,200 ${pts} 600,200`} fill="rgba(31,95,180,.12)" />
      <polyline points={pts} fill="none" stroke="#1f5fb4" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function Dashboard() {
  const { data, error } = useApi('/api/metrics');
  useMarkReady(Boolean(data || error));
  const top = useMemo(() => (data ? [...data.projects].sort((a, b) => b.renders - a.renders) : []), [data]);
  if (error) return <p className="err">{error}</p>;
  if (!data) return <p className="muted">Loading metrics…</p>;
  return (
    <>
      <h1>Overview</h1>
      <section className="kpis">
        {data.kpis.map((k) => (
          <div className="kpi" key={k.label}><small>{k.label}</small><b>{k.value}</b>
            <span className={k.delta >= 0 ? 'up' : 'down'}>{k.delta >= 0 ? '▲' : '▼'} {Math.abs(k.delta)}%</span></div>
        ))}
      </section>
      <section className="panel"><h2>Renders per day</h2><Chart series={data.series} /></section>
      <section className="panel"><h2>Top projects</h2>
        <table className="dtable"><thead><tr><th>Project</th><th>Renders</th><th>Diff rate</th><th>Owner</th></tr></thead>
          <tbody>{top.map((p) => <tr key={p.name}><td>{p.name}</td><td>{p.renders.toLocaleString('en-US')}</td><td>{(p.diff * 100).toFixed(1)}%</td><td>{p.owner}</td></tr>)}</tbody>
        </table>
      </section>
    </>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><Shell active="Overview"><Dashboard /></Shell></StrictMode>);
