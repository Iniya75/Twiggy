import { useEffect, useState } from 'react';
import { ArrowRight, MapPin, Plus, Trash2, X } from 'lucide-react';

export type DeliveryAddress = {
  id?: string; label: string; full_name: string; phone: string; house: string;
  street: string; area: string; landmark?: string | null; city: string;
  state: string; pincode: string; is_default?: boolean; line1?: string;
  lat?: number | null; lng?: number | null; coordinate_source?: 'confirmed_geolocation' | 'city_fallback';
};

const cities: Record<string, string> = {
  Bengaluru: 'Karnataka', Mumbai: 'Maharashtra', Delhi: 'Delhi',
  Hyderabad: 'Telangana', Chennai: 'Tamil Nadu', Pune: 'Maharashtra',
};
const blank = (): DeliveryAddress => ({ label: 'Home', full_name: '', phone: '', house: '', street: '', area: '', landmark: '', city: 'Bengaluru', state: cities.Bengaluru, pincode: '', coordinate_source: 'city_fallback' });

export function AddressModal({ open, addresses, selectedId, guestAddress, onClose, onSelect, onSave, onDelete }: {
  open: boolean; addresses: DeliveryAddress[]; selectedId: string | null;
  guestAddress: DeliveryAddress | null; onClose: () => void;
  onSelect: (address: DeliveryAddress) => void;
  onSave: (address: DeliveryAddress) => Promise<void>;
  onDelete: (address: DeliveryAddress) => Promise<void>;
}) {
  const [editing, setEditing] = useState<DeliveryAddress | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<DeliveryAddress>(blank());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [locating, setLocating] = useState(false);
  useEffect(() => {
    if (!open) return;
    setEditing(null); setForm(guestAddress || blank()); setError(''); setFormOpen(addresses.length === 0 && !guestAddress);
  }, [open, guestAddress?.id, addresses.length]);
  if (!open) return null;
  const update = (key: keyof DeliveryAddress, value: string) => setForm(old => ({
    ...old,
    [key]: value,
    ...(key === 'city' ? { state: cities[value] || '', lat: null, lng: null, coordinate_source: 'city_fallback' as const } : {}),
  }));
  const useMyLocation = () => {
    if (!navigator.geolocation) { setError('Location access is not available in this browser. A city-level simulated fallback will be used.'); return; }
    setLocating(true); setError('');
    navigator.geolocation.getCurrentPosition(
      position => {
        setForm(old => ({ ...old, lat: position.coords.latitude, lng: position.coords.longitude, coordinate_source: 'confirmed_geolocation' }));
        setLocating(false);
      },
      () => {
        setError('Location access was unavailable or denied. A city-level simulated fallback will be used.');
        setLocating(false);
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 300000 }
    );
  };
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setSaving(true); setError('');
    try {
      await onSave({
        ...form,
        lat: form.coordinate_source === 'confirmed_geolocation' ? form.lat : null,
        lng: form.coordinate_source === 'confirmed_geolocation' ? form.lng : null,
        coordinate_source: form.coordinate_source || 'city_fallback',
        id: editing?.id,
        is_default: true,
      });
      setEditing(null); setFormOpen(false);
    }
    catch (e: any) { setError(e?.response?.data?.detail || e?.message || 'Could not save this address.'); }
    finally { setSaving(false); }
  };
  const startEdit = (address?: DeliveryAddress) => { setEditing(address || null); setForm(address || blank()); setError(''); setFormOpen(true); };
  const current = addresses.find(a => a.id === selectedId) || guestAddress;
  return <div className="overlay address-overlay" onClick={() => current && onClose()}>
    <section className="address-modal" role="dialog" aria-modal="true" aria-labelledby="address-title" onClick={e => e.stopPropagation()}>
      {current && <button className="close" aria-label="Close address selector" onClick={onClose}><X size={17}/></button>}
      <div className="address-mark"><MapPin size={19}/></div><div className="eyebrow">DELIVERING TO</div>
      <h2 id="address-title">{current ? 'Choose your address' : 'Where should we deliver?'}</h2>
      <p className="address-caption">Restaurants and menus will match this delivery city. We check the PIN format; we do not claim geographic verification.</p>
      {!editing && <>
        {addresses.map(address => <div className={`saved-address ${address.id === selectedId ? 'selected' : ''}`} key={address.id}>
          <button className="saved-address-main" onClick={() => onSelect(address)}><b>{address.label} · {address.city}</b><span>{address.full_name} · {address.line1 || [address.house,address.street,address.area].filter(Boolean).join(', ')}</span><small>{address.pincode}</small></button>
          <button className="address-edit" aria-label={`Edit ${address.label} address`} onClick={() => startEdit(address)}>Edit</button>
          <button className="address-delete" aria-label={`Delete ${address.label} address`} onClick={() => onDelete(address)}><Trash2 size={15}/></button>
        </div>)}
        {guestAddress && !addresses.length && <div className="saved-address selected"><div className="saved-address-main"><b>{guestAddress.label} · {guestAddress.city}</b><span>{[guestAddress.house,guestAddress.street,guestAddress.area].filter(Boolean).join(', ')}</span><small>{guestAddress.pincode}</small></div><button className="address-edit" onClick={() => startEdit(guestAddress)}>Edit</button></div>}
        <button className="add-address" onClick={() => startEdit()}><Plus size={16}/> Add a delivery address</button>
        {current && <button className="primary wide" onClick={onClose}>Continue to restaurants <ArrowRight size={15}/></button>}
      </>}
      {formOpen ? <form className="address-form" onSubmit={submit}>
        <div className="address-form-head"><b>{editing?.id ? 'Edit address' : 'Add delivery address'}</b>{(current || addresses.length > 0) && <button type="button" className="secondary" onClick={() => setFormOpen(false)}>Back</button>}</div>
        <button type="button" className="secondary location-button" disabled={locating} onClick={useMyLocation}>
          <MapPin size={14}/> {locating ? 'Getting location…' : form.lat != null && form.lng != null ? 'Location captured · Refresh' : 'Use my confirmed location'}
        </button>
        {form.lat != null && form.lng != null && <small className="address-coordinate">Delivery coordinates: {form.lat.toFixed(5)}, {form.lng.toFixed(5)}</small>}
        <div className="address-fields">
          <label>Full name<input required maxLength={120} value={form.full_name} onChange={e => update('full_name',e.target.value)} autoComplete="name"/></label>
          <label>Mobile number<input required type="tel" pattern="[+]?[0-9]{10,15}" title="Enter 10 to 15 digits, optionally starting with +" value={form.phone} onChange={e => update('phone',e.target.value)} autoComplete="tel"/></label>
          <label>House / flat<input required value={form.house} onChange={e => update('house',e.target.value)}/></label>
          <label>Street / building<input required value={form.street} onChange={e => update('street',e.target.value)}/></label>
          <label>Area / locality<input required value={form.area} onChange={e => update('area',e.target.value)}/></label>
          <label>Landmark (optional)<input value={form.landmark || ''} onChange={e => update('landmark',e.target.value)}/></label>
          <label>City<select value={form.city} onChange={e => update('city',e.target.value)}>{Object.keys(cities).map(city => <option key={city}>{city}</option>)}</select></label>
          <label>State<input required value={form.state} onChange={e => update('state',e.target.value)}/></label>
          <label>PIN code<input required inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={form.pincode} onChange={e => update('pincode',e.target.value)}/></label>
          <label>Label<select value={form.label} onChange={e => update('label',e.target.value)}><option>Home</option><option>Work</option><option>Other</option></select></label>
        </div>
        {error && <div className="auth-error" role="alert">{error}</div>}
        <button className="primary wide" disabled={saving}>{saving ? 'Saving…' : 'Save address and continue'} <ArrowRight size={15}/></button>
      </form> : null}
    </section>
  </div>;
}
