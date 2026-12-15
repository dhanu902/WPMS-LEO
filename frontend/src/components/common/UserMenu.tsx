import React, { useEffect, useRef, useState } from 'react';
import { formatRole, useAuth } from '../../auth/AuthContext';
import { ChangePasswordDialog } from '../auth/ChangePasswordDialog';

/** Up to two initials for an avatar, e.g. "Ines Okafor-Hale" -> "IO". */
export const initialsOf = (name: string): string =>
  name.trim().split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? '').join('') || '?';

/** Signed-in user's menu: Change password and Log out (no admin functions). */
export const UserMenu: React.FC = () => {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [isSigningOut, setIsSigningOut] = useState(false);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  // Close on outside click / Escape.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!wrapperRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 6000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  if (!user) return null;
  const roles = user.roles.length ? user.roles.map(formatRole).join(', ') : 'No role assigned';

  return (
    <div className="user-menu" ref={wrapperRef}>
      <button
        ref={buttonRef}
        type="button"
        className="user-menu-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="user-menu-list"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="avatar avatar-sm" aria-hidden="true">{initialsOf(user.full_name)}</span>
        <span className="user-menu-identity">
          <span className="user-menu-name">{user.full_name}</span>
          <span className="user-menu-roles">{roles}</span>
        </span>
        <span className="user-menu-caret" aria-hidden="true">▾</span>
      </button>

      {open && (
        <div id="user-menu-list" role="menu" className="user-menu-list" aria-label="Account">
          <button type="button" role="menuitem" className="user-menu-item"
            onClick={() => { setOpen(false); setDialogOpen(true); }}>
            Change password
          </button>
          <button type="button" role="menuitem" className="user-menu-item" disabled={isSigningOut}
            onClick={async () => { setIsSigningOut(true); setOpen(false); await logout(); }}>
            {isSigningOut ? 'Signing out…' : 'Log out'}
          </button>
        </div>
      )}

      <ChangePasswordDialog
        isOpen={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onChanged={() => {
          setDialogOpen(false);
          setToast('Password changed. Other browsers and devices have been signed out.');
        }}
      />
      {toast && <div className="toast toast-success" role="status">{toast}</div>}
    </div>
  );
};
