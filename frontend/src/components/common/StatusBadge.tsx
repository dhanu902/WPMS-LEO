import React from 'react';

/**
 * Consistent status chips. Colour is never the only signal: the label is
 * always shown as text.
 *   neutral  draft / informational (slate)
 *   success  active / confirmed (green)
 *   warning  partially allocated / attention (amber)
 *   info     fully allocated (blue)
 *   danger   cancelled (muted red)
 *   inactive deactivated records (grey)
 */
export type StatusTone = 'neutral' | 'success' | 'warning' | 'info' | 'danger' | 'inactive';

export const StatusBadge: React.FC<{ tone: StatusTone; label: string; title?: string }> = ({ tone, label, title }) => (
  <span className={`badge status-${tone}`} title={title}>
    <span className="status-dot" aria-hidden="true" />
    {label}
  </span>
);

export const ActiveBadge: React.FC<{ active: boolean }> = ({ active }) => (
  <StatusBadge tone={active ? 'success' : 'inactive'} label={active ? 'Active' : 'Inactive'} />
);
