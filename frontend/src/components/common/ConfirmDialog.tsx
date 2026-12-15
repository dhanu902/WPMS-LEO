import React, { useState } from 'react';
import { Modal } from './Modal';

interface ConfirmDialogProps {
  isOpen: boolean;
  title: string;
  message: React.ReactNode;
  confirmLabel: string;
  tone?: 'danger' | 'primary';
  onConfirm: () => Promise<void>;
  onClose: () => void;
}

/** Confirmation step for consequential actions (e.g. deactivating an account). */
export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  isOpen, title, message, confirmLabel, tone = 'primary', onConfirm, onClose,
}) => {
  const [isWorking, setIsWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleConfirm = async () => {
    setIsWorking(true);
    setError(null);
    try {
      await onConfirm();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setIsWorking(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={isWorking ? () => undefined : onClose} title={title}>
      {error && <div className="alert alert-danger">{error}</div>}
      <div className="confirm-message">{message}</div>
      <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isWorking}>
          Cancel
        </button>
        <button type="button" className={`btn ${tone === 'danger' ? 'btn-danger-solid' : 'btn-primary'}`}
          onClick={handleConfirm} disabled={isWorking}>
          {isWorking ? 'Working…' : confirmLabel}
        </button>
      </div>
    </Modal>
  );
};
