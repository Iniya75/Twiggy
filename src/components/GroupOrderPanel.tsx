import { useEffect, useState } from 'react';
import { api } from '../api';
import { Check, Copy, Share2, Users, X } from 'lucide-react';

type Item = { id: string; name: string; quantity: number; price: number; line_total: number; participant_id: string; participant_name: string };
type Group = { group_id: string; status: string; owner_id: string; restaurant_id: string; restaurant_name?: string; city: string; invite_url?: string; participants: Array<{ id: string; name: string }>; items: Item[]; total: number; subtotal: number; participant_count: number };

export function GroupOrderPanel({ group, userId, onChange, onCloseGroup, onError }: { group: Group; userId: string; onChange: (group: Group) => void; onCloseGroup: () => void; onError: (message: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const own = group.items.filter(item => item.participant_id === userId);
  useEffect(() => { if (group.status !== 'OPEN') return; let live = true; const poll = async () => { try { const latest = (await api.get(`/api/groups/${group.group_id}`)).data; if (live) onChange({ ...latest, invite_url: group.invite_url, restaurant_name: group.restaurant_name }); } catch { /* The next poll may recover after a temporary network failure. */ } }; const timer = window.setInterval(poll, 3000); return () => { live = false; window.clearInterval(timer); }; }, [group.group_id, group.status]);
  const shareUrl = group.invite_url?.startsWith('http') ? group.invite_url : `${window.location.origin}${group.invite_url || ''}`;
  const refresh = async (request: Promise<any>) => { setBusy(true); try { onChange((await request).data); } catch (e: any) { onError(e.response?.data?.detail || 'Could not update the group order'); } finally { setBusy(false); } };
  const addOne = (item: Item) => refresh(api.post(`/api/groups/${group.group_id}/items`, { dish_id: item.id, quantity: 1, request_id: typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}` }));
  const setQuantity = (item: Item, quantity: number) => quantity < 1
    ? refresh(api.delete(`/api/groups/${group.group_id}/items/${item.id}`))
    : refresh(api.patch(`/api/groups/${group.group_id}/items/${item.id}`, { quantity }));
  const copy = async () => { try { await navigator.clipboard.writeText(shareUrl); setCopied(true); window.setTimeout(() => setCopied(false), 1800); } catch { onError('Could not copy the invitation link'); } };
  return <section className="group-order-panel" aria-label="Shared group order">
    <header><div><span className="eyebrow"><Users size={13}/> GROUP ORDER</span><h3>{group.restaurant_name || 'Shared order'}</h3><small>{group.participant_count} participant{group.participant_count === 1 ? '' : 's'} · {group.status}</small></div>{group.status === 'OPEN' && <button className="secondary" onClick={copy}><Copy size={14}/>{copied ? 'Copied' : 'Copy invite'}</button>}</header>
    {group.status === 'OPEN' && group.owner_id === userId && <div className="group-share"><span>Invite friends to add their own dishes.</span><button className="secondary" onClick={() => window.open(`https://wa.me/?text=${encodeURIComponent(`Join my food order: ${shareUrl}`)}`, '_blank', 'noopener,noreferrer')}><Share2 size={14}/> WhatsApp</button></div>}
    <div className="group-participants"><b>Participants</b>{group.participants.map(person => <span key={person.id}>{person.name}{person.id === group.owner_id ? ' · owner' : ''}</span>)}</div>
    <div className="group-items"><b>Shared cart</b>{group.items.length ? group.items.map(item => <div className="group-item" key={`${item.participant_id}-${item.id}`}><span><strong>{item.name}</strong><small>{item.participant_name} · ₹{item.price} each</small></span>{item.participant_id === userId && group.status === 'OPEN' ? <div className="group-item-controls"><button aria-label={`Remove one ${item.name}`} disabled={busy} onClick={() => setQuantity(item, item.quantity - 1)}>−</button><b>{item.quantity}</b><button aria-label={`Add one ${item.name}`} disabled={busy} onClick={() => addOne(item)}>+</button><button aria-label={`Remove ${item.name}`} disabled={busy} onClick={() => setQuantity(item, 0)}><X size={13}/></button></div> : <strong>×{item.quantity}</strong>}<b>₹{item.line_total.toFixed(2)}</b></div>) : <p>No dishes added yet.</p>}</div>
    <div className="group-total"><span>Current total</span><strong>₹{Number(group.total).toFixed(2)}</strong></div>
    {group.owner_id === userId && (group.status === 'OPEN' || group.status === 'LOCKED') && <button className="primary wide" disabled={busy} onClick={onCloseGroup}><Check size={15}/>{group.status === 'OPEN' ? 'Close group and review order' : 'Review group order'}</button>}
    {group.owner_id !== userId && <small>Only the group owner can close the order and approve checkout.</small>}
  </section>;
}
