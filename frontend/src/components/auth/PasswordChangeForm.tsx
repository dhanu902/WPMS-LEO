import React, { useState } from 'react';
import { ApiError, errorMessage } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { PASSWORD_RULES_TEXT, passwordProblems } from '../../utils/passwordPolicy';

interface PasswordChangeFormProps {
  /** Label for the current-password field ("Temporary password" on first login). */
  currentLabel?: string;
  submitLabel?: string;
  /** Called after the server accepted the change (fields are already cleared). */
  onSuccess?: () => void;
  /** Extra buttons rendered under the submit button (e.g. Cancel / Log out). */
  secondaryAction?: React.ReactNode;
  autoFocus?: boolean;
  idPrefix?: string;
}

/**
 * Shared change-password form used by the forced first-login page and the
 * self-service dialog. Client-side checks are guidance only; the backend
 * re-validates everything. Values live only in component state and are
 * cleared after submission — never stored, logged or put in a URL.
 */
export const PasswordChangeForm: React.FC<PasswordChangeFormProps> = ({
  currentLabel = 'Current password',
  submitLabel = 'Change password',
  onSuccess,
  secondaryAction,
  autoFocus = true,
  idPrefix = 'cp',
}) => {
  const { user, changePassword } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [errors, setErrors] = useState<string[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems: string[] = [];
    if (!current) problems.push(`Enter your ${currentLabel.toLowerCase()}.`);
    problems.push(...passwordProblems(next, user?.username, user?.email));
    if (next && next === current) problems.push('The new password must be different from the current one.');
    if (next !== confirm) problems.push('The new passwords do not match.');
    setErrors(problems);
    if (problems.length) return;

    setIsSubmitting(true);
    try {
      await changePassword(current, next, confirm);
      setCurrent('');
      setNext('');
      setConfirm('');
      setErrors([]);
      setIsSubmitting(false);
      onSuccess?.();
    } catch (err) {
      setCurrent('');
      if (err instanceof ApiError && err.status === 429) {
        setErrors(['Too many attempts. Please wait a few minutes and try again.']);
      } else if (err instanceof ApiError && err.code === 'INVALID_CURRENT_PASSWORD') {
        setErrors([`Your ${currentLabel.toLowerCase()} is incorrect.`]);
      } else if (err instanceof ApiError && err.isUnauthorized) {
        return; // session ended: the app has already returned to the sign-in page
      } else {
        setErrors([errorMessage(err, 'Password change failed.')]);
      }
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} noValidate className="password-form">
      {errors.length > 0 && (
        <div className="alert alert-danger" role="alert">
          <ul className="error-list">
            {errors.map((msg) => <li key={msg}>{msg}</li>)}
          </ul>
        </div>
      )}
      <div className="form-group">
        <label className="form-label" htmlFor={`${idPrefix}-current`}>{currentLabel}</label>
        <input id={`${idPrefix}-current`} type="password" className="form-control" autoComplete="current-password"
          autoFocus={autoFocus} value={current} onChange={(e) => setCurrent(e.target.value)} disabled={isSubmitting} />
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor={`${idPrefix}-new`}>New password</label>
        <input id={`${idPrefix}-new`} type="password" className="form-control" autoComplete="new-password"
          value={next} onChange={(e) => setNext(e.target.value)} disabled={isSubmitting}
          aria-describedby={`${idPrefix}-rules`} />
        <div id={`${idPrefix}-rules`} className="field-hint">{PASSWORD_RULES_TEXT}</div>
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor={`${idPrefix}-confirm`}>Confirm new password</label>
        <input id={`${idPrefix}-confirm`} type="password" className="form-control" autoComplete="new-password"
          value={confirm} onChange={(e) => setConfirm(e.target.value)} disabled={isSubmitting} />
      </div>
      <button type="submit" className="btn btn-primary login-submit" disabled={isSubmitting}>
        {isSubmitting ? 'Saving…' : submitLabel}
      </button>
      {secondaryAction}
    </form>
  );
};
