import React, { useEffect, useRef, useState } from 'react';
import { ApiError, errorMessage } from '../../api/client';
import { productionLotApi } from '../../api/productionLotApi';
import { AvailableGrnItem, LotSource, LotUpdatePayload, ProductionLot } from '../../types';
import { Modal } from '../common/Modal';
import { GrnReference } from '../grns/GrnStatusBadge';
import { AllocationBar, InactiveWarning, formatDate, qty } from './lotUi';

const LIMITS = { lot_name: 150, customer_instructions: 5000, remarks: 500 };
const MAX_LINE_QTY = 1_000_000;

interface Props {
  mode: 'create' | 'edit';
  /** Create: preselected source item (from "Allocate"); null shows the source picker. */
  initialItem?: AvailableGrnItem | null;
  /** Edit: the draft lot being edited (freshly loaded). */
  lot?: ProductionLot;
  onClose: () => void;
  onSaved: (lot: ProductionLot) => void;
}

interface Allocation { received: number; allocated: number; available: number; max: number }

const fromItem = (item: AvailableGrnItem): Allocation => ({
  received: item.received_qty, allocated: item.allocated_qty, available: item.available_qty, max: item.available_qty,
});
const fromLot = (lot: ProductionLot): Allocation => ({
  received: lot.allocation.received_qty,
  allocated: lot.allocation.allocated_qty,
  available: lot.allocation.available_qty,
  max: lot.allocation.max_planned_qty ?? lot.planned_qty,
});

export const qtyProblem = (raw: string, max: number): string | null => {
  const text = raw.trim();
  if (!text) return 'Enter the planned quantity.';
  if (!/^\d+$/.test(text)) return 'Planned quantity must be a whole number of pieces.';
  const value = Number(text);
  if (value < 1) return 'Planned quantity must be at least 1.';
  if (value > MAX_LINE_QTY) return `Planned quantity cannot exceed ${MAX_LINE_QTY.toLocaleString()}.`;
  if (value > max) return `Only ${max.toLocaleString()} pieces can be allocated to this lot.`;
  return null;
};

type Field = 'planned_qty' | 'lot_name' | 'customer_instructions' | 'remarks';
type Values = Record<Field, number | string | null>;
const FIELDS: { key: Field; label: string }[] = [
  { key: 'planned_qty', label: 'Planned quantity' },
  { key: 'lot_name', label: 'Lot name' },
  { key: 'customer_instructions', label: 'Customer instructions' },
  { key: 'remarks', label: 'Remarks' },
];
const valuesOf = (lot?: ProductionLot | null): Values => ({
  planned_qty: lot?.planned_qty ?? null,
  lot_name: lot?.lot_name ?? null,
  customer_instructions: lot?.customer_instructions ?? null,
  remarks: lot?.remarks ?? null,
});
const show = (field: Field, value: number | string | null): string => {
  if (value === null || value === '') return '—';
  if (field === 'planned_qty' && typeof value === 'number') return `${value.toLocaleString()} pcs`;
  const text = String(value);
  return text.length > 80 ? `${text.slice(0, 80)}…` : text;
};

/** The request may have reached the database even though no success came back. */
export const outcomeUnknown = (err: unknown): boolean =>
  err instanceof ApiError && (err.code === 'COMMIT_OUTCOME_UNKNOWN' || err.code === 'NETWORK_ERROR' || err.status >= 500);

/** Stale-version review: the latest saved lot and the fields this employee changed. */
interface Review { latest: ProductionLot; edited: Field[]; base: Values }

/**
 * Create a draft lot from a confirmed GRN item, or edit a draft lot.
 * The source item and lot number are never editable. The backend is the
 * authority on quantities: when it reports a conflict, the allocation shown
 * here is refreshed and the employee's input is kept.
 *
 * Stale version (someone else saved first): nothing is retried automatically.
 * The employee sees the latest saved values next to their own changes and
 * either discards their changes or applies them on top of the latest version
 * and then presses Save again. Only the fields they edited are sent, so a
 * change someone else made to another field is kept; the backend re-checks
 * the version (a further concurrent save is detected again) and the
 * quantity. A lot that has since been cancelled cannot be edited.
 */
