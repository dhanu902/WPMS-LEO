import React, { useCallback, useEffect, useState } from 'react';
import { ApiError, errorMessage } from '../../api/client';
import { grnApi } from '../../api/grnApi';
import { useAuth } from '../../auth/AuthContext';
import { Grn } from '../../types';
import { Alert } from '../common/Alert';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { GrnEditor } from './GrnEditor';
import { GrnReference, GrnStatusBadge, formatDateTime } from './GrnStatusBadge';

interface GrnDetailProps {
  grnId: number;
  /** Message to show on arrival (e.g. right after the draft was created). */
  initialNotice?: string;
  onBack: (message?: string) => void;
}

/** Opens a GRN: editable draft (with confirm / cancel) or read-only view. */
export const GrnDetail: React.FC<GrnDetailProps> = ({ grnId, initialNotice, onBack }) => {
  const { can } = useAuth();
  const [grn, setGrn] = useState<Grn | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(initialNotice ?? null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await grnApi.get(grnId);
      setGrn(res.data);
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load the GRN'));
    }
  }, [grnId]);

  useEffect(() => { load(); }, [load]);

  const explain = (err: unknown) => {
    if (err instanceof ApiError && ['STALE_VERSION', 'GRN_ALREADY_CONFIRMED', 'GRN_NOT_DRAFT'].includes(err.code ?? '')) {
      load(); // show the current state
    }
    return err;
  };

  const handleConfirm = async () => {
    if (!grn) return;
    try {
      const res = await grnApi.confirm(grn.id, grn.version);
      setGrn(res.data);
      setNotice(`Paper GRN ${res.data.paper_grn_number} (${res.data.grn_number}) confirmed. It can no longer be edited.`);
    } catch (err) {
      throw explain(err);
    }
  };

  const handleCancel = async () => {
    if (!grn) return;
    try {
      const res = await grnApi.cancel(grn.id, grn.version, cancelReason.trim());
      setGrn(res.data);
      setNotice(`GRN ${res.data.paper_grn_number ?? res.data.grn_number} cancelled.`);
    } catch (err) {
      throw explain(err);
    }
  };

  if (error && !grn) {
    return (
      <div>
        <button type="button" className="link-button" onClick={() => onBack()}>← Goods Received Notes</button>
        <Alert type="danger" message={error} />
      </div>
    );
  }
  if (!grn) return <div className="empty-state"><p>Loading GRN…</p></div>;

  const dialogs = (
    <>
      <ConfirmDialog
        isOpen={confirmOpen}
        title={`Confirm paper GRN ${grn.paper_grn_number ?? ''}?`}
        message={<>Paper GRN number <strong className="mono-strong">{grn.paper_grn_number}</strong> (system {grn.grn_number}).<br />Confirm receipt of <strong>{grn.total_qty.toLocaleString()} pieces</strong> in {grn.item_count} line(s) from <strong>{grn.customer_name}</strong>? A confirmed GRN is locked: it cannot be edited, cancelled or deleted.</>}
        confirmLabel="Confirm GRN"
        onConfirm={handleConfirm}
        onClose={() => setConfirmOpen(false)}
      />
      <ConfirmDialog
        isOpen={cancelOpen}
        title={`Cancel draft ${grn.paper_grn_number ?? grn.grn_number}?`}
        message={
          <div>
            <p>The draft is kept for the record but can no longer be edited or confirmed. Its paper and system GRN numbers cannot be reused.</p>
            <label className="form-label" htmlFor="grn-cancel-reason">Reason (optional)</label>
            <input id="grn-cancel-reason" className="form-control" maxLength={255} value={cancelReason}
              onChange={(e) => setCancelReason(e.target.value)} />
          </div>
        }
        confirmLabel="Cancel draft"
        tone="danger"
        onConfirm={handleCancel}
        onClose={() => setCancelOpen(false)}
      />
    </>
  );

  if (grn.status === 'DRAFT' && can('grns:write')) {
    return (
      <>
        {notice && <Alert type="success" message={notice} onClose={() => setNotice(null)} />}
        <GrnEditor
          key={`${grn.id}-${grn.version}`}
          grn={grn}
          onBack={() => onBack()}
          onSaved={(saved) => { setGrn(saved); setNotice(`Draft ${saved.paper_grn_number ?? saved.grn_number} saved.`); }}
          actions={({ dirty, saving }) => (
            <>
              {can('grns:confirm') && (
                <button type="button" className="btn btn-primary"
                  disabled={dirty || saving || grn.item_count === 0 || !grn.paper_grn_number}
                  title={dirty ? 'Save the draft first' : grn.item_count === 0 ? 'Add at least one line'
                    : !grn.paper_grn_number ? 'Enter and save the paper GRN number first' : undefined}
                  onClick={() => setConfirmOpen(true)}>Confirm GRN</button>
              )}
              <button type="button" className="btn btn-danger" disabled={saving}
                onClick={() => { setCancelReason(''); setCancelOpen(true); }}>Cancel draft</button>
            </>
          )}
        />
        {dialogs}
      </>
    );
  }

  // Read-only view (confirmed, cancelled, or a user without write access).
  return (
    <div>
      <div className="page-header">
        <div>
          <button type="button" className="link-button" onClick={() => onBack()}>← Goods Received Notes</button>
          <h1 className="page-title" style={{ display: 'flex', gap: '0.6rem', alignItems: 'center' }}>
            <GrnReference paper={grn.paper_grn_number} system={grn.grn_number} inline />
            <GrnStatusBadge status={grn.status} />
          </h1>
          <p className="page-description">
            {grn.status === 'CONFIRMED' && 'Confirmed and locked.'}
            {grn.status === 'CANCELLED' && 'Cancelled draft (kept for the record).'}
            {grn.status === 'DRAFT' && 'Draft — read only for your role.'}
          </p>
        </div>
      </div>
      {notice && <Alert type="success" message={notice} onClose={() => setNotice(null)} />}

      <div className="card" style={{ padding: '1.25rem', marginBottom: '1rem' }}>
        <dl className="detail-grid">
          <div><dt>Paper GRN number</dt><dd>{grn.paper_grn_number
            ? <span className="mono-strong">{grn.paper_grn_number}</span>
            : 'Not recorded (legacy GRN)'}</dd></div>
          <div><dt>System GRN number</dt><dd>{grn.grn_number}</dd></div>
          <div><dt>Customer</dt><dd>{grn.customer_name} ({grn.customer_code})</dd></div>
          <div><dt>Received date</dt><dd>{grn.received_date}</dd></div>
          <div><dt>Customer reference</dt><dd>{grn.customer_reference || '—'}</dd></div>
          <div><dt>Vehicle number</dt><dd>{grn.vehicle_number || '—'}</dd></div>
          <div><dt>Created</dt><dd>{grn.created_by?.full_name ?? '—'} · {formatDateTime(grn.created_at)}</dd></div>
          {grn.status === 'CONFIRMED' && (
            <div><dt>Confirmed</dt><dd>{grn.confirmed_by?.full_name ?? '—'} · {formatDateTime(grn.confirmed_at)}</dd></div>
          )}
          {grn.status === 'CANCELLED' && (
            <>
              <div><dt>Cancelled</dt><dd>{grn.cancelled_by?.full_name ?? '—'} · {formatDateTime(grn.cancelled_at)}</dd></div>
              <div><dt>Reason</dt><dd>{grn.cancel_reason || '—'}</dd></div>
            </>
          )}
          <div className="full-width"><dt>Remarks</dt><dd>{grn.remarks || '—'}</dd></div>
        </dl>
      </div>

      <div className="card">
        <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between' }}>
          <strong>Received styles</strong>
          <span className="field-hint">{grn.item_count} line(s) · {grn.total_qty.toLocaleString()} pcs</span>
        </div>
        <div className="table-responsive">
          <table className="data-table">
            <thead>
              <tr><th style={{ width: '40px' }}>#</th><th>Style number</th><th>Style name</th><th style={{ width: '140px' }}>Quantity (pcs)</th><th>Remarks</th></tr>
            </thead>
            <tbody>
              {grn.items.map((item, i) => (
                <tr key={item.id} data-testid="grn-line">
                  <td>{i + 1}</td>
                  <td className="mono-strong">{item.style_code}</td>
                  <td>{item.style_name || '—'}</td>
                  <td>{item.received_qty.toLocaleString()}</td>
                  <td>{item.remarks || '—'}</td>
                </tr>
              ))}
              {grn.items.length === 0 && (
                <tr><td colSpan={5} className="field-hint">No lines.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
      {dialogs}
    </div>
  );
};
