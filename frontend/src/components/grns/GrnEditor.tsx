import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, errorMessage } from '../../api/client';
import { grnApi } from '../../api/grnApi';
import { lookupApi, styleApi } from '../../api/styleApi';
import { useAuth } from '../../auth/AuthContext';
import { CustomerLookup, GarmentStyle, Grn, GrnPayload } from '../../types';
import { StyleFormModal } from '../styles/StyleFormModal';
import { GrnReference, GrnStatusBadge, normalizePaperGrn, paperGrnProblem } from './GrnStatusBadge';

interface GrnEditorProps {
  /** Existing draft; omit to create a new GRN. */
  grn?: Grn;
  onBack: () => void;
  onSaved: (grn: Grn) => void;
  /** Rendered under the header for existing drafts (confirm / cancel actions). */
  actions?: (state: { dirty: boolean; saving: boolean }) => React.ReactNode;
}

interface Line {
  key: number;
  id?: number;
  style_id: number | '';
  qty: string;
  remarks: string;
}

const MAX_QTY = 1_000_000;
const today = () => new Date().toLocaleDateString('en-CA'); // YYYY-MM-DD in local time

let lineKey = 0;
const newLine = (partial: Partial<Line> = {}): Line => ({ key: ++lineKey, style_id: '', qty: '', remarks: '', ...partial });

const linesFrom = (grn?: Grn): Line[] =>
  grn && grn.items.length
    ? grn.items.map((i) => newLine({ id: i.id, style_id: i.style_id, qty: String(i.received_qty), remarks: i.remarks ?? '' }))
    : [newLine()];

/** Quantity must be a whole number 1..1,000,000 (no decimals, signs or spaces). */
export const qtyProblem = (raw: string): string | null => {
  const text = raw.trim();
  if (!text) return 'Enter the quantity';
  if (!/^\d+$/.test(text)) return 'Whole pieces only';
  const value = Number(text);
  if (value < 1) return 'Must be at least 1';
  if (value > MAX_QTY) return `At most ${MAX_QTY.toLocaleString()}`;
  return null;
};

const lineErrorsOf = (err: ApiError): Record<string, string> | null => {
  const items = (err.errors as { items?: unknown } | null | undefined)?.items;
  return items && typeof items === 'object' && !Array.isArray(items) ? (items as Record<string, string>) : null;
};

