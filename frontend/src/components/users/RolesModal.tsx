import React, { useState } from 'react';
import { Modal } from '../common/Modal';
import { RoleCheckboxes } from './RoleCheckboxes';
import { errorMessage } from '../../api/client';
import { ManagedUser, RoleName } from '../../types';

interface RolesModalProps {
  user: ManagedUser | null;
  onClose: () => void;
  onSave: (id: number, roles: RoleName[]) => Promise<void>;
}

export const RolesModal: React.FC<RolesModalProps> = ({ user, onClose, onSave }) => {
  // Initialised from props (the parent re-mounts this per user via `key`),
  // so the current roles are shown from the very first render.
  const [roles, setRoles] = useState<RoleName[]>((user?.roles ?? []) as RoleName[]);
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  if (!user) return null;

  // The backend refuses these too; locking them here avoids a confusing error.
  const locked: Partial<Record<RoleName, string>> = {};
  if (user.roles.includes('ADMIN')) {
    if (user.is_self) locked.ADMIN = 'You cannot remove your own administrator role.';
    else if (user.is_last_active_admin) locked.ADMIN = 'Last active administrator — assign another admin first.';
  }

  const handleSave = async () => {
    if (roles.length === 0) {
      setError('Select at least one role.');
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      await onSave(user.id, roles);
      onClose();
    } catch (err) {
      setError(errorMessage(err, 'Could not update roles'));
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={`Roles — ${user.full_name}`}>
      {error && <div className="alert alert-danger" role="alert">{error}</div>}
      <p className="field-hint" style={{ marginTop: 0 }}>
        Changes apply on the employee's next request. Users with several roles get the combined permissions.
      </p>
      <RoleCheckboxes value={roles} onChange={setRoles} disabled={isSaving} locked={locked} />
      <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSaving}>Cancel</button>
        <button type="button" className="btn btn-primary" onClick={handleSave} disabled={isSaving}>
          {isSaving ? 'Saving…' : 'Save roles'}
        </button>
      </div>
    </Modal>
  );
};
