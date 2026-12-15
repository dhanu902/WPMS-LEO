import React, { useState, useEffect } from 'react';
import { ChemicalItem } from '../../types';
import { chemicalApi } from '../../api/chemicalApi';
import { Modal } from '../common/Modal';

interface ChemicalFormModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (data: Partial<ChemicalItem>) => Promise<void>;
  initialData?: ChemicalItem | null;
}

export const ChemicalFormModal: React.FC<ChemicalFormModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  initialData,
}) => {
  const [categories, setCategories] = useState<string[]>([]);
  const [formData, setFormData] = useState<Partial<ChemicalItem>>({
    code: initialData?.code || '',
    name: initialData?.name || '',
    category: initialData?.category || 'ENZYME',
    uom: initialData?.uom || 'KG',
    hazard_class: initialData?.hazard_class || '',
    reorder_level: initialData?.reorder_level || '0.0000',
    current_stock_total: initialData?.current_stock_total || '0.0000',
    moving_avg_unit_cost: initialData?.moving_avg_unit_cost || '0.0000',
    is_active: initialData?.is_active ?? true,
  });

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    chemicalApi.getCategories().then((res) => {
      if (res.data) setCategories(res.data);
    }).catch(console.error);
  }, []);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value, type } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]:
        type === 'checkbox'
          ? (e.target as HTMLInputElement).checked
          : value,
    }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      // Send only settable fields
      const payload: Partial<ChemicalItem> = {
        code: formData.code,
        name: formData.name,
        category: formData.category,
        uom: formData.uom,
        hazard_class: formData.hazard_class,
        reorder_level: formData.reorder_level,
        is_active: formData.is_active,
      };
      await onSubmit(payload);
      onClose();
    } catch (err: any) {
      setError(err.message || 'Failed to save chemical item');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={initialData ? `Edit Chemical: ${initialData.code}` : 'Register Chemical / Auxiliary'}
    >
      {error && <div className="alert alert-danger">{error}</div>}
      <form onSubmit={handleSubmit}>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required">Item Code</label>
            <input
              type="text"
              name="code"
              className="form-control"
              required
              disabled={!!initialData}
              placeholder="e.g. CHEM-ENZ-ACID-01"
              value={formData.code}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label required">Product / Commercial Name</label>
            <input
              type="text"
              name="name"
              className="form-control"
              required
              placeholder="e.g. Acid Cellulase Bio-Denim 500"
              value={formData.name}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label required">Chemical Category</label>
            <select
              name="category"
              className="form-control"
              required
              value={formData.category}
              onChange={handleChange}
            >
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>

          <div className="form-group">
            <label className="form-label required">Unit of Measure (UOM)</label>
            <select
              name="uom"
              className="form-control"
              required
              value={formData.uom}
              onChange={handleChange}
            >
              <option value="KG">Kilograms (KG)</option>
              <option value="LITER">Liters (L)</option>
              <option value="GRAM">Grams (G)</option>
              <option value="MTR">Meters (MTR)</option>
              <option value="CAN">Cans / Drums</option>
            </select>
          </div>

          <div className="form-group">
            <label className="form-label">Hazard / Safety Class</label>
            <input
              type="text"
              name="hazard_class"
              className="form-control"
              placeholder="e.g. Class 8 Corrosive / Irritant"
              value={formData.hazard_class || ''}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Reorder Level Threshold</label>
            <input
              type="number"
              name="reorder_level"
              className="form-control"
              min="0"
              step="0.01"
              value={formData.reorder_level}
              onChange={handleChange}
            />
          </div>

          {/* Read-Only System Managed Stock & Valuation Fields (Requirement 3) */}
          <div className="form-group">
            <label className="form-label">Current Stock Balance (Read-Only)</label>
            <input
              type="text"
              className="form-control"
              readOnly
              disabled
              style={{ backgroundColor: 'var(--bg-subtle)', cursor: 'not-allowed' }}
              value={`${formData.current_stock_total ?? '0.0000'} ${formData.uom || ''}`}
            />
            <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
              Managed exclusively via stock movements (Phase 4)
            </span>
          </div>

          <div className="form-group">
            <label className="form-label">Moving Average Unit Cost (Read-Only)</label>
            <input
              type="text"
              className="form-control"
              readOnly
              disabled
              style={{ backgroundColor: 'var(--bg-subtle)', cursor: 'not-allowed' }}
              value={`$${formData.moving_avg_unit_cost ?? '0.0000'}`}
            />
            <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
              Calculated via inventory receipts & issues (WAVCO)
            </span>
          </div>
        </div>

        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving...' : initialData ? 'Update Chemical' : 'Create Chemical'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
