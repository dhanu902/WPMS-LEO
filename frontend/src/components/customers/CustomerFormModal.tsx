import React, { useState } from 'react';
import { errorMessage } from '../../api/client';
import { Customer, CustomerCreatePayload, CustomerUpdatePayload } from '../../types';
import { Modal } from '../common/Modal';

interface CustomerFormModalProps {
  onClose: () => void;
  /** Customer to edit (its saved values fill the form); omit to register a new one. */
  customer?: Customer | null;
  onCreate: (payload: CustomerCreatePayload) => Promise<void>;
  /** Called only with the fields the user actually changed. */
  onUpdate: (id: number, changes: CustomerUpdatePayload) => Promise<void>;
  /** Shown when the user saves without changing anything. */
  onNoChanges?: () => void;
}

type FormValues = {
  code: string;
  company_name: string;
  contact_person: string;
  email: string;
  phone: string;
  billing_address: string;
  tax_number: string;
  payment_terms_days: string;
  credit_limit: string;
};

const LIMITS = { code: 20, company_name: 150, contact_person: 100, email: 120, phone: 30, tax_number: 50, billing_address: 1000 };
const EMAIL_RE = /^[\w.-]+@[\w.-]+\.\w+$/;
const MAX_TERMS = 3650;

const fromCustomer = (c?: Customer | null): FormValues => ({
  code: c?.code ?? '',
  company_name: c?.company_name ?? '',
  contact_person: c?.contact_person ?? '',
  email: c?.email ?? '',
  phone: c?.phone ?? '',
  billing_address: c?.billing_address ?? '',
  tax_number: c?.tax_number ?? '',
  payment_terms_days: String(c?.payment_terms_days ?? 30),
  credit_limit: c?.credit_limit ?? '0.00',
});

/** "5000" / "5000.5" / "005000.50" -> "5000.00" / "5000.50" (exact, no floating point). */
const money = (raw: string): string => {
  const text = raw.trim();
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(text);
  if (!m) return text; // invalid: validation reports it
  const whole = m[1].replace(/^0+(?=\d)/, '');
  return `${whole}.${(m[2] ?? '').padEnd(2, '0')}`;
};

/** The value the backend would store for each field (used to detect real changes). */
const normalise = (v: FormValues) => ({
  company_name: v.company_name.trim().replace(/\s+/g, ' '),
  contact_person: v.contact_person.trim() || null,
  email: v.email.trim() || null,
  phone: v.phone.trim() || null,
  billing_address: v.billing_address.trim(),
  tax_number: v.tax_number.trim() || null,
  payment_terms_days: Number(v.payment_terms_days.trim()),
  credit_limit: money(v.credit_limit),
});

const validate = (v: FormValues, creating: boolean): string[] => {
  const problems: string[] = [];
  if (creating) {
    const code = v.code.trim();
    if (!code) problems.push('Customer code is required.');
    else if (code.length > LIMITS.code || /\s/.test(code)) problems.push(`Customer code: up to ${LIMITS.code} characters, no spaces.`);
  }
  if (!v.company_name.trim()) problems.push('Company name is required.');
  if (!v.billing_address.trim()) problems.push('Billing address is required.');
  (['company_name', 'contact_person', 'email', 'phone', 'tax_number', 'billing_address'] as const).forEach((f) => {
    if (v[f].trim().length > LIMITS[f]) problems.push(`${f.replace('_', ' ')}: at most ${LIMITS[f]} characters.`);
  });
  if (v.email.trim() && !EMAIL_RE.test(v.email.trim())) problems.push('Enter a valid email address.');
  const terms = v.payment_terms_days.trim();
  if (!/^\d+$/.test(terms) || Number(terms) > MAX_TERMS) problems.push(`Payment terms: whole days from 0 to ${MAX_TERMS}.`);
  const limit = v.credit_limit.trim();
  if (!/^\d+(\.\d{1,2})?$/.test(limit)) problems.push('Credit limit: a non-negative amount with at most 2 decimals.');
  else if (Number(limit) > 999999999999.99) problems.push('Credit limit is too large.');
  return problems;
};

