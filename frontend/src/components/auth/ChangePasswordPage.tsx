import React from 'react';
import { useAuth } from '../../auth/AuthContext';
import { PasswordChangeForm } from './PasswordChangeForm';

/**
 * Shown instead of the application while the signed-in user still holds an
 * administrator-issued temporary password. The backend refuses every other
 * API call (403 PASSWORD_CHANGE_REQUIRED) until the password is changed.
 */
export const ChangePasswordPage: React.FC = () => {
  const { user, logout } = useAuth();
  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <span className="sidebar-logo" aria-hidden="true">W</span>
          <span className="login-brand-name">WPMS-LEO</span>
        </div>
        <h1 className="change-password-title">Set your own password</h1>
        <p className="login-subtitle">
          {user?.full_name ? `${user.full_name}, your` : 'Your'} account is using a temporary password
          from an administrator. Choose a new password to continue.
        </p>
        <PasswordChangeForm
          currentLabel="Temporary password"
          secondaryAction={
            <button type="button" className="btn btn-secondary login-submit" onClick={() => logout()}>
              Log out
            </button>
          }
        />
      </div>
    </div>
  );
};
