import React from 'react';
import { GrnStatus } from '../../types';

const CLASS: Record<GrnStatus, string> = {
  DRAFT: 'status-neutral',
  CONFIRMED: 'status-success',
  CANCELLED: 'status-danger',
};
const LABEL: Record<GrnStatus, string> = { DRAFT: 'Draft', CONFIRMED: 'Confirmed', CANCELLED: 'Cancelled' };

export const GrnStatusBadge: React.FC<{ status: GrnStatus }> = ({ status }) => (
  <span className={`badge ${CLASS[status]}`}>{LABEL[status]}</span>
);

export const formatDateTime = (iso: string | null | undefined) =>
  iso ? new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`).toLocaleString() : '—';

/** Paper GRN number rules (mirrors the backend): trimmed, single spaces, upper case. */
export const PAPER_GRN_MAX = 50;
export const normalizePaperGrn = (raw: string) => raw.trim().split(/\s+/).filter(Boolean).join(' ').toUpperCase();
export const paperGrnProblem = (raw: string): string | null => {
  const value = normalizePaperGrn(raw);
  if (!value) return 'Enter the paper GRN number.';
  if (value.length > PAPER_GRN_MAX) return `Paper GRN number: at most ${PAPER_GRN_MAX} characters.`;
  if (!/^[A-Z0-9 ./#_-]+$/.test(value) || !/[A-Z0-9]/.test(value)) {
    return 'Paper GRN number: letters, digits, spaces and . / # _ - only.';
  }
  return null;
};

/** Primary (paper) reference with the system number as secondary text. */
export const GrnReference: React.FC<{ paper: string | null; system: string; inline?: boolean }> = ({ paper, system, inline }) => (
  <span className={`grn-ref ${inline ? 'grn-ref-inline' : ''}`}>
    {paper
      ? <span className="mono-strong">{paper}</span>
      : <span className="badge badge-neutral" title="Recorded before paper GRN numbers were captured">No paper GRN no.</span>}
    <span className="grn-ref-system">{system}</span>
  </span>
);
