import React, { useState } from 'react';
import { Modal } from '../common/Modal';
import { errorMessage } from '../../api/client';
import { ManagedUser } from '../../types';
import { PASSWORD_RULES_TEXT, passwordProblems } from '../../utils/passwordPolicy';

interface ResetPasswordModalProps {
  user: ManagedUser | null;
  onClose: () => void;
  onReset: (id: number, password: string) => Promise<void>;
}

/** Administrator sets a temporary password. Existing passwords are never shown. */
export const ResetPasswordModal: React.FC<ResetPasswordModalProps> = ({ user, onClose, onReset }) => {
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [errors, setErrors] = useState<string[]>([]);
  const [isSaving, setIsSaving] = useState(false);

  // Mounted fresh per user by the parent (keyed), so fields always start empty.

  if (!user) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems = passwordProblems(password, user.username, user.email);
    if (password !== confirm) problems.push('The passwords do not match.');
    setErrors(problems);
    if (problems.length) return;
    setIsSaving(true);
    try {
      await onReset(user.id, password);
      setPassword('');
      setConfirm('');
      onClose();
    } catch (err) {
      setErrors([errorMessage(err, 'Password reset failed')]);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={`Reset password — ${user.full_name}`}>
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      <p className="field-hint" style={{ marginTop: 0 }}>
        Set a temporary password and give it to {user.full_name} in person. They will be signed out
        everywhere and must choose their own password at next sign-in.
      </p>
      <form onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required" htmlFor="rp-new">Temporary password</label>
            <input id="rp-new" type="password" className="form-control" autoComplete="new-password"
              value={password} onChange={(e) => setPassword(e.target.value)} disabled={isSaving} />
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="rp-confirm">Confirm password</label>
            <input id="rp-confirm" type="password" className="form-control" autoComplete="new-password"
              value={confirm} onChange={(e) => setConfirm(e.target.value)} disabled={isSaving} />
          </div>
          <div className="field-hint full-width">{PASSWORD_RULES_TEXT}</div>
        </div>
        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSaving}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={isSaving}>
            {isSaving ? 'Saving…' : 'Set temporary password'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
