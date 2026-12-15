import React, { useEffect, useState } from 'react';
import { Machine } from '../../types';
import { Modal } from '../common/Modal';

interface MachineFormModalProps {
    isOpen: boolean;
    onClose: () => void;
    onSubmit: (data: Partial<Machine>) => Promise<void>;
    /** Pass a machine to edit it; leave null/undefined to register a new one. */
    machine?: Machine | null;
}

type MachineFormState = {
    code: string;
    name: string;
    machine_type: string;
    max_capacity_kg: string;
    water_flow_rate_lpm: string;
    is_operational: boolean;
};

const EMPTY_FORM: MachineFormState = {
    code: '',
    name: '',
    machine_type: 'INDUSTRIAL_WASHER',
    max_capacity_kg: '100',
    water_flow_rate_lpm: '50',
    is_operational: true,
};

const toFormState = (machine: Machine): MachineFormState => ({
    code: machine.code,
    name: machine.name,
    machine_type: machine.machine_type,
    max_capacity_kg: machine.max_capacity_kg ?? '',
    water_flow_rate_lpm: machine.water_flow_rate_lpm ?? '0',
    is_operational: machine.is_operational,
});

/** Compare decimals as numbers so "100" and "100.00" count as unchanged. */
const sameDecimal = (a: string, b: string) => Number(a) === Number(b);

/**
 * Build the PUT payload: only fields that actually changed.
 * The backend rejects `id`/`code` and any unknown field, so those are never sent.
 */
const buildUpdatePayload = (
    original: Machine,
    form: MachineFormState
): Partial<Machine> => {
    const payload: Partial<Machine> = {};

    if (form.name.trim() !== original.name) payload.name = form.name.trim();
    if (form.machine_type.trim() !== original.machine_type) {
        payload.machine_type = form.machine_type.trim();
    }
    if (!sameDecimal(form.max_capacity_kg, original.max_capacity_kg)) {
        payload.max_capacity_kg = form.max_capacity_kg;
    }
    if (!sameDecimal(form.water_flow_rate_lpm, original.water_flow_rate_lpm ?? '0')) {
        payload.water_flow_rate_lpm = form.water_flow_rate_lpm;
    }
    if (form.is_operational !== original.is_operational) {
        payload.is_operational = form.is_operational;
    }

    return payload;
};

export const MachineFormModal: React.FC<MachineFormModalProps> = ({
    isOpen,
    onClose,
    onSubmit,
    machine,
}) => {
    const isEditMode = Boolean(machine);

    const [formData, setFormData] = useState<MachineFormState>(EMPTY_FORM);
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // Reload the form every time the modal opens, for whichever machine was chosen.
    useEffect(() => {
        if (isOpen) {
            setFormData(machine ? toFormState(machine) : EMPTY_FORM);
            setError(null);
        }
    }, [isOpen, machine]);

    const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const { name, value } = e.target;
        setFormData((prev) => ({ ...prev, [name]: value }));
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError(null);

        let payload: Partial<Machine>;
        if (machine) {
            payload = buildUpdatePayload(machine, formData);
            if (Object.keys(payload).length === 0) {
                onClose(); // nothing changed – no request needed
                return;
            }
        } else {
            payload = {
                ...formData,
                code: formData.code.trim(),
                name: formData.name.trim(),
                machine_type: formData.machine_type.trim(),
            };
        }

        setIsSubmitting(true);
        try {
            await onSubmit(payload);
            onClose();
        } catch (err: any) {
            setError(
                err.message ||
                    (isEditMode ? 'Failed to update machine' : 'Failed to register machine')
            );
        } finally {
            setIsSubmitting(false);
        }
    };

    return (
        <Modal
            isOpen={isOpen}
            onClose={onClose}
            title={isEditMode ? `Edit Machine — ${machine?.code}` : 'Register Plant Machine'}
        >
            {error && <div className="alert alert-danger">{error}</div>}

            <form onSubmit={handleSubmit}>
                <div className="form-grid">
                    <div className="form-group">
                        <label className="form-label required">Machine Code</label>
                        <input
                            type="text"
                            name="code"
                            className="form-control"
                            required={!isEditMode}
                            disabled={isEditMode}
                            style={
                                isEditMode
                                    ? { background: 'var(--bg-subtle)', color: 'var(--text-muted)', cursor: 'not-allowed' }
                                    : undefined
                            }
                            value={formData.code}
                            onChange={handleChange}
                            placeholder="e.g. TEST-UI-MCH-001"
                        />
                        {isEditMode && (
                            <small style={{ color: 'var(--text-muted)' }}>
                                Machine code cannot be changed after registration.
                            </small>
                        )}
                    </div>

                    <div className="form-group">
                        <label className="form-label required">Machine Name</label>
                        <input
                            type="text"
                            name="name"
                            className="form-control"
                            required
                            maxLength={100}
                            value={formData.name}
                            onChange={handleChange}
                            placeholder="e.g. Industrial Washing Machine 01"
                        />
                    </div>

                    <div className="form-group">
                        <label className="form-label required">Machine Type</label>
                        <input
                            type="text"
                            name="machine_type"
                            className="form-control"
                            required
                            maxLength={50}
                            value={formData.machine_type}
                            onChange={handleChange}
                        />
                    </div>

                    <div className="form-group">
                        <label className="form-label required">Maximum Capacity (KG)</label>
                        <input
                            type="number"
                            name="max_capacity_kg"
                            className="form-control"
                            required
                            min="0.01"
                            max="999999.99"
                            step="0.01"
                            value={formData.max_capacity_kg}
                            onChange={handleChange}
                        />
                    </div>

                    <div className="form-group">
                        <label className="form-label">Water Flow Rate (L/min)</label>
                        <input
                            type="number"
                            name="water_flow_rate_lpm"
                            className="form-control"
                            min="0"
                            max="999999.99"
                            step="0.01"
                            value={formData.water_flow_rate_lpm}
                            onChange={handleChange}
                        />
                    </div>

                    <div className="form-group">
                        <label className="form-label">Operational Status</label>
                        <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <input
                                type="checkbox"
                                checked={formData.is_operational}
                                onChange={(e) =>
                                    setFormData((prev) => ({
                                        ...prev,
                                        is_operational: e.target.checked,
                                    }))
                                }
                            />
                            {formData.is_operational ? 'Operational' : 'Under maintenance'}
                        </label>
                    </div>
                </div>

                <div
                    className="modal-footer"
                    style={{
                        marginTop: '1.5rem',
                        marginInline: '-1.5rem',
                        marginBottom: '-1.5rem',
                    }}
                >
                    <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={onClose}
                        disabled={isSubmitting}
                    >
                        Cancel
                    </button>

                    <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
                        {isSubmitting
                            ? 'Saving...'
                            : isEditMode
                              ? 'Save Changes'
                              : 'Create Machine'}
                    </button>
                </div>
            </form>
        </Modal>
    );
};
