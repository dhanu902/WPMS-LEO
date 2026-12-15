import React, { useState, useEffect } from 'react';
import { ProcessDefinition } from '../../types';
import { processApi } from '../../api/processApi';
import { Modal } from '../common/Modal';

interface ProcessFormModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (data: Partial<ProcessDefinition>) => Promise<void>;
  initialData?: ProcessDefinition | null;
}

export const ProcessFormModal: React.FC<ProcessFormModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  initialData,
}) => {
  const [categories, setCategories] = useState<string[]>([]);
  const [formData, setFormData] = useState<Partial<ProcessDefinition>>({
    code: initialData?.code || '',
    name: initialData?.name || '',
    category: initialData?.category || 'WASHING',
    standard_duration_minutes: initialData?.standard_duration_minutes ?? 30,
    standard_liquor_ratio: initialData?.standard_liquor_ratio || '1:5',
    standard_temp_celsius: initialData?.standard_temp_celsius ?? '50',
    is_active: initialData?.is_active ?? true,
  });

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    processApi.getCategories().then((res) => {
      if (res.data) setCategories(res.data);
    }).catch(console.error);
  }, []);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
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
      setError(err.message || 'Failed to save process definition');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={initialData ? `Edit Process: ${initialData.code}` : 'Define Washing / Finishing Process'}
    >
      {error && <div className="alert alert-danger">{error}</div>}
      <form onSubmit={handleSubmit}>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required">Process Code</label>
            <input
              type="text"
              name="code"
              className="form-control"
              required
              disabled={!!initialData}
              placeholder="e.g. WASH-BIO-STONE"
              value={formData.code}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label required">Process Name</label>
            <input
              type="text"
              name="name"
              className="form-control"
              required
              placeholder="e.g. Bio-Stone Enzyme Abrasion"
              value={formData.name}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label required">Process Stage / Category</label>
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
            <label className="form-label">Standard Duration (Minutes)</label>
            <input
              type="number"
              name="standard_duration_minutes"
              className="form-control"
              min="1"
              value={formData.standard_duration_minutes}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Standard Liquor Ratio</label>
            <input
              type="text"
              name="standard_liquor_ratio"
              className="form-control"
              placeholder="e.g. 1:5 or 1:7"
              value={formData.standard_liquor_ratio}
              onChange={handleChange}
            />
          </div>

          <div className="form-group">
            <label className="form-label">Target Temperature (°C)</label>
            <input
              type="number"
              name="standard_temp_celsius"
              className="form-control"
              min="0"
              max="150"
              step="0.5"
              value={formData.standard_temp_celsius ?? ''}
              onChange={handleChange}
            />
          </div>
        </div>

        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving...' : initialData ? 'Update Process' : 'Create Process'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
