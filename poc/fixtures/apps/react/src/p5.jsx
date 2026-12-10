// P0.5 pair fixtures (React). ?case=<id>&v=before|after picks the page and its variant.
import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './p5.css';

const params = new URLSearchParams(location.search);
const CASE = params.get('case') || '';
const AFTER = params.get('v') === 'after';
document.documentElement.classList.add(AFTER ? 'after' : 'before', `case-${CASE}`);

// Same contract as common.jsx (not imported: it pulls in the P0 app stylesheet).
function useApi(path) {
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

function useMarkReady(done) {
  useEffect(() => {
    if (done) window.__p0WhenLoaded().then(window.__p0MarkReady);
  }, [done]);
}

function Header({ notice }) {
  return (
    <header className="app">
      <span className="brand">Ledgerly</span>
      <nav aria-label="Main">{['Invoices', 'Clients', 'Catalog', 'Settings'].map((n) => (
        <a key={n} href="#" aria-current={n === 'Catalog' ? 'page' : undefined}>{n}</a>
      ))}</nav>
      {notice && <p className="notice">Scheduled maintenance on Sunday 02:00 to 03:00 UTC. Payments are not affected.</p>}
    </header>
  );
}

// Ready once the API answered and every <img> rendered by the page has settled.
function useItems(imageCount) {
  const { data, error } = useApi('/api/items');
  const [loaded, setLoaded] = useState(0);
  const items = data ? data.items : [];
  const wanted = imageCount(items);
  useMarkReady(Boolean(error) || (data !== null && loaded >= wanted));
  const onImg = () => setLoaded((n) => n + 1);
  return { items, error, ready: data !== null, onImg };
}

function ItemsTable({ rows }) {
  const { items, error, ready } = useItems(() => 0);
  if (error) return <p className="err">{error}</p>;
  return (
    <>
      <h1>Price list</h1>
      <section id="items-card" className="card">
        <table id="items-table" className="items">
          <thead><tr><th>Item</th><th>Description</th><th>Price</th></tr></thead>
          <tbody>{ready && items.slice(0, rows).map((it) => (
            <tr key={it.id}><td>{it.name}</td><td className="desc">{`${it.name} from ${it.vendor}, ships in 2 to 3 days with tracked, insured delivery; gift wrapping is available at checkout`}</td><td>${it.price.toFixed(2)}</td></tr>
          ))}</tbody>
        </table>
      </section>
    </>
  );
}

function Catalog() {
  const { items, error, ready, onImg } = useItems((xs) => Math.min(xs.length, 6));
  if (error) return <p className="err">{error}</p>;
  return (
    <>
      <h1 id="intro">Catalog</h1>
      <div className="grid cat">{ready && items.slice(0, 6).map((it, i) => (
        <article className="card prod" id={`card-${i + 1}`} key={it.id}>
          <img src={it.image} alt="" width="480" height="360" onLoad={onImg} onError={onImg} />
          <h2>{it.name}</h2>
          <p className="muted">{it.vendor}</p>
          <p className="buy-row"><strong>${it.price.toFixed(2)}</strong><button id={i === 0 ? 'buy-btn' : undefined} className="btn buy">Add to cart</button></p>
        </article>
      ))}</div>
    </>
  );
}

const PAGES = {
  'b02-table-overflow': () => <ItemsTable rows={5} />,
  'b08-button-clipped': () => <Catalog />,
  'b12-header-grows': () => <Catalog />,
  'b18-grid-shift': () => <Catalog />,
  'c07-added-row': () => <ItemsTable rows={AFTER ? 6 : 5} />,
  'c08-theme-color': () => <Catalog />,
};

function App() {
  const Page = PAGES[CASE];
  return (
    <>
      <Header notice={CASE === 'b12-header-grows' && AFTER} />
      <main>{Page ? <Page /> : <p className="err">unknown case {CASE}</p>}</main>
    </>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>);
