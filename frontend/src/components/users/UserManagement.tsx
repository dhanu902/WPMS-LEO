import React, { useCallback, useEffect, useRef, useState } from 'react';
import { userAdminApi } from '../../api/userAdminApi';
import { errorMessage } from '../../api/client';
import { formatRole } from '../../auth/AuthContext';
import { CreateUserPayload, ManagedUser, ROLE_NAMES, RoleName, UpdateUserPayload, UserListFilters } from '../../types';
import { PageHeader } from '../common/PageHeader';
import { DataTable, Column } from '../common/DataTable';
import { Alert } from '../common/Alert';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { UserFormModal } from './UserFormModal';
import { RolesModal } from './RolesModal';
import { ResetPasswordModal } from './ResetPasswordModal';

type Notice = { type: 'success' | 'danger'; message: string } | null;

/** Administrator-only page. The backend enforces ADMIN on every request. */
export const UserManagement: React.FC = () => {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [notice, setNotice] = useState<Notice>(null);

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState<RoleName | ''>('');
  const [statusFilter, setStatusFilter] = useState<UserListFilters['status']>('all');

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ManagedUser | null>(null);
  const [rolesFor, setRolesFor] = useState<ManagedUser | null>(null);
  const [resetFor, setResetFor] = useState<ManagedUser | null>(null);
  const [statusFor, setStatusFor] = useState<ManagedUser | null>(null);

  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setIsLoading(true);
    try {
      const res = await userAdminApi.list({ q: search.trim(), role: roleFilter, status: statusFilter });
      if (id === requestId.current) setUsers(res.data);
    } catch (err) {
      if (id === requestId.current) setNotice({ type: 'danger', message: errorMessage(err, 'Failed to load users') });
    } finally {
      if (id === requestId.current) setIsLoading(false);
    }
  }, [search, roleFilter, statusFilter]);

  // Debounce typing in the search box; filters apply immediately.
  useEffect(() => {
    const timer = window.setTimeout(load, search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [load, search]);

  const done = async (message: string) => {
    setNotice({ type: 'success', message });
    await load();
  };

  const handleCreate = async (payload: CreateUserPayload) => {
    await userAdminApi.create(payload);
    await done(`Account "${payload.username}" created. The employee must change the password at first sign-in.`);
  };

  const handleUpdate = async (id: number, payload: UpdateUserPayload) => {
    const res = await userAdminApi.update(id, payload);
    await done(`Details updated for ${res.data.username}.`);
  };

  const handleRoles = async (id: number, roles: RoleName[]) => {
    const res = await userAdminApi.setRoles(id, roles);
    await done(`Roles updated for ${res.data.username}.`);
  };

  const handleReset = async (id: number, password: string) => {
    const res = await userAdminApi.resetPassword(id, password);
    await done(`Temporary password set for ${res.data.username}. They have been signed out.`);
  };

  const handleStatus = async () => {
    if (!statusFor) return;
    const res = await userAdminApi.setStatus(statusFor.id, !statusFor.is_active);
    await done(`${res.data.username} is now ${res.data.is_active ? 'active' : 'inactive'}.`);
  };

  const deactivationBlock = (u: ManagedUser): string | null => {
    if (!u.is_active) return null;
    if (u.is_self) return 'You cannot deactivate your own account';
    if (u.is_last_active_admin) return 'Last active administrator';
    return null;
  };

  const columns: Column<ManagedUser>[] = [
    {
      header: 'Username',
      width: '170px',
      render: (u) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', flexWrap: 'wrap' }}>
          <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>{u.username}</span>
          {u.is_self && <span className="badge badge-info">You</span>}
        </div>
      ),
    },
    { header: 'Full name', render: (u) => <span style={{ fontWeight: 600 }}>{u.full_name}</span> },
    { header: 'Email', render: (u) => <span style={{ fontSize: '0.85rem' }}>{u.email}</span> },
    {
      header: 'Roles',
      render: (u) => (
        <div className="role-badges">
          {u.roles.length ? u.roles.map((r) => (
            <span key={r} className={`badge ${r === 'ADMIN' ? 'badge-admin' : 'badge-neutral'}`}>{formatRole(r)}</span>
          )) : <span className="field-hint">No role</span>}
        </div>
      ),
    },
    {
      header: 'Status',
      width: '120px',
      render: (u) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
          <span className={`badge ${u.is_active ? 'status-success' : 'status-inactive'}`}>{u.is_active ? 'Active' : 'Inactive'}</span>
          {u.must_change_password && <span className="badge status-warning" title="Must change password at next sign-in">Temp password</span>}
        </div>
      ),
    },
    {
      header: 'Actions',
      width: '300px',
      render: (u) => {
        const block = deactivationBlock(u);
        return (
          <div className="row-actions">
            <button className="btn btn-secondary btn-sm" onClick={() => { setEditing(u); setFormOpen(true); }}>Edit</button>
            <button className="btn btn-secondary btn-sm" onClick={() => setRolesFor(u)}>Roles</button>
            {!u.is_self && (
              <button className="btn btn-secondary btn-sm" onClick={() => setResetFor(u)}>Reset password</button>
            )}
            <button
              className={`btn btn-sm ${u.is_active ? 'btn-danger' : 'btn-secondary'}`}
              onClick={() => setStatusFor(u)}
              disabled={Boolean(block)}
              title={block ?? undefined}
            >
              {u.is_active ? 'Deactivate' : 'Activate'}
            </button>
          </div>
        );
      },
    },
  ];

  const filtersActive = Boolean(search.trim() || roleFilter || statusFilter !== 'all');

  return (
    <div>
      <PageHeader
        title="User Management"
        description="Employee accounts, roles and access. Every change is recorded in the audit log."
        actionButton={{ label: 'Create Employee', onClick: () => { setEditing(null); setFormOpen(true); } }}
      />

      {notice && <Alert type={notice.type} message={notice.message} onClose={() => setNotice(null)} />}

      <div className="filter-bar">
        <input
          type="search"
          className="form-control filter-search"
          placeholder="Search username, name or email…"
          aria-label="Search users"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select className="form-control filter-select" aria-label="Filter by role" value={roleFilter}
          onChange={(e) => setRoleFilter(e.target.value as RoleName | '')}>
          <option value="">All roles</option>
          {ROLE_NAMES.map((r) => <option key={r} value={r}>{formatRole(r)}</option>)}
        </select>
        <select className="form-control filter-select" aria-label="Filter by status" value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as UserListFilters['status'])}>
          <option value="all">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </select>
        {filtersActive && (
          <button type="button" className="btn btn-secondary btn-sm"
            onClick={() => { setSearch(''); setRoleFilter(''); setStatusFilter('all'); }}>
            Clear filters
          </button>
        )}
      </div>

      <DataTable
        columns={columns}
        data={users}
        keyField="id"
        isLoading={isLoading}
        emptyMessage={filtersActive ? 'No users match these filters.' : 'No users yet.'}
      />

      {formOpen && (
        <UserFormModal key={editing ? `edit-${editing.id}` : 'create'} isOpen onClose={() => setFormOpen(false)}
          user={editing} onCreate={handleCreate} onUpdate={handleUpdate} />
      )}
      <RolesModal key={`roles-${rolesFor?.id ?? 'none'}`} user={rolesFor} onClose={() => setRolesFor(null)} onSave={handleRoles} />
      <ResetPasswordModal key={`reset-${resetFor?.id ?? 'none'}`} user={resetFor} onClose={() => setResetFor(null)} onReset={handleReset} />
      <ConfirmDialog
        isOpen={Boolean(statusFor)}
        title={statusFor?.is_active ? 'Deactivate account?' : 'Activate account?'}
        message={statusFor?.is_active
          ? <>Deactivate <strong>{statusFor?.full_name}</strong> ({statusFor?.username})? They are signed out immediately and cannot sign in until reactivated. Their records and history are kept.</>
          : <>Activate <strong>{statusFor?.full_name}</strong> ({statusFor?.username})? They will be able to sign in again.</>}
        confirmLabel={statusFor?.is_active ? 'Deactivate' : 'Activate'}
        tone={statusFor?.is_active ? 'danger' : 'primary'}
        onConfirm={handleStatus}
        onClose={() => setStatusFor(null)}
      />
    </div>
  );
};
