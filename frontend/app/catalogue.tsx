'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, Minus, Plus, ReceiptText, Search, ShoppingBag, UserRound, Utensils, X } from 'lucide-react';
import { Brand } from './brand';
import { catalogue, unitPrice, type CartLine, type Dish, type User } from './lib/api';
import { MealSheet } from './meal-sheet';
import { Checkout } from './customer/checkout';
import { OrderDetail, OrdersList } from './customer/orders';
import { Account } from './customer/account';

type View = { name: 'menu' } | { name: 'checkout' } | { name: 'orders' } | { name: 'order'; id: string } | { name: 'account' };
import './catalogue.css';
import './customer/customer.css';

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
  const [items, setItems] = useState<CartLine[]>([]);
  const [open, setOpen] = useState<Dish | null>(null);
  const [view, setViewState] = useState<View>({ name: 'menu' });
  const [me, setMe] = useState(user);
  const setView = (next: View) => { setViewState(next); window.scrollTo(0, 0); };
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
  // Each customized meal is its own cart line, e.g. a Large pizza and a Regular pizza.
  const lines = items.map((line,key) => ({key, line, dish:menu.find(m => m._id===line.menu_item_id)}));
  const count = items.reduce((n,i) => n+i.qty,0);
  const lineTotal = (l:typeof lines[number]) => l.line.qty*unitPrice(l.dish!, l.line.choices, l.line.add_ons);
  const extras = (l:CartLine) => [...Object.values(l.choices ?? {}), ...(l.add_ons ?? [])].join(', ');
  const artOf = (m:Dish) => 'art-'+(categories.find(c=>m.category_ids.includes(c._id))?.name || '');
  const customizable = (m:Dish) => !!(m.option_groups?.length || m.add_ons?.length);
  async function editLine(index:number, qty:number) {
    setBusy(true); setCartError('');
    const res = await catalogue.edit(index, items[index].menu_item_id, qty);
    if (res.ok) setItems(res.data.items); else setCartError(res.message);
    setBusy(false);
  }
  async function addLine(line:CartLine) {
    const res = await catalogue.add(line);
    if (!res.ok) return res.message;
    setItems(res.data.items);
    return null;
  }
  const reset = () => {setCategory('');setVeg(false);setQuery('');setSort('default');};
  async function update(id?:string) {
    setBusy(true); setCartError('');
    if (id) {
      const res = await catalogue.add({menu_item_id:id, qty:1});
      if (res.ok) setItems(res.data.items); else setCartError(res.message);
    } else {
      const res = await catalogue.clear();
      if (res.ok) setItems([]); else setCartError(res.message);
    }
    setBusy(false);
  }
  const greeting = me ? me.name ? 'Hi, '+me.name.split(' ')[0] : 'You’re in!' : 'Browsing as guest';
  return <main className="shop">
    <header><Brand/><div className="shop-actions">
      {me && <button aria-label="Orders" onClick={()=>setView({name:'orders'})}><ReceiptText size={16}/><span className="hide-sm">Orders</span></button>}
      {me && <button aria-label="Account" onClick={()=>setView({name:'account'})}><UserRound size={16}/><span className="hide-sm">Account</span></button>}
      <button onClick={exit}>{me?'Sign out':'Sign in'}</button>
      <button className="bag" onClick={()=>dialog.current?.showModal()}><ShoppingBag size={17}/>Cart <span aria-live="polite">{count}</span></button>
    </div></header>
    {note && view.name === 'menu' && <p role="status" className="notice">{note}</p>}
    {view.name === 'checkout' && <Checkout onBack={()=>setView({name:'menu'})}
      onPlaced={id=>{ setItems([]); setView({name:'order', id}); }}/>}
    {view.name === 'orders' && <OrdersList onBack={()=>setView({name:'menu'})} onOpen={id=>setView({name:'order', id})}/>}
    {view.name === 'order' && <OrderDetail key={view.id} id={view.id} onBack={()=>setView({name:'orders'})}/>}
    {view.name === 'account' && me && <Account user={me} onUser={setMe} onBack={()=>setView({name:'menu'})}
      onOpenOrder={id=>setView({name:'order', id})}/>}
    {view.name === 'menu' && <>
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
          <div className={"dish-art art-"+cat+(m.in_stock?'':' sold-out')} aria-hidden onClick={()=>setOpen(m)}>{['Pizza','Biryani','Burger'].includes(cat)?null:icons[cat] || (m.name.includes('combo')?'🍕 🍔':'🍽️')}</div>
          <div className="dish-info"><small><i className={'food-dot '+m.food_type}/>{types[m.food_type]}</small>
            <h3><button className="dish-open" onClick={()=>setOpen(m)}>{m.name}</button></h3><p>{m.restaurant_name}</p></div>
          <footer><span><strong>{money(m.price_paise)}</strong>{customizable(m) && <small>Customisable</small>}</span>
            <button disabled={!m.in_stock || busy} onClick={()=>customizable(m) ? setOpen(m) : update(m._id)} aria-label={(m.in_stock?'Add ':'Sold out ')+m.name}>
              {!m.in_stock?'Sold out':quantity(m._id)?'Add + ('+quantity(m._id)+')':'Add +'}</button></footer>
        </article>;
      })}</div>}
    </>}
    <dialog className="basket" ref={dialog} aria-label="Your cart">
      <div><h2>Your cart</h2><button aria-label="Close cart" onClick={()=>dialog.current?.close()}><X/></button></div>
      {!count && <p>Your cart is empty.</p>}
      {lines.map(l=><div key={l.key}><span>{l.line.qty} × {l.dish?.name || 'Unavailable meal'}
          {extras(l.line) && <small>{extras(l.line)}</small>}{l.line.note && <small>“{l.line.note}”</small>}</span>
        <span className="line-end"><span className="qty" role="group" aria-label={'Quantity of '+(l.dish?.name || 'meal')}>
          <button aria-label={l.line.qty>1?'One less':'Remove'} disabled={busy} onClick={()=>editLine(l.key,l.line.qty-1)}><Minus size={14}/></button>
          <span>{l.line.qty}</span>
          <button aria-label="One more" disabled={busy || l.line.qty>=50} onClick={()=>editLine(l.key,l.line.qty+1)}><Plus size={14}/></button>
        </span>{l.dish && <strong>{money(lineTotal(l))}</strong>}</span></div>)}
      {!!count && <>
        {lines.every(l=>l.dish) && <div><strong>Meal subtotal</strong><strong>{money(lines.reduce((n,l)=>n+lineTotal(l),0))}</strong></div>}
        <button className="link" disabled={busy} onClick={()=>update()}>Clear cart</button></>}
      {cartError && <p role="alert">{cartError}</p>}
      {!!count && (me ? <button className="action primary" disabled={busy || lines.some(l=>!l.dish)}
          onClick={()=>{dialog.current?.close(); setView({name:'checkout'});}}>Checkout <ArrowRight size={17}/></button>
        : <><p className="muted">Sign in to place your order. Your cart comes with you.</p>
          <button className="action primary" onClick={()=>{dialog.current?.close(); exit();}}>Sign in to order <ArrowRight size={17}/></button></>)}
      <button className={count ? 'link keep' : 'action primary'} onClick={()=>dialog.current?.close()}>Keep browsing{!count && <ArrowRight size={17}/>}</button>
    </dialog>
    {open && <MealSheet key={open._id} dish={open} art={artOf(open)} onClose={()=>setOpen(null)} onAdd={addLine}/>}
  </main>;
}