/**
 * Register or edit a customer.
 *
 * Mounted fresh for each opening (the parent passes a `key`), so the fields
 * always start from the selected customer's saved values and never show
 * another customer's or default values. On edit, only changed fields are
 * sent; the code and the active status are not editable here.
 */
export const CustomerFormModal: React.FC<CustomerFormModalProps> = ({
  onClose, customer, onCreate, onUpdate, onNoChanges,
}) => {
  const isEdit = Boolean(customer);
  const [initial] = useState<FormValues>(() => fromCustomer(customer));
  const [values, setValues] = useState<FormValues>(initial);
  const [errors, setErrors] = useState<string[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const set = (field: keyof FormValues) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setValues((prev) => ({ ...prev, [field]: e.target.value }));

  const changes = (): CustomerUpdatePayload => {
    const before = normalise(initial);
    const after = normalise(values);
    const diff: Record<string, unknown> = {};
    (Object.keys(after) as (keyof typeof after)[]).forEach((k) => {
      if (after[k] !== before[k]) diff[k] = after[k];
    });
    return diff as CustomerUpdatePayload;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems = validate(values, !isEdit);
    setErrors(problems);
    if (problems.length) return;
    setIsSubmitting(true);
    try {
      if (customer) {
        const diff = changes();
        if (Object.keys(diff).length === 0) {
          onNoChanges?.();
        } else {
          await onUpdate(customer.id, diff);
        }
      } else {
        const v = normalise(values);
        await onCreate({ ...v, code: values.code.trim().toUpperCase() } as CustomerCreatePayload);
      }
      onClose();
    } catch (err) {
      setErrors([errorMessage(err, 'Failed to save customer')]);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose}
      title={customer ? `Edit Customer: ${customer.code}` : 'Register Garment Manufacturer'}>
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      {customer && (
        <div className="field-hint" style={{ marginBottom: '1rem' }}>
          Status:{' '}
          <span className={`badge ${customer.is_active ? 'status-success' : 'status-inactive'}`}>
            {customer.is_active ? 'Active' : 'Inactive'}
          </span>{' '}
          — change it with the Activate / Deactivate action in the customer list.
        </div>
      )}
      <form onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required" htmlFor="cf-code">Customer Code</label>
            <input id="cf-code" name="code" className="form-control" maxLength={LIMITS.code}
              disabled={isEdit} placeholder="e.g. CUST-APEX-01" value={values.code} onChange={set('code')} />
            {isEdit && <div className="field-hint">The customer code cannot be changed.</div>}
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="cf-company">Company Name</label>
            <input id="cf-company" name="company_name" className="form-control" maxLength={LIMITS.company_name}
              placeholder="e.g. Apex Garments Export Ltd" value={values.company_name} onChange={set('company_name')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="cf-contact">Contact Person</label>
            <input id="cf-contact" name="contact_person" className="form-control" maxLength={LIMITS.contact_person}
              value={values.contact_person} onChange={set('contact_person')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="cf-email">Email Address</label>
            <input id="cf-email" name="email" type="email" className="form-control" maxLength={LIMITS.email}
              value={values.email} onChange={set('email')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="cf-phone">Phone Number</label>
            <input id="cf-phone" name="phone" className="form-control" maxLength={LIMITS.phone}
              value={values.phone} onChange={set('phone')} />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="cf-tax">Tax / VAT ID</label>
            <input id="cf-tax" name="tax_number" className="form-control" maxLength={LIMITS.tax_number}
              value={values.tax_number} onChange={set('tax_number')} />
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="cf-terms">Payment Terms (Days)</label>
            <input id="cf-terms" name="payment_terms_days" className="form-control" inputMode="numeric"
              value={values.payment_terms_days} onChange={set('payment_terms_days')} />
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="cf-credit">Credit Limit</label>
            <input id="cf-credit" name="credit_limit" className="form-control" inputMode="decimal"
              value={values.credit_limit} onChange={set('credit_limit')} />
          </div>
          <div className="form-group full-width">
            <label className="form-label required" htmlFor="cf-address">Billing Address</label>
            <textarea id="cf-address" name="billing_address" className="form-control" rows={3}
              maxLength={LIMITS.billing_address} value={values.billing_address} onChange={set('billing_address')} />
          </div>
        </div>
        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving...' : isEdit ? 'Update Customer' : 'Create Customer'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
