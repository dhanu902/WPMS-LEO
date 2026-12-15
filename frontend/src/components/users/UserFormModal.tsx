import React, { useState } from 'react';
import { Modal } from '../common/Modal';
import { RoleCheckboxes } from './RoleCheckboxes';
import { errorMessage } from '../../api/client';
import { CreateUserPayload, ManagedUser, RoleName, UpdateUserPayload } from '../../types';
import { PASSWORD_RULES_TEXT, passwordProblems } from '../../utils/passwordPolicy';

const USERNAME_RE = /^[a-z0-9][a-z0-9._-]{2,49}$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

interface UserFormModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** Edit this user; null/undefined = create a new employee. */
  user?: ManagedUser | null;
  onCreate: (payload: CreateUserPayload) => Promise<void>;
  onUpdate: (id: number, payload: UpdateUserPayload) => Promise<void>;
}

const EMPTY = { username: '', full_name: '', email: '', password: '', confirm: '' };

export const UserFormModal: React.FC<UserFormModalProps> = ({ isOpen, onClose, user, onCreate, onUpdate }) => {
  const isEdit = Boolean(user);
  // Initial values come from props on the first render. The parent mounts a
  // fresh instance each time the dialog opens (keyed), so nothing typed is
  // ever wiped by a late reset, and passwords are never pre-filled.
  const [form, setForm] = useState(() =>
    user ? { ...EMPTY, username: user.username, full_name: user.full_name, email: user.email } : EMPTY
  );
  const [roles, setRoles] = useState<RoleName[]>([]);
  const [isActive, setIsActive] = useState(true);
  const [errors, setErrors] = useState<string[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const set = (field: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const validate = (): string[] => {
    const problems: string[] = [];
    const username = form.username.trim().toLowerCase();
    if (!USERNAME_RE.test(username)) {
      problems.push('Username: 3-50 lowercase letters, numbers, ".", "_" or "-", starting with a letter or number.');
    }
    if (!form.full_name.trim()) problems.push('Full name is required.');
    if (form.full_name.trim().length > 100) problems.push('Full name is at most 100 characters.');
    if (!EMAIL_RE.test(form.email.trim()) || form.email.trim().length > 120) problems.push('Enter a valid email address.');
    if (!isEdit) {
      problems.push(...passwordProblems(form.password, username, form.email.trim()).map((p) => `Password: ${p}`));
      if (form.password !== form.confirm) problems.push('The passwords do not match.');
      if (roles.length === 0) problems.push('Select at least one role.');
    }
    return problems;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems = validate();
    setErrors(problems);
    if (problems.length) return;

    setIsSubmitting(true);
    try {
      if (user) {
        // Send only fields that actually changed.
        const changes: UpdateUserPayload = {};
        const username = form.username.trim().toLowerCase();
        const email = form.email.trim().toLowerCase();
        const fullName = form.full_name.trim().replace(/\s+/g, ' ');
        if (username !== user.username) changes.username = username;
        if (email !== user.email) changes.email = email;
        if (fullName !== user.full_name) changes.full_name = fullName;
        if (Object.keys(changes).length) await onUpdate(user.id, changes);
      } else {
        await onCreate({
          username: form.username.trim().toLowerCase(),
          full_name: form.full_name.trim(),
          email: form.email.trim().toLowerCase(),
          password: form.password,
          roles,
          is_active: isActive,
        });
      }
      setForm(EMPTY); // drop any password from memory
      onClose();
    } catch (err) {
      setErrors([errorMessage(err, isEdit ? 'Update failed' : 'Could not create the account')]);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={isEdit ? `Edit employee — ${user?.username}` : 'Create employee account'}>
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      <form onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <div className="form-group">
            <label className="form-label required" htmlFor="uf-username">Username</label>
            <input id="uf-username" name="username" className="form-control" autoComplete="off" spellCheck={false}
              value={form.username} onChange={set('username')} placeholder="e.g. nimal.p" />
          </div>
          <div className="form-group">
            <label className="form-label required" htmlFor="uf-fullname">Full name</label>
            <input id="uf-fullname" name="full_name" className="form-control" value={form.full_name}
              onChange={set('full_name')} />
          </div>
          <div className="form-group full-width">
            <label className="form-label required" htmlFor="uf-email">Email</label>
            <input id="uf-email" name="email" type="email" className="form-control" autoComplete="off"
              value={form.email} onChange={set('email')} />
          </div>

          {!isEdit && (
            <>
              <div className="form-group">
                <label className="form-label required" htmlFor="uf-password">Initial password</label>
                <input id="uf-password" name="password" type="password" className="form-control"
                  autoComplete="new-password" value={form.password} onChange={set('password')} />
              </div>
              <div className="form-group">
                <label className="form-label required" htmlFor="uf-confirm">Confirm password</label>
                <input id="uf-confirm" name="confirm" type="password" className="form-control"
                  autoComplete="new-password" value={form.confirm} onChange={set('confirm')} />
              </div>
              <div className="field-hint full-width">
                {PASSWORD_RULES_TEXT} The employee must change it at first sign-in.
              </div>
              <div className="form-group full-width">
                <span className="form-label required">Roles</span>
                <RoleCheckboxes value={roles} onChange={setRoles} />
              </div>
              <div className="form-group full-width">
                <label className="checkbox-row">
                  <input type="checkbox" name="is_active" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />
                  Account is active (can sign in)
                </label>
              </div>
            </>
          )}
          {isEdit && (
            <div className="field-hint full-width">
              Roles, status and passwords are changed with their own actions in the user list.
            </div>
          )}
        </div>

        <div className="modal-footer" style={{ marginTop: '1.5rem', marginInline: '-1.5rem', marginBottom: '-1.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving…' : isEdit ? 'Save changes' : 'Create account'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
