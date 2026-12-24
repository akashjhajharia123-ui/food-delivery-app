'use client';

import { useState } from 'react';
import { AREAS, type Address, type AddressInput } from '../lib/api';

// Add or edit a delivery address. The area gives the map point used for the delivery fee.
export function AddressForm({ initial, onSave, onCancel, busy }: {
  initial?: Address; busy: boolean; onCancel?: () => void; onSave: (a: AddressInput) => void;
}) {
  const near = initial ? AREAS.reduce((best, a) => Math.hypot(a.lng - initial.location.coordinates[0], a.lat - initial.location.coordinates[1])
    < Math.hypot(best.lng - initial.location.coordinates[0], best.lat - initial.location.coordinates[1]) ? a : best) : AREAS[0];
  const [label, setLabel] = useState(initial?.label ?? 'Home');
  const [area, setArea] = useState(near.name);
  const [line, setLine] = useState(initial?.line ?? '');
  const [landmark, setLandmark] = useState(initial?.landmark ?? '');
  const [makeDefault, setDefault] = useState(!initial);
  const point = AREAS.find(a => a.name === area)!;
  const valid = line.trim().length >= 5;
  return <form className="address-form" onSubmit={e => { e.preventDefault();
    if (valid) onSave({ label, line: line.trim(), landmark: landmark.trim(), latitude: point.lat, longitude: point.lng, make_default: makeDefault }); }}>
    <div className="chips" role="radiogroup" aria-label="Address label">
      {['Home', 'Work', 'Other'].map(l => <button type="button" key={l} role="radio" aria-checked={label === l} onClick={() => setLabel(l)}>{l}</button>)}
    </div>
    <label>Area<select value={area} onChange={e => setArea(e.target.value)}>
      {AREAS.map(a => <option key={a.name}>{a.name}</option>)}</select></label>
    <label>House, building and street<input value={line} maxLength={200} required minLength={5}
      placeholder="Flat 12, Lake Homes, Powai" onChange={e => setLine(e.target.value)}/></label>
    <label>Landmark <span>Optional</span><input value={landmark} maxLength={100} placeholder="Near the lake" onChange={e => setLandmark(e.target.value)}/></label>
    <label className="tick"><input type="checkbox" checked={makeDefault} onChange={e => setDefault(e.target.checked)}/>Use as my default address</label>
    <div className="row-end">
      {onCancel && <button type="button" className="link" onClick={onCancel}>Cancel</button>}
      <button className="primary-btn" disabled={!valid || busy}>Save address</button>
    </div>
  </form>;
}
