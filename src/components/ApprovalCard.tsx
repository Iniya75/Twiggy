import { useEffect, useState } from 'react';
import { Check, Clock3, X } from 'lucide-react';

type Approval = {
  status: string;
  payment_method: 'COD' | 'ONLINE' | 'DEMO_QR';
  preview: {
    items: Array<{ id: string; name: string; quantity: number; line_total: number; restaurant_name?: string }>;
    subtotal: number;
    delivery_fee: number;
    tax: number;
    total: number;
    delivery_address?: { label?: string; line1?: string; area?: string; city?: string; state?: string; pincode?: string };
  };
  order_id?: string;
  expires_at?: number;
};

const labels: Record<string, string> = {
  WAITING_FOR_APPROVAL: 'Waiting for your approval',
  APPROVED: 'Approved',
  REJECTED: 'Rejected · cart unchanged',
  PAYMENT_PENDING: 'Payment pending · demo mode',
  PAID: 'Paid',
  PAYMENT_FAILED: 'Payment not completed',
  ORDER_CONFIRMED: 'Order confirmed',
  ORDER_FAILED: 'Order not placed · review your cart',
};

export function ApprovalCard({ approval, busy, onApprove, onReject, onChangePayment, expiresAt }: {
  approval: Approval;
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
  onChangePayment?: () => void;
  expiresAt?: number;
}) {
  const waiting = approval.status === 'WAITING_FOR_APPROVAL';
  const [remaining, setRemaining] = useState(expiresAt ? Math.max(0, expiresAt - Date.now()) : 300000);
  useEffect(() => {
    if (!expiresAt) { setRemaining(300000); return; }
    const update = () => setRemaining(Math.max(0, expiresAt - Date.now()));
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [expiresAt]);
  const seconds = Math.ceil(remaining / 1000);
  const countdown = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
  return <section className="approval-card" aria-label="Payment approval">
    <div className="approval-card-head"><b>Payment Approval Required</b><div className="approval-card-meta"><span className={`approval-status ${approval.status.toLowerCase()}`}>{labels[approval.status] || approval.status}</span>{waiting && <span className={seconds <= 30 ? 'approval-expiry urgent' : 'approval-expiry'}><Clock3 size={12}/> {countdown}</span>}</div></div>
    {approval.preview.items[0]?.restaurant_name && <div className="approval-method"><b>{approval.preview.items[0].restaurant_name}</b></div>}
    <div className="approval-items">{approval.preview.items.map(item => <div key={item.id}><span>{item.quantity} × {item.name}</span><b>₹{item.line_total}</b></div>)}</div>
    <div className="approval-method">Subtotal ₹{approval.preview.subtotal} · Delivery ₹{approval.preview.delivery_fee} · Tax ₹{approval.preview.tax}</div>
    <div className="approval-total"><span>Total</span><strong>₹{approval.preview.total}</strong></div>
    {approval.preview.delivery_address && <div className="approval-method">Deliver to: {[approval.preview.delivery_address.line1, approval.preview.delivery_address.area, approval.preview.delivery_address.city, approval.preview.delivery_address.state, approval.preview.delivery_address.pincode].filter(Boolean).join(', ')}</div>}
    {approval.order_id && <div className="approval-method">Order ID: {approval.order_id}</div>}
    <div className="approval-method">Payment method: {approval.payment_method === 'COD' ? 'Cash on Delivery' : 'Online Payment'}</div>
    {approval.payment_method !== 'COD' && <small className="demo-label">Online payment is not available until a real gateway is configured and verified.</small>}
    {waiting && <div className="approval-actions">
      <button className="primary" disabled={busy || seconds <= 0} onClick={onApprove}><Check size={15}/> Approve</button>
      <button className="secondary" disabled={busy} onClick={onReject}><X size={15}/> Reject</button>
      {onChangePayment && <button className="secondary" disabled={busy} onClick={onChangePayment}>Change payment</button>}
    </div>}
  </section>;
}
