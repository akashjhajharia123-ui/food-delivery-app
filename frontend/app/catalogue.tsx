'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, Search, ShoppingBag, Utensils, X } from 'lucide-react';
import { Brand } from './brand';
import { catalogue, type Dish, type User } from './lib/api';
import './catalogue.css';

const money = (paise: number) => '₹' + (paise / 100).toLocaleString('en-IN');
const types = { veg: 'Veg', non_veg: 'Non-veg', egg: 'Egg' };
const icons: Record<string, string> = { Pizza: '🍕', Burger: '🍔', Biryani: '🍛', Noodles: '🍜', Dosa: '🥞', Desserts: '🍨' };

export function Catalogue({ user, note, exit }: { user: User | null; note?: string; exit: () => void }) {
  const [categories, setCategories] = useState<{_id:string;name:string}[]>([]);
  const [menu, setMenu] = useState<Dish[]>([]);
  const [results, setResults] = useState<Dish[]>([]);
  const [category, setCategory] = useState('');
  const [query, setQuery] = useState('');
  const [veg, setVeg] = useState(false);
  const [sort, setSort] = useState('default');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [cartError, setCartError] = useState('');
  const [items, setItems] = useState<{menu_item_id:string;qty:number}[]>([]);
  const [busy, setBusy] = useState(true);
  const dialog = useRef<HTMLDialogElement>(null);
  const [retry, setRetry] = useState(0);
  const q = query.trim();
  useEffect(() => {
    let active = true;
    catalogue.home().then(res => {
      if (!active) return;
      if (res.ok) { setCategories(res.data.categories); setMenu(res.data.items); }
      else setError(res.message);
      setLoading(false);
    });
    catalogue.cart().then(res => {
      if (!active) return;
      if (res.ok) setItems(res.data.items);
      else setCartError(res.message);
      setBusy(false);
    });
    return () => { active = false; };
  }, [retry]);
  useEffect(() => {
    let active = true;
    setError('');
    if (q.length < 2) { setLoading(false); return; }
    setLoading(true);
    const timer = setTimeout(async () => {
      const res = await catalogue.search(q);
      if (!active) return;
      if (res.ok) setResults(res.data.items);
      else setError(res.message);
      setLoading(false);
    }, 220);
    return () => { active = false; clearTimeout(timer); };
  }, [q, retry]);

  const shown = (q.length >= 2 ? results : menu).filter(m =>
    (!category || m.category_ids.includes(category)) && (!veg || m.food_type === 'veg')
    && (q.length !== 1 || m.name.toLowerCase().includes(q.toLowerCase())));
  shown.sort((a,b) => Number(b.in_stock)-Number(a.in_stock) ||
    (sort === 'default' ? 0 : (a.price_paise-b.price_paise)*(sort === 'low' ? 1 : -1)));
  const quantity = (id:string) => items.reduce((n,i) => n + (i.menu_item_id === id ? i.qty : 0),0);
  const lines = Array.from(new Set(items.map(i => i.menu_item_id))).map(id =>
    ({id, count:quantity(id), dish:menu.find(m => m._id===id)}));
  const count = lines.reduce((n,l) => n+l.count,0);
  const reset = () => {setCategory('');setVeg(false);setQuery('');setSort('default');};
  async function update(id?:string) {
    setBusy(true); setCartError('');
    if (id) {
      const res = await catalogue.add(id);
      if (res.ok) setItems(res.data.items); else setCartError(res.message);
    } else {
      const res = await catalogue.clear();
      if (res.ok) setItems([]); else setCartError(res.message);
    }
    setBusy(false);
  }
  const greeting = user ? user.name ? 'Hi, '+user.name.split(' ')[0] : 'You’re in!' : 'Browsing as guest';
  return <main className="shop">
    <header><Brand/><div className="shop-actions">
      <button onClick={exit}>{user?'Sign out':'Sign in'}</button>
      <button className="bag" onClick={()=>dialog.current?.showModal()}><ShoppingBag size={17}/>Cart <span aria-live="polite">{count}</span></button>
    </div></header>
    {note && <p role="status" className="notice">{note}</p>}
    <section className="food-hero">
      <h1>{greeting}</h1>
      <p>What are you<br/>craving today?</p>
      <label><Search size={21}/><input type="search" aria-label="Search meals" placeholder="Search pizza, biryani, burgers…" value={query}
        maxLength={100} onChange={e=>{setQuery(e.target.value);setCategory('');}}/></label>
    </section>
    <nav aria-label="Meal categories">
      <button aria-pressed={!category} onClick={reset}><Utensils size={16}/> All meals</button>
      {categories.map(c=><button key={c._id} aria-pressed={category===c._id}
        onClick={()=>{setQuery('');setCategory(category===c._id?'':c._id);}}><span aria-hidden>{icons[c.name]}</span>{c.name}</button>)}
    </nav>
    <div className="shop-tools"><h2>{q ? 'Search results' : categories.find(c=>c._id===category)?.name || 'On the menu'}</h2>
      <button aria-pressed={veg} onClick={()=>setVeg(!veg)}><i className="food-dot veg"/>{veg && <Check size={14}/>}Veg only</button>
      <select aria-label="Sort meals" value={sort} onChange={e=>setSort(e.target.value)}>
        <option value="default">Sort by</option><option value="low">Lowest price</option><option value="high">Highest price</option>
      </select>
    </div>
    {cartError && <p role="alert">{cartError}</p>}
    {error ? <p role="alert">{error} <button className="link" onClick={()=>setRetry(retry+1)}>Try again</button></p>
    : loading ? <p role="status">Loading meals…</p> : !shown.length ?
      <p role="status">No matching meals. <button onClick={reset} className="link">Clear filters</button></p> :
      <div className="shop-grid">{shown.map(m=>{
        const cat = categories.find(c=>m.category_ids.includes(c._id))?.name || '';
        return <article key={m._id}>
          <div className={"dish-art art-"+cat} aria-hidden>{['Pizza','Biryani','Burger'].includes(cat)?null:icons[cat] || (m.name.includes('combo')?'🍕 🍔':'🍽️')}</div>
          <div className="dish-info"><small><i className={'food-dot '+m.food_type}/>{types[m.food_type]}</small>
            <h3>{m.name}</h3><p>{m.restaurant_name}</p></div>
          <footer><strong>{money(m.price_paise)}</strong>
            <button disabled={!m.in_stock || busy} onClick={()=>update(m._id)} aria-label={(m.in_stock?'Add ':'Sold out ')+m.name}>
              {!m.in_stock?'Sold out':quantity(m._id)?'Add + ('+quantity(m._id)+')':'Add +'}</button></footer>
        </article>;
      })}</div>}
    <dialog className="basket" ref={dialog} aria-label="Your cart">
      <div><h2>Your cart</h2><button aria-label="Close cart" onClick={()=>dialog.current?.close()}><X/></button></div>
      {!count && <p>Your cart is empty.</p>}
      {lines.map(l=><div key={l.id}><span>{l.count} × {l.dish?.name || 'Unavailable meal'}</span>
        {l.dish && <strong>{money(l.count*l.dish.price_paise)}</strong>}</div>)}
      {!!count && <>
        {lines.every(l=>l.dish) && <div><strong>Meal subtotal</strong><strong>{money(lines.reduce((n,l)=>n+l.count*l.dish!.price_paise,0))}</strong></div>}
        <button className="link" disabled={busy} onClick={()=>update()}>Clear cart</button></>}
      {cartError && <p role="alert">{cartError}</p>}
      <button className="action primary" onClick={()=>dialog.current?.close()}>Keep browsing <ArrowRight size={17}/></button>
    </dialog>
  </main>;
}
