'use client';

import { useEffect, useRef, useState } from 'react';
import { Minus, Plus, X } from 'lucide-react';
import { catalogue, unitPrice, type CartLine, type Dish } from './lib/api';

const money = (paise: number) => '₹' + (paise / 100).toLocaleString('en-IN');
const types = { veg: 'Veg', non_veg: 'Non-veg', egg: 'Egg' };

// Meal details slide up over the menu so the customer never loses their place.
export function MealSheet({ dish, art, onClose, onAdd }: {
  dish: Dish; art: string; onClose: () => void; onAdd: (line: CartLine) => Promise<string | null>;
}) {
  const sheet = useRef<HTMLDialogElement>(null);
  const [meal, setMeal] = useState<Dish>(dish);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [addOns, setAddOns] = useState<string[]>([]);
  const [note, setNote] = useState('');
  const [qty, setQty] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const touchStart = useRef(0);

  useEffect(() => {
    sheet.current?.showModal();
    let active = true;
    catalogue.meal(dish._id).then(res => { if (active && res.ok) setMeal(res.data); });
    return () => { active = false; };
  }, [dish._id]);

  const groups = meal.option_groups ?? [];
  const missing = groups.find(g => g.required && !choices[g.name]);
  const total = unitPrice(meal, choices, addOns) * qty;
  const toggle = (name: string) => setAddOns(addOns.includes(name) ? addOns.filter(a => a !== name) : [...addOns, name]);

  async function add() {
    setBusy(true); setError('');
    const problem = await onAdd({ menu_item_id: meal._id, qty, choices, add_ons: addOns, note: note.trim() });
    setBusy(false);
    if (problem) setError(problem); else sheet.current?.close();
  }

  return <dialog className="meal-sheet" ref={sheet} aria-label={meal.name} onClose={onClose}
    onClick={e => { if (e.target === sheet.current) sheet.current?.close(); }}>
    <div className="sheet-handle" aria-hidden onTouchStart={e => { touchStart.current = e.touches[0].clientY; }}
      onTouchEnd={e => { if (e.changedTouches[0].clientY - touchStart.current > 80) sheet.current?.close(); }}/>
    <button className="sheet-close" aria-label="Close meal details" onClick={() => sheet.current?.close()}><X size={20}/></button>
    <div className={'dish-art sheet-art ' + art + (meal.in_stock ? '' : ' sold-out')} aria-hidden/>
    <div className="sheet-body">
      <small><i className={'food-dot ' + meal.food_type}/>{types[meal.food_type]}</small>
      <h3>{meal.name}</h3>
      <p className="sheet-meta">{meal.restaurant_name} · {money(meal.price_paise)}</p>
      {meal.description && <p>{meal.description}</p>}
      {meal.nutrition && <p className="nutrition">About {meal.nutrition.calories} kcal · {meal.nutrition.protein_g} g protein (regular serving)</p>}
      {!!meal.combo_meals?.length && <p><strong>Includes:</strong> {meal.combo_meals.map(m => m.name).join(' + ')}</p>}
      {!meal.in_stock && <p role="status" className="sheet-sold">Sold out right now. Check back later.</p>}

      {groups.map(g => <fieldset key={g.name} disabled={!meal.in_stock}>
        <legend>{g.name} <span>{g.required ? 'Required' : 'Optional'}</span></legend>
        {!g.required && <label><input type="radio" name={g.name} checked={!choices[g.name]}
          onChange={() => { const next = { ...choices }; delete next[g.name]; setChoices(next); }}/>None</label>}
        {g.choices.map(c => <label key={c.name}>
          <input type="radio" name={g.name} checked={choices[g.name] === c.name}
            onChange={() => setChoices({ ...choices, [g.name]: c.name })}/>
          {c.name}{c.extra_paise > 0 && <em>+{money(c.extra_paise)}</em>}
        </label>)}
      </fieldset>)}

      {!!meal.add_ons?.length && <fieldset disabled={!meal.in_stock}>
        <legend>Add-ons <span>Optional</span></legend>
        {meal.add_ons.map(a => <label key={a.name}>
          <input type="checkbox" checked={addOns.includes(a.name)} onChange={() => toggle(a.name)}/>
          {a.name}<em>+{money(a.extra_paise)}</em>
        </label>)}
      </fieldset>}

      {meal.in_stock && <label className="sheet-note"><span>Cooking instructions <span>Optional</span></span>
        <textarea value={note} maxLength={200} rows={2} placeholder="e.g. less spicy, no onion"
          onChange={e => setNote(e.target.value)}/></label>}
      {error && <p role="alert">{error}</p>}
    </div>
    <div className="sheet-bar">
      <div className="qty" role="group" aria-label="Quantity">
        <button aria-label="One less" disabled={qty <= 1 || !meal.in_stock} onClick={() => setQty(qty - 1)}><Minus size={16}/></button>
        <span aria-live="polite">{qty}</span>
        <button aria-label="One more" disabled={qty >= 50 || !meal.in_stock} onClick={() => setQty(qty + 1)}><Plus size={16}/></button>
      </div>
      <button className="sheet-add" disabled={!meal.in_stock || !!missing || busy} onClick={add}>
        {!meal.in_stock ? 'Sold out' : missing ? 'Choose ' + missing.name : 'Add to cart · ' + money(total)}
      </button>
    </div>
  </dialog>;
}