export const LotFormModal: React.FC<Props> = ({ mode, initialItem = null, lot, onClose, onSaved }) => {
  const isEdit = mode === 'edit' && Boolean(lot);
  const [source, setSource] = useState<LotSource | null>(isEdit && lot ? lot : initialItem);
  const [alloc, setAlloc] = useState<Allocation | null>(isEdit && lot ? fromLot(lot) : initialItem ? fromItem(initialItem) : null);
  const [version, setVersion] = useState<number>(lot?.version ?? 0);
  const [planned, setPlanned] = useState(lot ? String(lot.planned_qty) : '');
  const [lotName, setLotName] = useState(lot?.lot_name ?? '');
  const [instructions, setInstructions] = useState(lot?.customer_instructions ?? '');
  const [remarks, setRemarks] = useState(lot?.remarks ?? '');
  const [errors, setErrors] = useState<string[]>([]);
  const [info, setInfo] = useState<string | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [closedLot, setClosedLot] = useState<ProductionLot | null>(null);
  const [saving, setSaving] = useState(false);
  /** Values the employee started editing from (the version they are editing). */
  const original = useRef<Values>(valuesOf(lot));

  // -- source picker (create without a preselected item) --------------------
  const [pickQuery, setPickQuery] = useState('');
  const [pickResults, setPickResults] = useState<AvailableGrnItem[]>([]);
  const [pickLoading, setPickLoading] = useState(false);
  const pickRequest = useRef(0);
  useEffect(() => {
    if (isEdit || source) return undefined;
    const id = ++pickRequest.current;
    setPickLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const res = await productionLotApi.availableItems({ q: pickQuery.trim(), allocation: 'open', page_size: 20 });
        if (id === pickRequest.current) setPickResults(res.data);
      } catch (err) {
        if (id === pickRequest.current) setErrors([errorMessage(err, 'Failed to load GRN items')]);
      } finally {
        if (id === pickRequest.current) setPickLoading(false);
      }
    }, pickQuery ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [pickQuery, source, isEdit]);

  const chooseItem = (item: AvailableGrnItem) => {
    setSource(item);
    setAlloc(fromItem(item));
    setErrors([]);
  };

  const refreshAllocation = async (): Promise<Allocation | null> => {
    if (isEdit && lot) {
      const res = await productionLotApi.get(lot.id);
      const next = fromLot(res.data);
      setAlloc(next);
      return next;
    }
    if (source) {
      const item = await productionLotApi.item(source.grn_item_id);
      if (item) {
        setSource(item);
        const next = fromItem(item);
        setAlloc(next);
        return next;
      }
    }
    return null;
  };

  const textValue = (v: string) => v.trim() || null;

  const validate = (max: number): string[] => {
    const problems: string[] = [];
    if (!source) problems.push('Select the source GRN item.');
    const q = qtyProblem(planned, max);
    if (q) problems.push(q);
    if (lotName.trim().length > LIMITS.lot_name) problems.push(`Lot name: at most ${LIMITS.lot_name} characters.`);
    if (instructions.trim().length > LIMITS.customer_instructions) {
      problems.push(`Customer instructions: at most ${LIMITS.customer_instructions.toLocaleString()} characters.`);
    }
    if (remarks.trim().length > LIMITS.remarks) problems.push(`Remarks: at most ${LIMITS.remarks} characters.`);
    return problems;
  };

  /** Current form values, normalised like the saved ones. */
  const current = (): Values => ({
    planned_qty: /^\d+$/.test(planned.trim()) ? Number(planned.trim()) : planned.trim(),
    lot_name: textValue(lotName),
    customer_instructions: textValue(instructions),
    remarks: textValue(remarks),
  });

  const editedFields = (): Field[] => {
    const now = current();
    return FIELDS.map((f) => f.key).filter((k) => now[k] !== original.current[k]);
  };

  /** Only the fields the employee changed relative to the version they are editing. */
  const changes = (): Omit<LotUpdatePayload, 'version'> => {
    const now = current();
    const diff: Record<string, unknown> = {};
    editedFields().forEach((k) => { diff[k] = now[k]; });
    return diff;
  };

  /** The lot is no longer a draft (e.g. cancelled meanwhile): it cannot be edited or restored here. */
  const showClosed = (latest: ProductionLot) => {
    setClosedLot(latest);
    setReview(null);
    setErrors([`Production lot ${latest.lot_number} has been ${latest.status.toLowerCase()} since you opened it, so it can no longer be edited. Your changes were not saved.`]);
  };

  const submit = async () => {
    setInfo(null);
    const problems = validate(alloc?.max ?? 0);
    setErrors(problems);
    if (problems.length || !source) return;
    setSaving(true);
    try {
      if (isEdit && lot) {
        const diff = changes();
        if (Object.keys(diff).length === 0) { onClose(); return; }
        const res = await productionLotApi.update(lot.id, { version, ...diff });
        onSaved(res.data);
      } else {
        const res = await productionLotApi.create({
          grn_item_id: source.grn_item_id,
          planned_qty: Number(planned.trim()),
          lot_name: textValue(lotName),
          customer_instructions: textValue(instructions),
          remarks: textValue(remarks),
        });
        onSaved(res.data);
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'INSUFFICIENT_AVAILABLE_QTY') {
        const next = await refreshAllocation().catch(() => null);
        setErrors([err.message]);
        if (next) setInfo(`The allocation shown has been refreshed: up to ${next.max.toLocaleString()} pieces can be allocated now. Your entries are kept — adjust the quantity and save again.`);
      } else if (err instanceof ApiError && err.code === 'STALE_VERSION' && lot) {
        const edited = editedFields();
        try {
          const res = await productionLotApi.get(lot.id);
          setAlloc(fromLot(res.data));
          if (res.data.status !== 'DRAFT') {
            showClosed(res.data);
          } else {
            setReview({ latest: res.data, edited, base: { ...original.current } });
            setErrors(['Someone else saved this lot after you opened it. Your changes have not been saved yet — review them against the latest saved version below.']);
          }
        } catch {
          setErrors(['Someone else saved this lot after you opened it. Your changes have not been saved. Close and reopen the lot to see the latest version.']);
        }
      } else if (err instanceof ApiError && err.code === 'LOT_NOT_DRAFT' && lot) {
        const res = await productionLotApi.get(lot.id).catch(() => null);
        if (res) {
          setAlloc(fromLot(res.data));
          showClosed(res.data);
        } else {
          setClosedLot(lot);
          setErrors([`${err.message}. Your changes were not saved.`]);
        }
      } else if (outcomeUnknown(err)) {
        setErrors([isEdit
          ? 'The server could not confirm whether your changes were saved. Close and reopen this lot to check its latest version before trying again.'
          : 'The server could not confirm whether the production lot was created. Check the Production Lots list for a new lot from this GRN item before trying again — trying again now could create a duplicate lot.']);
      } else {
        setErrors([errorMessage(err, 'Could not save the production lot')]);
      }
    } finally {
      setSaving(false);
    }
  };

  const setForm = (v: Values) => {
    setPlanned(v.planned_qty === null ? '' : String(v.planned_qty));
    setLotName((v.lot_name as string | null) ?? '');
    setInstructions((v.customer_instructions as string | null) ?? '');
    setRemarks((v.remarks as string | null) ?? '');
  };

  /** Throw away this employee's changes and continue from the latest saved version. */
  const loadLatest = () => {
    if (!review) return;
    const latestValues = valuesOf(review.latest);
    setForm(latestValues);
    original.current = latestValues;
    setVersion(review.latest.version);
    setReview(null);
    setErrors([]);
    setInfo('Latest saved values loaded.');
  };

  /**
   * Re-base this employee's edits on the latest version: fields they edited
   * keep their input, all other fields take the latest saved values. Nothing
   * is submitted — they review the form and press Save again.
   */
  const applyMine = () => {
    if (!review) return;
    const latestValues = valuesOf(review.latest);
    const mine = current();
    const merged: Values = { ...latestValues };
    review.edited.forEach((k) => { merged[k] = mine[k]; });
    setForm(merged);
    original.current = latestValues;
    setVersion(review.latest.version);
    setReview(null);
    setErrors([]);
    setInfo(`Your changes (${review.edited.map((k) => FIELDS.find((f) => f.key === k)?.label).join(', ')}) are now applied to version ${review.latest.version}; everything else shows the latest saved values. Review the form, then select “Save changes”.`);
  };

  const title = isEdit && lot ? `Edit production lot ${lot.lot_number}` : 'Create production lot';
  const plannedNum = /^\d+$/.test(planned.trim()) ? Number(planned.trim()) : null;

  return (
    <Modal isOpen onClose={saving ? () => undefined : onClose} title={title} size="lg">
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      {info && <div className="alert alert-info" role="status">{info}</div>}
      {review && (
        <div className="alert alert-warning stale-box" role="region" aria-label="Review changes against the latest version">
          <div>
            Latest saved version {review.latest.version}
            {review.latest.updated_by?.full_name ? `, saved by ${review.latest.updated_by.full_name}` : ''}.
          </div>
          <table className="stale-table" data-testid="stale-review">
            <thead>
              <tr><th scope="col">Field</th><th scope="col">When you opened</th><th scope="col">Latest saved</th><th scope="col">Your change</th></tr>
            </thead>
            <tbody>
              {FIELDS.map(({ key, label }) => {
                const latestValue = valuesOf(review.latest)[key];
                const edited = review.edited.includes(key);
                const changedByOthers = latestValue !== review.base[key];
                if (!edited && !changedByOthers) return null;
                return (
                  <tr key={key} data-field={key}>
                    <th scope="row">{label}</th>
                    <td>{show(key, review.base[key])}</td>
                    <td>{show(key, latestValue)}{changedByOthers ? <span className="cell-meta"> (changed)</span> : null}</td>
                    <td>{edited ? show(key, current()[key]) : <span className="cell-meta">not edited — latest kept</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="row-actions">
            <button type="button" className="btn btn-secondary btn-sm" onClick={loadLatest}>Discard my changes and load latest</button>
            {review.edited.length > 0 && (
              <button type="button" className="btn btn-primary btn-sm" onClick={applyMine}>Apply my changes to the latest version</button>
            )}
          </div>
        </div>
      )}

      <form onSubmit={(e) => { e.preventDefault(); submit(); }} noValidate>
        {closedLot && <div className="field-hint">This lot can no longer be edited. Close this window to see its current record.</div>}
        <fieldset className="form-section">
          <legend className="form-section-title">Source GRN item</legend>
          {!source && !isEdit && (
            <div className="source-picker">
              <label className="form-label required" htmlFor="lot-source-search">Find a confirmed GRN item</label>
              <input id="lot-source-search" type="search" className="form-control" autoComplete="off"
                placeholder="Paper/system GRN no., style or customer…" value={pickQuery}
                onChange={(e) => setPickQuery(e.target.value)} />
              <div className="source-options" role="listbox" aria-label="GRN items with quantity available">
                {pickLoading && <div className="field-hint">Loading…</div>}
                {!pickLoading && pickResults.length === 0 && (
                  <div className="field-hint">No confirmed GRN items with quantity available{pickQuery ? ' match this search' : ''}.</div>
                )}
                {pickResults.map((item) => (
                  <button type="button" role="option" aria-selected={false} key={item.grn_item_id}
                    className="source-option" onClick={() => chooseItem(item)}>
                    <GrnReference paper={item.paper_grn_number} system={item.grn_number} />
                    <span className="source-option-main">
                      <span className="mono-strong">{item.style_code}</span>
                      <span className="cell-meta">{item.customer_name}</span>
                    </span>
                    <span className="source-option-qty">{qty(item.available_qty)} of {qty(item.received_qty)} available</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {source && alloc && (
            <div className="source-summary" data-testid="lot-source">
              <dl className="detail-grid compact">
                <div><dt>Paper GRN</dt><dd><GrnReference paper={source.paper_grn_number} system={source.grn_number} /></dd></div>
                <div><dt>Received date</dt><dd>{formatDate(source.received_date)}</dd></div>
                <div><dt>Customer</dt><dd>{source.customer_name} <span className="cell-meta">({source.customer_code})</span></dd></div>
                <div><dt>Garment style</dt><dd><span className="mono-strong">{source.style_code}</span>{source.style_name ? ` — ${source.style_name}` : ''}</dd></div>
              </dl>
              <div className="qty-strip" aria-label="Allocation of this GRN item">
                <div><span className="qty-strip-label">Received</span><span className="qty-strip-value" data-testid="alloc-received">{qty(alloc.received)}</span></div>
                <div><span className="qty-strip-label">Allocated</span><span className="qty-strip-value" data-testid="alloc-allocated">{qty(alloc.allocated)}</span></div>
                <div><span className="qty-strip-label">Available</span><span className="qty-strip-value" data-testid="alloc-available">{qty(alloc.available)}</span></div>
                <AllocationBar allocated={alloc.allocated} received={alloc.received} />
              </div>
              <InactiveWarning source={source} />
              {!isEdit && !initialItem && (
                <button type="button" className="link-button" onClick={() => { setSource(null); setAlloc(null); }}>
                  Choose a different GRN item
                </button>
              )}
              {isEdit && <div className="field-hint">The source GRN item and lot number cannot be changed.</div>}
            </div>
          )}
        </fieldset>

        <fieldset className="form-section" disabled={!source || Boolean(review) || Boolean(closedLot)}>
          <legend className="form-section-title">Lot details</legend>
          <div className="form-grid">
            <div className="form-group">
              <label className="form-label required" htmlFor="lot-qty">Planned quantity (pcs)</label>
              <input id="lot-qty" name="planned_qty" className="form-control" inputMode="numeric" autoComplete="off"
                value={planned} onChange={(e) => setPlanned(e.target.value)}
                aria-describedby="lot-qty-hint" />
              <div className="field-hint" id="lot-qty-hint">
                {alloc ? `Up to ${alloc.max.toLocaleString()} pieces.` : 'Select the source first.'}
                {alloc && plannedNum !== null && plannedNum <= alloc.max && !isEdit
                  ? ` ${(alloc.available - plannedNum).toLocaleString()} will remain unallocated.` : ''}
              </div>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="lot-name">Lot name</label>
              <input id="lot-name" name="lot_name" className="form-control" maxLength={LIMITS.lot_name}
                value={lotName} onChange={(e) => setLotName(e.target.value)} />
            </div>
            <div className="form-group full-width">
              <label className="form-label" htmlFor="lot-instructions">Customer instructions</label>
              <textarea id="lot-instructions" name="customer_instructions" className="form-control" rows={4}
                maxLength={LIMITS.customer_instructions} value={instructions}
                onChange={(e) => setInstructions(e.target.value)} />
              <div className="field-hint">{instructions.length.toLocaleString()} / {LIMITS.customer_instructions.toLocaleString()}</div>
            </div>
            <div className="form-group full-width">
              <label className="form-label" htmlFor="lot-remarks">Remarks</label>
              <textarea id="lot-remarks" name="remarks" className="form-control" rows={2} maxLength={LIMITS.remarks}
                value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </div>
          </div>
        </fieldset>

        <div className="modal-footer modal-footer-flush">
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={saving}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving || !source || Boolean(review) || Boolean(closedLot)}>
            {saving ? 'Saving…' : isEdit ? 'Save changes' : 'Create lot'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
