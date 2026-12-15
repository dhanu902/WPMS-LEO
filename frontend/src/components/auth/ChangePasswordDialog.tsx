import React from 'react';
import { Modal } from '../common/Modal';
import { PasswordChangeForm } from './PasswordChangeForm';

interface ChangePasswordDialogProps {
  isOpen: boolean;
  onClose: () => void;
  onChanged: () => void;
}

/** Self-service password change for any signed-in user. */
export const ChangePasswordDialog: React.FC<ChangePasswordDialogProps> = ({ isOpen, onClose, onChanged }) => (
  <Modal isOpen={isOpen} onClose={onClose} title="Change password">
    <p className="field-hint" style={{ marginTop: 0 }}>
      You stay signed in here. Any other browser or device signed in to your account will be signed out.
    </p>
    <PasswordChangeForm
      idPrefix="ccp"
      onSuccess={onChanged}
      secondaryAction={
        <button type="button" className="btn btn-secondary login-submit" onClick={onClose}>
          Cancel
        </button>
      }
    />
  </Modal>
);
