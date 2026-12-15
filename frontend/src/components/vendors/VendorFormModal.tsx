import React, { useState } from 'react';
import { Vendor } from '../../types';
import { Modal } from '../common/Modal';

interface VendorFormModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (data: Partial<Vendor>) => Promise<void>;
  initialData?: Vendor | null;
}

export const VendorFormModal: React.FC<VendorFormModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  initialData,
}) => {
  const [formData, setFormData] = useState<Partial<Vendor>>({
    code: initialData?.code || '',
    company_name: initialData?.company_name || '',
    contact_person: initialData?.contact_person || '',
    email: initialData?.email || '',
    phone: initialData?.phone || '',
    address: initialData?.address || '',
    tax_number: initialData?.tax_number || '',
    payment_terms_days: initialData?.payment_terms_days ?? 30,
    is_active: initialData?.is_active ?? true,
  });

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    const { name, value, type } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]:
        type === 'number'
          ? Number(value)
          : type === 'checkbox'
          ? (e.target as HTMLInputElement).checked
          : value,
    }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      await onSubmit(formData);
      onClose();
    } catch (err: any) {
      setError(err.message || 'Failed to save vendor');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={initialData ? `Edit Vendor: ${initialData.code}` : 'Register Chemical Supplier'}
    >
      {error && <div className="alert alert-danger">{error}</div>}
      <form onSubmit={handleSubmit}>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required">Vendor Code</label>
            <input
              type="text"
              name="code"
              className="form-control"
              required
              disabled={!!initialData}
              placeholder="e.g. VEND-ARCHROMA-01"
              value={formData.code}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label required">Supplier Company Name</label>
            <input
              type="text"
              name="company_name"
              className="form-control"
              required
              placeholder="e.g. Archroma Specialty Chemicals"
              value={formData.company_name}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Contact Person</label>
            <input
              type="text"
              name="contact_person"
              className="form-control"
              placeholder="e.g. Sales Director"
              value={formData.contact_person || ''}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Email Address</label>
            <input
              type="email"
              name="email"
              className="form-control"
              placeholder="sales@archroma.example.com"
              value={formData.email || ''}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Phone Number</label>
            <input
              type="text"
              name="phone"
              className="form-control"
              placeholder="+41-22-998877"
              value={formData.phone || ''}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Tax / VAT ID</label>
            <input
              type="text"
              name="tax_number"
              className="form-control"
              placeholder="e.g. CHE-889922"
              value={formData.tax_number || ''}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Payment Terms (Days)</label>
            <input
              type="number"
              name="payment_terms_days"
              className="form-control"
              min="0"
              value={formData.payment_terms_days}
              onChange={handleChange}
            />
          </div>

          <div className="form-group full-width">
            <label className="form-label required">Physical / Billing Address</label>
            <textarea
              name="address"
              className="form-control"
              required
              rows={3}
              placeholder="Industrial Park Sector B, Switzerland..."
              value={formData.address}
              onChange={handleChange}
            />
          </div>
        </div>

        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving...' : initialData ? 'Update Vendor' : 'Create Vendor'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
