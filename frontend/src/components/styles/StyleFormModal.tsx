import React, { useState } from 'react';
import { Modal } from '../common/Modal';
import { errorMessage } from '../../api/client';
import { styleApi } from '../../api/styleApi';
import { CustomerLookup, GarmentStyle, StylePayload } from '../../types';

interface StyleFormModalProps {
  onClose: () => void;
  /** Edit this style; omit to register a new one. */
  style?: GarmentStyle | null;
  customers: CustomerLookup[];
  /** Pre-select (and lock) the customer, e.g. when registering from a GRN. */
  fixedCustomerId?: number;
  /** Pre-fill the style number (e.g. what the user typed in a GRN line). */
  initialCode?: string;
  onSaved: (style: GarmentStyle, reused: boolean) => void;
  /** True while the customer list is still loading (no "no customers" message yet). */
  customersLoading?: boolean;
}

const MAX_CODE = 60;

/**
 * Register or edit a garment style. The style number is the customer's own
 * number: it is saved exactly as typed (outer spaces trimmed). Re-entering a
 * number that already exists for the customer (ignoring case and extra
 * spaces) returns the existing style instead of creating a duplicate.
 *
 * Mounted fresh each time it opens (keyed by the parent), so state is
 * initialised from props and never reset after the user starts typing.
 */
export const StyleFormModal: React.FC<StyleFormModalProps> = ({
  onClose, style, customers, fixedCustomerId, initialCode = '', onSaved, customersLoading = false,
}) => {
  const isEdit = Boolean(style);
  const [customerId, setCustomerId] = useState<number | ''>(style?.customer_id ?? fixedCustomerId ?? '');
  const [form, setForm] = useState({
    style_code: style?.style_code ?? initialCode,
    style_name: style?.style_name ?? '',
    garment_type: style?.garment_type ?? '',
    style_description: style?.style_description ?? '',
    fabric_spec: style?.fabric_spec ?? '',
    standard_unit_weight_kg: style?.standard_unit_weight_kg ?? '0.650',
  });
  const [errors, setErrors] = useState<string[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const codeLocked = Boolean(style?.in_use);
  const set = (field: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((prev) => ({ ...prev, [field]: e.target.value }));

  // Inactive customers are listed but cannot be picked for a new style (the
  // backend refuses them too); an existing style keeps showing its customer.
  const activeCount = customers.filter((c) => c.is_active).length;
  const noActiveCustomers = !customersLoading && !isEdit && !fixedCustomerId && activeCount === 0;

  const validate = () => {
    const problems: string[] = [];
    if (!customerId) problems.push('Select the customer.');
    const chosen = customers.find((c) => c.id === customerId);
    if (!isEdit && chosen && !chosen.is_active) problems.push('This customer is inactive. Reactivate it in Garment Customers first.');
    const code = form.style_code.trim();
    if (!code) problems.push('Style number is required.');
    if (code.length > MAX_CODE) problems.push(`Style number is at most ${MAX_CODE} characters.`);
    const weight = Number(form.standard_unit_weight_kg);
    if (!form.standard_unit_weight_kg || !Number.isFinite(weight) || weight <= 0 || weight >= 1000) {
      problems.push('Standard unit weight must be a number between 0 and 999.999 kg.');
    }
    return problems;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems = validate();
    setErrors(problems);
    if (problems.length) return;
    const payload: StylePayload = {
      style_code: form.style_code.trim(),
      style_name: form.style_name.trim() || null,
      garment_type: form.garment_type.trim() || null,
      style_description: form.style_description.trim() || null,
      fabric_spec: form.fabric_spec.trim() || null,
      standard_unit_weight_kg: form.standard_unit_weight_kg.trim(),
    };
    setIsSubmitting(true);
    try {
      if (style) {
        if (codeLocked || payload.style_code === style.style_code) delete payload.style_code;
        const res = await styleApi.update(style.id, payload);
        onSaved(res.data, false);
      } else {
        const res = await styleApi.create({ ...payload, customer_id: Number(customerId) });
        onSaved(res.data, Boolean(res.meta?.reused));
      }
      onClose();
    } catch (err) {
      setErrors([errorMessage(err, 'Could not save the style')]);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={isEdit ? `Edit style — ${style?.style_code}` : 'Register garment style'}>
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      {noActiveCustomers && (
        <div className="alert alert-info" role="status">
          {customers.length === 0
            ? 'No customers are registered yet. Register a customer in Garment Customers first.'
            : 'All customers are inactive. New styles can only be registered for an active customer — an administrator or merchandiser can reactivate the customer in Garment Customers.'}
        </div>
      )}
      <form onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <div className="form-group full-width">
            <label className="form-label required" htmlFor="sf-customer">Customer</label>
            <select id="sf-customer" name="customer_id" className="form-control" value={customerId}
              disabled={isEdit || Boolean(fixedCustomerId)}
              onChange={(e) => setCustomerId(e.target.value ? Number(e.target.value) : '')}>
              <option value="">{noActiveCustomers ? 'No active customers' : 'Select customer…'}</option>
              {customers.map((c) => (
                <option key={c.id} value={c.id} disabled={!c.is_active && c.id !== customerId}>
                  {c.company_name} ({c.code}){c.is_active ? '' : ' — inactive'}
                </option>
              ))}
            </select>
            {isEdit && <div className="field-hint">A style always stays with its customer.</div>}
            {!isEdit && !noActiveCustomers && activeCount < customers.length && (
              <div className="field-hint">Inactive customers are shown greyed out: new styles cannot be registered for them.</div>
            )}
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="sf-code">Customer style number</label>
            <input id="sf-code" name="style_code" className="form-control" autoComplete="off" spellCheck={false}
              maxLength={MAX_CODE} value={form.style_code} onChange={set('style_code')} disabled={codeLocked}
              placeholder="As printed on the customer's documents" />
            <div className="field-hint">
              {codeLocked
                ? 'Locked: this style is already on a goods received note.'
                : 'Saved exactly as typed. Case and extra spaces are ignored when checking for duplicates.'}
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="sf-name">Style name</label>
            <input id="sf-name" name="style_name" className="form-control" maxLength={150}
              value={form.style_name} onChange={set('style_name')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="sf-type">Garment type</label>
            <input id="sf-type" name="garment_type" className="form-control" maxLength={50}
              value={form.garment_type} onChange={set('garment_type')} placeholder="e.g. Denim jeans" />
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="sf-weight">Standard unit weight (kg)</label>
            <input id="sf-weight" name="standard_unit_weight_kg" className="form-control" inputMode="decimal"
              value={form.standard_unit_weight_kg} onChange={set('standard_unit_weight_kg')} />
          </div>
          <div className="form-group full-width">
            <label className="form-label" htmlFor="sf-desc">Description</label>
            <input id="sf-desc" name="style_description" className="form-control" maxLength={200}
              value={form.style_description} onChange={set('style_description')} />
          </div>
          <div className="form-group full-width">
            <label className="form-label" htmlFor="sf-fabric">Fabric specification</label>
            <input id="sf-fabric" name="fabric_spec" className="form-control" maxLength={150}
              value={form.fabric_spec} onChange={set('fabric_spec')} />
          </div>
        </div>
        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting || noActiveCustomers}>
            {isSubmitting ? 'Saving…' : isEdit ? 'Save changes' : 'Register style'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
