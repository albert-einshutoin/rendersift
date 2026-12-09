import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Shell, useApi, useMarkReady } from './common.jsx';

function Catalog() {
  const { data, error } = useApi('/api/items');
  const [sort] = useState('price');
  // Ready only after data arrived AND every product image decoded.
  const [loaded, setLoaded] = useState(0);
  const items = data ? [...data.items].sort((a, b) => a[sort] - b[sort]) : [];
  useMarkReady(Boolean(error) || (data !== null && loaded >= items.length));
  if (error) return <p className="err">{error}</p>;
  return (
    <>
      <h1>Catalog</h1>
      {!data ? <div className="cards">{[0, 1, 2, 3].map((k) => <div key={k} className="skeleton" />)}</div> : (
        <div className="cards">{items.map((it) => (
          <article className="card" key={it.id}>
            <img src={it.image} alt="" width="480" height="360" onLoad={() => setLoaded((n) => n + 1)} onError={() => setLoaded((n) => n + 1)} />
            <div><strong>{it.name}</strong><br /><span className="muted">{it.vendor}</span><br /><span className="price">${it.price.toFixed(2)}</span></div>
          </article>
        ))}</div>
      )}
    </>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><Shell active="Catalog"><Catalog /></Shell></StrictMode>);
