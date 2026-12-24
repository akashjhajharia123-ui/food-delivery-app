'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, Clock, Heart, MapPin, Minus, Plus, ReceiptText, Search, ShoppingBag, Star, UserRound, Utensils, X } from 'lucide-react';
import { Brand } from './brand';
import { account, catalogue, guestStore, mealPhoto, unitPrice, type Address, type CartLine, type Dish, type Estimate, type User } from './lib/api';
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
  const [cuisines, setCuisines] = useState<{_id:string;name:string}[]>([]);
  const [cuisine, setCuisine] = useState('');
  const [favs, setFavs] = useState<Set<string>>(new Set());
  const [favOnly, setFavOnly] = useState(false);
  const [recent, setRecent] = useState<string[]>([]);
  const [searching, setSearching] = useState(false);
  const [lowCal, setLowCal] = useState(false);
  const [highProtein, setHighProtein] = useState(false);
  const [places, setPlaces] = useState<Address[]>([]);
  const [estimate, setEstimate] = useState<Estimate | null>(null);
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
      if (res.ok) { setCategories(res.data.categories); setCuisines(res.data.cuisines ?? []); setMenu(res.data.items); }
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
  // Remembered choices: on the account when signed in, in this browser for guests.
  useEffect(() => {
    if (user) {
      guestStore.clear();     // guest searches are cleared on sign-in
      account.preferences().then(r => r.ok && setVeg(r.data.veg_mode));
      account.searches().then(r => r.ok && setRecent(r.data));
      account.favourites().then(r => r.ok && setFavs(new Set(r.data.map(d => d._id))));
    } else {
      setVeg(guestStore.get('veg', false));
      setRecent(guestStore.get<string[]>('searches', []));
    }
  }, [user]);
  // Addresses can change at checkout or in Account, so refresh them whenever the menu is shown again.
  useEffect(() => {
    if (!me || view.name !== 'menu') return;
    account.addresses().then(r => r.ok && setPlaces(r.data));
    account.estimate().then(r => r.ok && setEstimate(r.data));
  }, [me, view.name]);
  function toggleVeg() {
    const next = !veg;
    setVeg(next);
    if (me) account.setVegMode(next); else guestStore.set('veg', next);
  }
  function remember(text: string) {
    const clean = text.trim().replace(/\s+/g, ' ');
    if (clean.length < 2) return;
    if (me) { account.saveSearch(clean).then(r => r.ok && setRecent(r.data)); return; }
    const next = [clean, ...recent.filter(r => r.toLowerCase() !== clean.toLowerCase())].slice(0, 5);
    setRecent(next); guestStore.set('searches', next);
  }
  function forgetSearches() {
    setRecent([]);
    if (me) account.clearSearches(); else guestStore.set('searches', []);
  }
  async function toggleFav(id: string) {
    const on = !favs.has(id);
    const res = await account.favourite(id, on);
    if (res.ok) setFavs(new Set(res.data)); else setCartError(res.message);
  }
  async function deliverTo(id: string) {
    const res = await account.makeDefault(id);
    if (!res.ok) return setCartError(res.message);
    setPlaces(res.data);
    const next = await account.estimate();
    if (next.ok) setEstimate(next.data);
  }
  function openMeal(m: Dish) { if (q.length >= 2) remember(q); setOpen(m); }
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
    && (!cuisine || m.cuisine_id === cuisine) && (!favOnly || favs.has(m._id))
    && (!lowCal || (m.nutrition?.calories ?? Infinity) < 500) && (!highProtein || (m.nutrition?.protein_g ?? 0) >= 20)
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
  const reset = () => {setCategory('');setCuisine('');setFavOnly(false);setLowCal(false);setHighProtein(false);setQuery('');setSort('default');};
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
    {me && view.name === 'menu' && <div className="deliver-to">
      <MapPin size={16}/>
      {places.length ? <label>Deliver to <select aria-label="Deliver to" value={places[0]._id} onChange={e=>deliverTo(e.target.value)}>
          {places.map(p=><option key={p._id} value={p._id}>{p.label}: {p.line}</option>)}</select></label>
        : <span>Add a delivery address at checkout</span>}
      {estimate && <span className="eta"><Clock size={14}/>{estimate.eta_min[0]}–{estimate.eta_min[1]} min</span>}
    </div>}
    {view.name === 'checkout' && <Checkout onBack={()=>setView({name:'menu'})}
      onPlaced={id=>{ setItems([]); setView({name:'order', id}); }}/>}
    {view.name === 'orders' && <OrdersList onBack={()=>setView({name:'menu'})} onOpen={id=>setView({name:'order', id})}/>}
    {view.name === 'order' && <OrderDetail key={view.id} id={view.id} onBack={()=>setView({name:'orders'})}
      onReorder={next=>{ setItems(next); setView({name:'menu'}); setTimeout(()=>dialog.current?.showModal(), 50); }}/>}
    {view.name === 'account' && me && <Account user={me} onUser={setMe} onBack={()=>setView({name:'menu'})}
      onOpenOrder={id=>setView({name:'order', id})}/>}
    {view.name === 'menu' && <>
    <section className="food-hero">
      <h1>{greeting}</h1>
      <p>What are you<br/>craving today?</p>
      <form role="search" className="search-box" onSubmit={e=>{e.preventDefault(); remember(query);}}>
        <label><Search size={21}/><input type="search" aria-label="Search meals" placeholder="Search pizza, biryani, burgers…" value={query}
          maxLength={100} onFocus={()=>setSearching(true)} onBlur={()=>setTimeout(()=>setSearching(false),150)}
          onChange={e=>{setQuery(e.target.value);setCategory('');}}/></label>
        {searching && !q && !!recent.length && <div className="recent" aria-label="Recent searches">
          <span>Recent searches <button type="button" className="link" onMouseDown={e=>e.preventDefault()} onClick={forgetSearches}>Clear</button></span>
          {recent.map(r=><button type="button" key={r} onMouseDown={e=>e.preventDefault()} onClick={()=>{setQuery(r);setCategory('');remember(r);}}>
            <Clock size={14}/>{r}</button>)}
        </div>}
      </form>
    </section>
    <nav aria-label="Meal categories">
      <button aria-pressed={!category} onClick={reset}><Utensils size={16}/> All meals</button>
      {categories.map(c=><button key={c._id} aria-pressed={category===c._id}
        onClick={()=>{setQuery('');setCategory(category===c._id?'':c._id);}}><span aria-hidden>{icons[c.name]}</span>{c.name}</button>)}
    </nav>
    <div className="shop-tools"><h2>{q ? 'Search results' : favOnly ? 'Your favourites' : categories.find(c=>c._id===category)?.name || cuisines.find(c=>c._id===cuisine)?.name || 'On the menu'}</h2>
      <button aria-pressed={veg} onClick={toggleVeg}><i className="food-dot veg"/>{veg && <Check size={14}/>}Veg only</button>
      {me && <button aria-pressed={favOnly} onClick={()=>setFavOnly(!favOnly)}><Heart size={14}/>Favourites</button>}
      {menu.some(m=>m.nutrition) && <>
        <button aria-pressed={lowCal} onClick={()=>setLowCal(!lowCal)}>Under 500 kcal</button>
        <button aria-pressed={highProtein} onClick={()=>setHighProtein(!highProtein)}>High protein</button></>}
      {!!cuisines.length && <select aria-label="Cuisine" value={cuisine} onChange={e=>setCuisine(e.target.value)}>
        <option value="">All cuisines</option>{cuisines.map(c=><option key={c._id} value={c._id}>{c.name}</option>)}</select>}
      <select aria-label="Sort meals" value={sort} onChange={e=>setSort(e.target.value)}>
        <option value="default">Sort by</option><option value="low">Lowest price</option><option value="high">Highest price</option>
      </select>
    </div>
    {cartError && <p role="alert">{cartError}</p>}
    {error ? <p role="alert">{error} <button className="link" onClick={()=>setRetry(retry+1)}>Try again</button></p>
    : loading ? <p role="status">Loading meals…</p> : !shown.length ?
      <p role="status">{favOnly && !favs.size ? 'No favourites yet. Tap the heart on a meal to save it.' : 'No matching meals.'} <button onClick={reset} className="link">Clear filters</button></p> :
      <div className="shop-grid">{shown.map(m=>{
        const cat = categories.find(c=>m.category_ids.includes(c._id))?.name || '';
        return <article key={m._id}>
          <div className={"dish-art art-"+cat+(m.in_stock?'':' sold-out')} aria-hidden onClick={()=>openMeal(m)}
            style={mealPhoto(m) ? {backgroundImage:`url("${mealPhoto(m)}")`} : undefined}>
            {mealPhoto(m) || ['Pizza','Biryani','Burger'].includes(cat)?null:icons[cat] || (m.name.includes('combo')?'🍕 🍔':'🍽️')}</div>
          {me && <button className="fav" aria-pressed={favs.has(m._id)} aria-label={(favs.has(m._id)?'Remove from favourites: ':'Save to favourites: ')+m.name}
            onClick={()=>toggleFav(m._id)}><Heart size={17}/></button>}
          <div className="dish-info"><small><i className={'food-dot '+m.food_type}/>{types[m.food_type]}
            {m.bestseller && <em className="best"><Star size={12}/>Bestseller</em>}</small>
            <h3><button className="dish-open" onClick={()=>openMeal(m)}>{m.name}</button></h3><p>{m.restaurant_name}</p></div>
          <footer><span><strong>{money(m.price_paise)}</strong>{customizable(m) && <small>Customisable</small>}</span>
            <button disabled={!m.in_stock || busy} onClick={()=>customizable(m) ? openMeal(m) : (q.length >= 2 && remember(q), update(m._id))} aria-label={(m.in_stock?'Add ':'Sold out ')+m.name}>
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