export const GrnEditor: React.FC<GrnEditorProps> = ({ grn, onBack, onSaved, actions }) => {
  const { can } = useAuth();
  const [customers, setCustomers] = useState<CustomerLookup[] | null>(null); // active customers; null = loading
  const [styles, setStyles] = useState<GarmentStyle[]>([]);
  const [header, setHeader] = useState({
    paper_grn_number: grn?.paper_grn_number ?? '',
    customer_id: (grn?.customer_id ?? '') as number | '',
    received_date: grn?.received_date ?? today(),
    customer_reference: grn?.customer_reference ?? '',
    vehicle_number: grn?.vehicle_number ?? '',
    remarks: grn?.remarks ?? '',
  });
  const [lines, setLines] = useState<Line[]>(() => linesFrom(grn));
  const [errors, setErrors] = useState<string[]>([]);
  const [lineErrors, setLineErrors] = useState<Record<number, string>>({});
  const [info, setInfo] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [newStyleFor, setNewStyleFor] = useState<number | null>(null); // line key
  const initial = useRef(JSON.stringify({ header, lines: lines.map(({ key, ...rest }) => rest) }));

  useEffect(() => {
    lookupApi.customers(true).then((res) => setCustomers(res.data))
      .catch((err) => { setCustomers([]); setErrors([errorMessage(err, 'Failed to load customers')]); });
  }, []);

  // Active styles of the selected customer.
  useEffect(() => {
    if (!header.customer_id) { setStyles([]); return; }
    let live = true;
    styleApi.list({ customer_id: header.customer_id, status: 'active', page_size: 200 })
      .then((res) => { if (live) setStyles(res.data); })
      .catch((err) => { if (live) setErrors([errorMessage(err, 'Failed to load styles')]); });
    return () => { live = false; };
  }, [header.customer_id]);

  const dirty = JSON.stringify({ header, lines: lines.map(({ key, ...rest }) => rest) }) !== initial.current;

  // Styles already on the draft stay selectable (labelled) even if deactivated since.
  const styleOptions = useMemo(() => {
    const options = styles.map((s) => ({ id: s.id, label: s.style_name ? `${s.style_code} — ${s.style_name}` : s.style_code, inactive: false }));
    grn?.items.forEach((i) => {
      if (i.style_id && !options.some((o) => o.id === i.style_id) && grn.customer_id === header.customer_id) {
        options.push({ id: i.style_id, label: `${i.style_code ?? i.style_id} (inactive)`, inactive: true });
      }
    });
    return options;
  }, [styles, grn, header.customer_id]);

  const customerLabel = (id: number | '') => {
    const c = (customers ?? []).find((x) => x.id === id);
    return c ? `${c.company_name} (${c.code})` : grn && grn.customer_id === id ? `${grn.customer_name} (${grn.customer_code})` : '';
  };
  const selectableCustomers = useMemo(() => {
    const list = [...(customers ?? [])];
    if (grn && !list.some((c) => c.id === grn.customer_id)) {
      list.push({ id: grn.customer_id, code: grn.customer_code, company_name: `${grn.customer_name} (inactive)`, is_active: false });
    }
    return list;
  }, [customers, grn]);

  const setField = (field: keyof typeof header) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setHeader((h) => ({ ...h, [field]: e.target.value }));

  const changeCustomer = (value: string) => {
    const next = value ? Number(value) : '';
    const hasLines = lines.some((l) => l.style_id || l.qty.trim());
    setHeader((h) => ({ ...h, customer_id: next }));
    if (hasLines) {
      setLines([newLine()]);
      setInfo('Lines were cleared: styles belong to a single customer.');
    }
    setLineErrors({});
  };

  const updateLine = (key: number, patch: Partial<Line>) =>
    setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  const removeLine = (key: number) =>
    setLines((ls) => (ls.length > 1 ? ls.filter((l) => l.key !== key) : [newLine()]));

  const handleStyleRegistered = (style: GarmentStyle, reused: boolean) => {
    setStyles((list) => (list.some((s) => s.id === style.id) ? list : [...list, style]));
    const target = newStyleFor;
    const usedElsewhere = lines.find((l) => l.style_id === style.id && l.key !== target);
    if (usedElsewhere) {
      setInfo(`Style ${style.style_code} is already on this GRN; update that line instead.`);
    } else if (target !== null) {
      updateLine(target, { style_id: style.id });
      setInfo(reused ? `Style ${style.style_code} already existed and was selected.` : `Style ${style.style_code} registered and selected.`);
    }
    setNewStyleFor(null);
  };

  const validate = () => {
    const problems: string[] = [];
    const perLine: Record<number, string> = {};
    const paperProblem = paperGrnProblem(header.paper_grn_number);
    // Legacy drafts (no paper number yet) may still be saved without one; it is required to confirm.
    if (paperProblem && !(grn && !grn.paper_grn_number && !header.paper_grn_number.trim())) problems.push(paperProblem);
    if (!header.customer_id) problems.push('Select the customer.');
    if (!header.received_date) problems.push('Enter the received date.');
    else if (header.received_date > today()) problems.push('Received date cannot be in the future.');
    const filled = lines.filter((l) => l.style_id || l.qty.trim() || l.remarks.trim());
    const seen = new Set<number>();
    filled.forEach((l) => {
      if (!l.style_id) { perLine[l.key] = 'Select a style'; return; }
      if (seen.has(l.style_id)) { perLine[l.key] = 'This style is already on another line'; return; }
      seen.add(l.style_id);
      const q = qtyProblem(l.qty);
      if (q) perLine[l.key] = q;
    });
    if (Object.keys(perLine).length) problems.push('Fix the highlighted lines.');
    return { problems, perLine, filled };
  };

  const handleSave = async () => {
    setInfo(null);
    const { problems, perLine, filled } = validate();
    setErrors(problems);
    setLineErrors(perLine);
    if (problems.length) return;
    const paper = normalizePaperGrn(header.paper_grn_number);
    const payload: GrnPayload = {
      ...(paper ? { paper_grn_number: paper } : {}),
      customer_id: Number(header.customer_id),
      received_date: header.received_date,
      customer_reference: header.customer_reference.trim() || null,
      vehicle_number: header.vehicle_number.trim() || null,
      remarks: header.remarks.trim() || null,
      items: filled.map((l) => ({
        ...(l.id ? { id: l.id } : {}),
        style_id: Number(l.style_id),
        received_qty: Number(l.qty.trim()),
        remarks: l.remarks.trim() || null,
      })),
    };
    setSaving(true);
    try {
      const res = grn
        ? await grnApi.updateDraft(grn.id, { ...payload, version: grn.version })
        : await grnApi.createDraft(payload);
      onSaved(res.data);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'STALE_VERSION') {
        setErrors(['Someone else changed this GRN after you opened it. Reload it to see the latest version (your edits here are not saved).']);
      } else if (err instanceof ApiError && lineErrorsOf(err)) {
        // Map server line errors (by index among submitted lines) back to rows.
        const mapped: Record<number, string> = {};
        Object.entries(lineErrorsOf(err) ?? {}).forEach(([idx, msg]) => {
          const line = filled[Number(idx)];
          if (line) mapped[line.key] = msg;
        });
        setLineErrors(mapped);
        setErrors([err.message]);
      } else {
        setErrors([errorMessage(err, 'Could not save the GRN')]);
      }
    } finally {
      setSaving(false);
    }
  };

  const handleBack = () => {
    if (dirty && !window.confirm('Discard unsaved changes to this GRN?')) return;
    onBack();
  };

  const totalQty = lines.reduce((sum, l) => sum + (qtyProblem(l.qty) ? 0 : Number(l.qty.trim())), 0);
  const canRegisterStyle = can('styles:write') && Boolean(header.customer_id);

  return (
    <div>
      <div className="page-header">
        <div>
          <button type="button" className="link-button" onClick={handleBack}>← Goods Received Notes</button>
          <h1 className="page-title" style={{ display: 'flex', gap: '0.6rem', alignItems: 'center' }}>
            {grn ? <GrnReference paper={grn.paper_grn_number} system={grn.grn_number} inline /> : 'New goods received note'}
            {grn && <GrnStatusBadge status={grn.status} />}
            {dirty && <span className="badge badge-neutral">Unsaved changes</span>}
          </h1>
          <p className="page-description">
            {grn
              ? (grn.paper_grn_number
                ? 'Draft — edit freely, then confirm to lock it.'
                : 'Draft recorded before paper GRN numbers were captured — enter the paper GRN number before confirming.')
              : 'A system GRN number is also assigned automatically when the draft is first saved.'}
          </p>
        </div>
        <div className="row-actions">
          <button type="button" className="btn btn-primary" onClick={handleSave} disabled={saving || (Boolean(grn) && !dirty)}>
            {saving ? 'Saving…' : 'Save draft'}
          </button>
          {actions?.({ dirty, saving })}
        </div>
      </div>

      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      {info && <div className="alert alert-info" role="status">{info}</div>}
      {customers !== null && customers.length === 0 && !grn && (
        <div className="alert alert-info" role="status">
          No active customers are available. Goods can only be received for an active customer — an
          administrator or merchandiser can reactivate the customer in Garment Customers.
        </div>
      )}

      <div className="card" style={{ padding: '1.25rem', marginBottom: '1rem' }}>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required" htmlFor="grn-paper">Paper GRN Number</label>
            <input id="grn-paper" name="paper_grn_number" className="form-control mono-input" autoComplete="off"
              spellCheck={false} maxLength={60} value={header.paper_grn_number} onChange={setField('paper_grn_number')} />
            <div className="field-hint">Enter the preprinted GRN number from the physical GRN book.</div>
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="grn-customer">Customer</label>
            <select id="grn-customer" name="customer_id" className="form-control" value={header.customer_id}
              onChange={(e) => changeCustomer(e.target.value)}>
              <option value="">Select customer…</option>
              {selectableCustomers.map((c) => <option key={c.id} value={c.id}>{customerLabel(c.id) || c.company_name}</option>)}
            </select>
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="grn-date">Received date</label>
            <input id="grn-date" name="received_date" type="date" className="form-control" max={today()}
              value={header.received_date} onChange={setField('received_date')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="grn-ref">Customer reference / delivery note</label>
            <input id="grn-ref" name="customer_reference" className="form-control" maxLength={60}
              value={header.customer_reference} onChange={setField('customer_reference')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="grn-vehicle">Vehicle number</label>
            <input id="grn-vehicle" name="vehicle_number" className="form-control" maxLength={30}
              value={header.vehicle_number} onChange={setField('vehicle_number')} />
          </div>
          <div className="form-group full-width">
            <label className="form-label" htmlFor="grn-remarks">Remarks</label>
            <textarea id="grn-remarks" name="remarks" className="form-control" rows={2} maxLength={500}
              value={header.remarks} onChange={setField('remarks')} />
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <strong>Received styles</strong>
          <span className="field-hint">{lines.filter((l) => l.style_id).length} line(s) · {totalQty.toLocaleString()} pcs</span>
        </div>
        <div className="table-responsive">
          <table className="data-table grn-lines">
            <thead>
              <tr>
                <th style={{ width: '40px' }}>#</th>
                <th>Customer style number</th>
                <th style={{ width: '150px' }}>Quantity (pcs)</th>
                <th>Line remarks</th>
                <th style={{ width: '90px' }} />
              </tr>
            </thead>
            <tbody>
              {lines.map((line, index) => {
                const used = new Set(lines.filter((l) => l.key !== line.key && l.style_id).map((l) => l.style_id));
                const problem = lineErrors[line.key];
                return (
                  <tr key={line.key} data-testid="grn-line">
                    <td>{index + 1}</td>
                    <td>
                      <div style={{ display: 'flex', gap: '0.4rem' }}>
                        <select className={`form-control ${problem ? 'is-invalid' : ''}`} aria-label={`Style for line ${index + 1}`}
                          value={line.style_id} disabled={!header.customer_id}
                          onChange={(e) => updateLine(line.key, { style_id: e.target.value ? Number(e.target.value) : '' })}>
                          <option value="">{header.customer_id ? 'Select style…' : 'Select the customer first'}</option>
                          {styleOptions.map((o) => (
                            <option key={o.id} value={o.id} disabled={used.has(o.id) || (o.inactive && line.style_id !== o.id)}>
                              {o.label}{used.has(o.id) ? ' (already added)' : ''}
                            </option>
                          ))}
                        </select>
                        {canRegisterStyle && (
                          <button type="button" className="btn btn-secondary btn-sm" title="Register a style not in the list"
                            onClick={() => setNewStyleFor(line.key)}>+ New</button>
                        )}
                      </div>
                      {problem && <div className="field-error">{problem}</div>}
                    </td>
                    <td>
                      <input className="form-control" inputMode="numeric" aria-label={`Quantity for line ${index + 1}`}
                        value={line.qty} onChange={(e) => updateLine(line.key, { qty: e.target.value })} />
                    </td>
                    <td>
                      <input className="form-control" maxLength={255} aria-label={`Remarks for line ${index + 1}`}
                        value={line.remarks} onChange={(e) => updateLine(line.key, { remarks: e.target.value })} />
                    </td>
                    <td>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => removeLine(line.key)}
                        aria-label={`Remove line ${index + 1}`}>Remove</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div style={{ padding: '0.75rem 1rem' }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setLines((ls) => [...ls, newLine()])}
            disabled={!header.customer_id || lines.length >= 200}>+ Add line</button>
        </div>
      </div>

      {newStyleFor !== null && header.customer_id && (
        <StyleFormModal key={`new-style-${newStyleFor}`} customers={customers ?? []} fixedCustomerId={Number(header.customer_id)}
          onClose={() => setNewStyleFor(null)} onSaved={handleStyleRegistered} />
      )}
    </div>
  );
};
