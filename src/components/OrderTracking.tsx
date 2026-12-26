import { useEffect, useState } from 'react';
import { MapPin, ShieldCheck } from 'lucide-react';

const statusIndex: Record<string, number> = { PLACED:0, ACCEPTED:0, PREPARING:1, FOOD_READY:2, PARTNER_ASSIGNED:3, PICKED_UP:4, OUT_FOR_DELIVERY:5, ARRIVING:6, DELIVERED:7, CANCELLED:0 };
const stages = ['Order confirmed','Restaurant preparing your food','Food is ready','Delivery partner assigned','Food picked up','Delivery partner is on the way','Arriving soon','Delivered'];

export function OrderTracking({ orderId }: { orderId: string }) {
  const [tracking, setTracking] = useState<any>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    const load = async () => {
      try {
        const response = await fetch(`/api/orders/${orderId}/tracking`, { headers: { Authorization: `Bearer ${localStorage.getItem('tg_token') || ''}` } });
        if (!response.ok) throw new Error('Tracking details could not be loaded.');
        const data = await response.json(); if (live) { setTracking(data); setError(''); }
      } catch (e: any) { if (live) setError(e.message || 'Tracking is temporarily unavailable.'); }
    };
    void load(); const timer = window.setInterval(load, 4000);
    return () => { live = false; window.clearInterval(timer); };
  }, [orderId]);
  useEffect(() => {
    const token = localStorage.getItem('tg_token') || '';
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${protocol}//${window.location.host}/ws/orders/${orderId}?token=${encodeURIComponent(token)}`);
    socket.onmessage = event => {
      try {
        const update = JSON.parse(event.data);
        if (update.type === 'order_status') {
          setTracking((current: any) => current ? { ...current, status: update.status } : current);
        }
      } catch {
        // Ignore malformed non-application socket frames.
      }
    };
    return () => socket.close();
  }, [orderId]);
  useEffect(() => {
    const controller = new AbortController();
    let live = true;
    void (async () => {
      try {
        const response = await fetch(`/api/orders/${orderId}/events`, {
          headers: { Authorization: `Bearer ${localStorage.getItem('tg_token') || ''}` },
          signal: controller.signal,
        });
        if (!response.ok || !response.body) return;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (live) {
          const part = await reader.read();
          if (part.done) break;
          buffer += decoder.decode(part.value, { stream: true });
          const blocks = buffer.split('\n\n');
          buffer = blocks.pop() || '';
          for (const block of blocks) {
            if (!block.includes('event: location_update')) continue;
            const dataLine = block.split('\n').find(line => line.startsWith('data: '));
            if (!dataLine) continue;
            const update = JSON.parse(dataLine.slice(6));
            setTracking((current: any) => current ? {
              ...current,
              status: update.status,
              eta_minutes: update.eta_minutes,
              eta_accuracy: update.eta_accuracy,
              eta_basis: update.eta_basis,
              partner_position: update.partner_position,
              route: update.route,
              location_note: update.location_note,
            } : current);
          }
        }
      } catch {
        // The existing polling refresh remains available if SSE is interrupted.
      }
    })();
    return () => { live = false; controller.abort(); };
  }, [orderId]);
  if (error && !tracking) return <section className="tracking-card" role="alert">{error}</section>;
  if (!tracking) return <section className="tracking-card" role="status">Loading simulated tracking…</section>;
  const progress = tracking.partner_position?.progress ?? (statusIndex[tracking.status] ?? 0) / 7;
  const x = 12 + Math.min(1, progress) * 76;
  const y = 72 - Math.sin(Math.min(1, progress) * Math.PI) * 49;
  const etaLabel = tracking.eta_accuracy === 'approximate' ? 'Approximate city-level ETA' : 'Simulated ETA';
  return <section className="tracking-card">
    <div className="tracking-banner"><ShieldCheck size={18}/><div>Order confirmed · {tracking.order_id}<small>Simulated live tracking – Demo mode · {etaLabel}: about {tracking.eta_minutes} min</small></div></div>
    <div className="sim-map" aria-label="Illustrative simulated delivery route">
      <svg viewBox="0 0 600 230" preserveAspectRatio="none" aria-hidden="true"><path className="sim-road" d="M72 166 C145 174 139 62 245 82 S365 190 420 133 S505 56 552 50"/><path className="sim-route" d="M72 166 C145 174 139 62 245 82 S365 190 420 133 S505 56 552 50"/></svg>
      <span className="sim-marker sim-restaurant" aria-label="Restaurant">🍽️</span><span className="sim-marker" style={{ left:`${x}%`, top:`${y}%` }} aria-label="Simulated delivery partner moving along route">🛵</span><span className="sim-marker sim-destination" aria-label="Delivery destination">🏠</span>
      <span className="sim-label start">{tracking.restaurant?.name || 'Restaurant'}</span><span className="sim-label end">Delivery address</span>
    </div>
    <p className="tracking-address"><MapPin size={13}/> {tracking.delivery_address?.line1}, {tracking.delivery_address?.city} · {tracking.route?.fallback_used?'Approximate city-centre fallback, not the customer’s actual address.':'Route uses browser-confirmed address coordinates.'} {tracking.eta_basis} {tracking.location_note}</p>
    <div className="tracking-partner"><span className="avatar">{tracking.delivery_partner?.[0] || 'D'}</span><div>{tracking.delivery_partner ? <><b>Delivery partner · {tracking.delivery_partner}</b><small>{tracking.delivery_phone ? `Contact: ${tracking.delivery_phone} · ` : ''}No real GPS or phone contact is connected.</small></> : <><b>Waiting for delivery partner assignment.</b><small>No partner has been assigned in the backend.</small></>}</div></div>
    <div className="tracking-timeline">{stages.map((label,index)=><div className={index<=progress?'tracking-step done':'tracking-step'} key={label}><i/>{label}</div>)}</div>
    <div className="demo-label">{tracking.payment_status === 'DEMO_PAID' ? 'DEMO PAID · NO REAL TRANSACTION' : tracking.payment_method === 'COD' ? 'CASH ON DELIVERY · PENDING' : tracking.payment_status}</div>
  </section>;
}
