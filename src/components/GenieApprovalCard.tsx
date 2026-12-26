import { useState } from 'react';
import { ApprovalCard } from './ApprovalCard';

type Approval = {
  status: string;
  approval_id?: string;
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

export function GenieApprovalCard({ approval, conversationId, city, language, onComplete, onChangePayment }: {
  approval: Approval;
  conversationId: string;
  city: string;
  language: string;
  onComplete: (approval: Approval, events: any[]) => void;
  onChangePayment?: () => void;
}) {
  const [current, setCurrent] = useState(approval);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const decide = async (decision: 'approve' | 'reject') => {
    if (busy || current.status !== 'WAITING_FOR_APPROVAL') return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/genie/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${localStorage.getItem('tg_token') || ''}`,
        },
        body: JSON.stringify({
          message: decision === 'approve' ? 'Yes, place the order.' : "No, don't place the order.",
          conversation_id: conversationId,
          city,
          language,
          approval_decision: decision,
          approval_id: current.approval_id,
        }),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || 'Could not submit your approval.');
      }
      const body = await response.text();
      const events: any[] = [];
      let completed: any;
      for (const frame of body.split(/\r?\n\r?\n/)) {
        const event = frame.match(/^event:\s*(.+)$/m)?.[1];
        const dataLine = frame.split(/\r?\n/).find(line => line.startsWith('data:'));
        if (!event || !dataLine) continue;
        const data = JSON.parse(dataLine.slice(5).trim());
        if (event === 'tool') events.push(data);
        if (event === 'done') completed = data;
        if (event === 'error') throw new Error(data.message || 'Could not submit your approval.');
      }
      if (!completed?.approval) throw new Error('The approval response was incomplete. Refresh your conversation and try again.');
      setCurrent(completed.approval);
      onComplete(completed.approval, events);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not submit your approval.');
    } finally {
      setBusy(false);
    }
  };

  return <>
    <ApprovalCard
      approval={current}
      busy={busy}
      onApprove={() => decide('approve')}
      onReject={() => decide('reject')}
      onChangePayment={onChangePayment}
      expiresAt={current.expires_at ? current.expires_at * 1000 : undefined}
    />
    {error && <div className="approval-error" role="alert">{error}</div>}
  </>;
}
