import React, { useCallback, useEffect, useState } from 'react';
import { ApiError, errorMessage } from '../../api/client';
import { productionLotApi } from '../../api/productionLotApi';
import { ProductionLot } from '../../types';
import { Modal } from '../common/Modal';
import { GrnReference, formatDateTime } from '../grns/GrnStatusBadge';
import { LotFormModal, outcomeUnknown } from './LotFormModal';
import { AllocationBadge, AllocationBar, InactiveWarning, LotStatusBadge, formatDate, qty } from './lotUi';

interface Props {
  lotId: number;
  canWrite: boolean;
  onClose: () => void;
  /** Called after a successful edit or cancellation (refresh lists / totals). */
  onChanged: (message: string) => void;
}

const CANCEL_REASON_MAX = 255;

export const LotDetailModal: React.FC<Props> = ({ lotId, canWrite, onClose, onChanged }) => {
  const [lot, setLot] = useState<ProductionLot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<'detail' | 'edit' | 'cancel'>('detail');
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await productionLotApi.get(lotId);
      setLot(res.data);
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load the production lot'));
    }
  }, [lotId]);

  useEffect(() => { load(); }, [load]);

  const editable = Boolean(lot && canWrite && lot.status === 'DRAFT');

  const doCancel = async () => {
    if (!lot) return;
    const text = reason.trim();
    if (!text) { setReasonError('Enter the reason for cancelling this lot.'); return; }
    if (text.length > CANCEL_REASON_MAX) { setReasonError(`At most ${CANCEL_REASON_MAX} characters.`); return; }
    setCancelling(true);
    setReasonError(null);
    try {
      const res = await productionLotApi.cancel(lot.id, lot.version, text);
      setLot(res.data);
      setView('detail');
      onChanged(`Production lot ${res.data.lot_number} cancelled; ${qty(res.data.planned_qty)} pcs are available again.`);
    } catch (err) {
      if (err instanceof ApiError && (err.code === 'STALE_VERSION' || err.code === 'LOT_NOT_DRAFT')) {
        await load();
        setReasonError(`${err.message} The lot has been reloaded — review it before cancelling again.`);
      } else if (outcomeUnknown(err)) {
        await load();
        setReasonError('The server could not confirm whether the lot was cancelled. The lot has been reloaded — check its status before trying again.');
      } else {
        setReasonError(errorMessage(err, 'Could not cancel the lot'));
      }
    } finally {
      setCancelling(false);
    }
  };

  if (view === 'edit' && lot) {
    return (
      <LotFormModal
        mode="edit"
        lot={lot}
        onClose={() => setView('detail')}
        onSaved={(saved) => {
          setLot(saved);
          setView('detail');
          onChanged(`Production lot ${saved.lot_number} saved.`);
        }}
      />
    );
  }

  return (
    <Modal isOpen onClose={cancelling ? () => undefined : onClose} size="lg"
      title={lot ? `Production lot ${lot.lot_number}` : 'Production lot'}>
      {error && <div className="alert alert-danger" role="alert">{error}</div>}
      {!lot && !error && <div className="empty-state" role="status"><span className="spinner" aria-hidden="true" /><p>Loading…</p></div>}
      {lot && view === 'detail' && (
        <div className="lot-detail">
          <div className="lot-detail-head">
            <span className="mono-strong lot-detail-number">{lot.lot_number}</span>
            <LotStatusBadge status={lot.status} />
            {lot.lot_name && <span className="lot-detail-name">{lot.lot_name}</span>}
          </div>

          <section className="form-section">
            <h3 className="form-section-title">Source</h3>
            <dl className="detail-grid compact">
              <div><dt>Paper GRN</dt><dd><GrnReference paper={lot.paper_grn_number} system={lot.grn_number} /></dd></div>
              <div><dt>Received date</dt><dd>{formatDate(lot.received_date)}</dd></div>
              <div><dt>Customer</dt><dd>{lot.customer_name} <span className="cell-meta">({lot.customer_code})</span></dd></div>
              <div><dt>Garment style</dt><dd><span className="mono-strong">{lot.style_code}</span>{lot.style_name ? ` — ${lot.style_name}` : ''}</dd></div>
            </dl>
            <InactiveWarning source={lot} />
          </section>

          <section className="form-section">
            <h3 className="form-section-title">Quantity</h3>
            <div className="qty-strip">
              <div><span className="qty-strip-label">This lot</span><span className="qty-strip-value" data-testid="lot-planned">{qty(lot.planned_qty)}</span></div>
              <div><span className="qty-strip-label">GRN item received</span><span className="qty-strip-value">{qty(lot.allocation.received_qty)}</span></div>
              <div><span className="qty-strip-label">Allocated (all draft lots)</span><span className="qty-strip-value">{qty(lot.allocation.allocated_qty)}</span></div>
              <div><span className="qty-strip-label">Still available</span><span className="qty-strip-value">{qty(lot.allocation.available_qty)}</span></div>
              <AllocationBar allocated={lot.allocation.allocated_qty} received={lot.allocation.received_qty} />
            </div>
            <div className="lot-detail-alloc"><AllocationBadge status={lot.allocation.allocation_status} />
              <span className="cell-meta">{lot.allocation.draft_lot_count} draft lot(s) on this GRN item</span></div>
            {lot.status === 'CANCELLED' && <div className="field-hint">A cancelled lot reserves nothing; its record is kept.</div>}
          </section>

          <section className="form-section">
            <h3 className="form-section-title">Instructions &amp; remarks</h3>
            <dl className="detail-grid">
              <div className="full-width"><dt>Customer instructions</dt><dd className="pre-wrap">{lot.customer_instructions || '—'}</dd></div>
              <div className="full-width"><dt>Remarks</dt><dd className="pre-wrap">{lot.remarks || '—'}</dd></div>
            </dl>
          </section>

          <section className="form-section">
            <h3 className="form-section-title">History</h3>
            <dl className="detail-grid compact">
              <div><dt>Created</dt><dd>{lot.created_by?.full_name ?? '—'} · {formatDateTime(lot.created_at)}</dd></div>
              <div><dt>Last changed</dt><dd>{lot.updated_by ? `${lot.updated_by.full_name} · ${formatDateTime(lot.updated_at)}` : '—'}</dd></div>
              <div><dt>Version</dt><dd>{lot.version}</dd></div>
              {lot.status === 'CANCELLED' && (
                <>
                  <div><dt>Cancelled</dt><dd>{lot.cancelled_by?.full_name ?? '—'} · {formatDateTime(lot.cancelled_at)}</dd></div>
                  <div className="full-width"><dt>Cancellation reason</dt><dd>{lot.cancel_reason}</dd></div>
                </>
              )}
            </dl>
          </section>

          <div className="modal-footer modal-footer-flush">
            {editable && (
              <>
                <button type="button" className="btn btn-danger" onClick={() => { setReason(''); setReasonError(null); setView('cancel'); }}>
                  Cancel lot
                </button>
                <button type="button" className="btn btn-primary" onClick={() => setView('edit')}>Edit lot</button>
              </>
            )}
            <button type="button" className="btn btn-secondary" onClick={onClose}>Close</button>
          </div>
        </div>
      )}

      {lot && view === 'cancel' && (
        <div className="lot-cancel">
          <p className="confirm-message">
            Cancel production lot <strong className="mono-strong">{lot.lot_number}</strong>?{' '}
            <strong>{qty(lot.planned_qty)} pieces</strong> of {lot.style_code} (paper GRN {lot.paper_grn_number ?? lot.grn_number})
            will become available for future allocation. The lot is kept for the record and cannot be reopened;
            its number is never reused.
          </p>
          <div className="form-group">
            <label className="form-label required" htmlFor="lot-cancel-reason">Cancellation reason</label>
            <textarea id="lot-cancel-reason" className={`form-control ${reasonError ? 'is-invalid' : ''}`} rows={3}
              maxLength={CANCEL_REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)}
              aria-describedby="lot-cancel-error" />
            {reasonError && <div className="field-error" id="lot-cancel-error" role="alert">{reasonError}</div>}
          </div>
          <div className="modal-footer modal-footer-flush">
            <button type="button" className="btn btn-secondary" onClick={() => setView('detail')} disabled={cancelling}>
              Keep lot
            </button>
            <button type="button" className="btn btn-danger-solid" onClick={doCancel} disabled={cancelling}>
              {cancelling ? 'Cancelling…' : 'Cancel lot'}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
};
