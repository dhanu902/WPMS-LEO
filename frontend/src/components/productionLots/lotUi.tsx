import React from 'react';
import { AllocationStatus, LotSource, ProductionLotStatus } from '../../types';
import { StatusBadge } from '../common/StatusBadge';
import { Icon } from '../common/Icon';

export const ALLOCATION_LABEL: Record<AllocationStatus, string> = {
  UNALLOCATED: 'Unallocated',
  PARTIALLY_ALLOCATED: 'Partially allocated',
  FULLY_ALLOCATED: 'Fully allocated',
};

export const AllocationBadge: React.FC<{ status: AllocationStatus }> = ({ status }) => (
  <StatusBadge
    tone={status === 'FULLY_ALLOCATED' ? 'info' : status === 'PARTIALLY_ALLOCATED' ? 'warning' : 'neutral'}
    label={ALLOCATION_LABEL[status]}
  />
);

export const LotStatusBadge: React.FC<{ status: ProductionLotStatus }> = ({ status }) => (
  <StatusBadge tone={status === 'DRAFT' ? 'neutral' : 'danger'} label={status === 'DRAFT' ? 'Draft' : 'Cancelled'} />
);

/** Compact allocation bar: allocated share of the received quantity. */
export const AllocationBar: React.FC<{ allocated: number; received: number }> = ({ allocated, received }) => {
  const pct = received > 0 ? Math.min(100, Math.round((allocated / received) * 100)) : 0;
  return (
    <span className="alloc-bar" title={`${allocated.toLocaleString()} of ${received.toLocaleString()} allocated (${pct}%)`}>
      <span className="alloc-bar-track" aria-hidden="true">
        <span className={`alloc-bar-fill ${pct >= 100 ? 'is-full' : ''}`} style={{ width: `${pct}%` }} />
      </span>
      <span className="visually-hidden">{pct}% allocated</span>
    </span>
  );
};

export const qty = (n: number | null | undefined) => (n ?? 0).toLocaleString();

export const formatDate = (iso: string | null | undefined) => {
  if (!iso) return '—';
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: '2-digit' });
};

/** Customer / style inactive warning (allocation stays allowed for garments already received). */
export const InactiveWarning: React.FC<{ source: Pick<LotSource, 'customer_is_active' | 'style_is_active' | 'customer_name' | 'style_code'> }> = ({ source }) => {
  if (source.customer_is_active && source.style_is_active) return null;
  const parts = [
    !source.customer_is_active ? `customer ${source.customer_name}` : null,
    !source.style_is_active ? `style ${source.style_code}` : null,
  ].filter(Boolean).join(' and ');
  return (
    <div className="alert alert-warning inline-warning" role="status">
      <span><Icon name="warning" size={16} /> The {parts} {parts.includes(' and ') ? 'are' : 'is'} inactive.
        These garments were already received, so they can still be allocated; nothing is reactivated.</span>
    </div>
  );
};

export const InactiveTags: React.FC<{ customerActive?: boolean; styleActive?: boolean; which: 'customer' | 'style' }> = ({ customerActive, styleActive, which }) => {
  const inactive = which === 'customer' ? customerActive === false : styleActive === false;
  return inactive ? <StatusBadge tone="inactive" label="Inactive" /> : null;
};
