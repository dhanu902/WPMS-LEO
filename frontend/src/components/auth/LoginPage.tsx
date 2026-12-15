import React, { useState } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';

const MAX_USERNAME = 50;
const MAX_PASSWORD = 128;

export const LoginPage: React.FC = () => {
  const { login, notice } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [fieldErrors, setFieldErrors] = useState<{ username?: string; password?: string }>({});
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const validate = () => {
    const errors: typeof fieldErrors = {};
    const trimmed = username.trim();
    if (!trimmed) errors.username = 'Enter your username.';
    else if (trimmed.length > MAX_USERNAME) errors.username = `Username is at most ${MAX_USERNAME} characters.`;
    if (!password) errors.password = 'Enter your password.';
    else if (password.length > MAX_PASSWORD) errors.password = `Password is at most ${MAX_PASSWORD} characters.`;
    setFieldErrors(errors);
    return Object.keys(errors).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!validate()) return;

    setIsSubmitting(true);
    try {
      await login(username.trim(), password);
      // On success the app re-renders into the main shell.
    } catch (err) {
      setPassword('');
      if (err instanceof ApiError && err.status === 429) {
        setError('Too many failed attempts. Please wait a few minutes before trying again.');
      } else if (err instanceof ApiError && err.status === 401) {
        setError('Invalid username or password.');
      } else if (err instanceof ApiError && err.code === 'NETWORK_ERROR') {
        setError(err.message);
      } else {
        setError('Sign-in failed. Please try again.');
      }
      setIsSubmitting(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <span className="sidebar-logo" aria-hidden="true">W</span>
          <span className="login-brand-name">WPMS-LEO</span>
        </div>
        <p className="login-subtitle">Washing Plant Management — sign in to continue</p>

        {notice && !error && (
          <div className="alert alert-warning login-alert" role="status">
            {notice}
          </div>
        )}
        {error && (
          <div className="alert alert-danger login-alert" role="alert">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate>
          <div className="form-group">
            <label className="form-label" htmlFor="login-username">
              Username
            </label>
            <input
              id="login-username"
              name="username"
              className={`form-control ${fieldErrors.username ? 'is-invalid' : ''}`}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus
              maxLength={MAX_USERNAME + 10}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={isSubmitting}
              aria-invalid={Boolean(fieldErrors.username)}
              aria-describedby={fieldErrors.username ? 'login-username-error' : undefined}
            />
            {fieldErrors.username && (
              <div id="login-username-error" className="field-error">
                {fieldErrors.username}
              </div>
            )}
          </div>

          <div className="form-group">
            <label className="form-label" htmlFor="login-password">
              Password
            </label>
            <input
              id="login-password"
              name="password"
              type="password"
              className={`form-control ${fieldErrors.password ? 'is-invalid' : ''}`}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={isSubmitting}
              aria-invalid={Boolean(fieldErrors.password)}
              aria-describedby={fieldErrors.password ? 'login-password-error' : undefined}
            />
            {fieldErrors.password && (
              <div id="login-password-error" className="field-error">
                {fieldErrors.password}
              </div>
            )}
          </div>

          <button type="submit" className="btn btn-primary login-submit" disabled={isSubmitting}>
            {isSubmitting ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        <p className="login-footer">LEO Industrial Finishing · Access is logged</p>
      </div>
    </div>
  );
};
