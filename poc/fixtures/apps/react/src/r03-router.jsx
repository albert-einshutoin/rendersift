import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Shell, useMarkReady } from './common.jsx';

const MEMBERS = [['Aiko Tanaka', 'Owner'], ['Ben Ortiz', 'Admin'], ['Chloé Martin', 'Editor'], ['Dmitri Volkov', 'Viewer'], ['Esi Mensah', 'Editor']];
const routes = {
  '/members': () => <table className="dtable"><tbody>{MEMBERS.map(([n, r]) => <tr key={n}><td>{n}</td><td>{r}</td><td><a href="#">Edit</a></td></tr>)}</tbody></table>,
  '/settings': () => (
    <form className="panel">
      <label className="field"><span>Display name</span><input defaultValue="Rendering Infra" /></label>
      <label className="field"><span>Default viewport</span><select defaultValue="1280x800"><option>1280x800</option><option>390x844</option></select></label>
      <label><input type="checkbox" defaultChecked /> Post diffs to pull requests</label>
    </form>
  ),
  '/billing': () => <p>Team plan · 8 seats · renews 2027-01-01</p>,
};

function useHashRoute(fallback) {
  const read = () => window.location.hash.replace(/^#/, '') || fallback;
  const [path, setPath] = useState(read);
  useEffect(() => {
    const on = () => setPath(read());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return path;
}

function Workspace() {
  const path = useHashRoute('/settings');
  const [confirm, setConfirm] = useState(false);
  // Client-side navigation after mount, then open a dialog: the final screen is route + modal.
  useEffect(() => { window.location.hash = '#/members'; const t = setTimeout(() => setConfirm(true), 120); return () => clearTimeout(t); }, []);
  useMarkReady(confirm && path === '/members');
  const View = routes[path] ?? (() => <p className="err">No route for {path}</p>);
  return (
    <>
      <h1>Workspace</h1>
      <nav className="tabs">{Object.keys(routes).map((r) => <a key={r} href={`#${r}`} className={r === path ? 'on' : ''}>{r.slice(1)}</a>)}</nav>
      <View />
      {confirm && (
        <div className="modal-bg" role="dialog" aria-modal="true" aria-labelledby="dlg-t">
          <div className="modal"><h2 id="dlg-t">Remove Dmitri Volkov?</h2><p>They will lose access to 14 projects immediately.</p>
            <button className="btn ghost">Cancel</button> <button className="btn">Remove</button></div>
        </div>
      )}
    </>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><Shell active="Workspace"><Workspace /></Shell></StrictMode>);
