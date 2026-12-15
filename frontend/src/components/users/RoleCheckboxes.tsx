import React from 'react';
import { formatRole } from '../../auth/AuthContext';
import { ROLE_NAMES, RoleName } from '../../types';

export const ROLE_DESCRIPTIONS: Record<RoleName, string> = {
  ADMIN: 'Full access, including user management',
  PRODUCTION_MANAGER: 'Reads customers, vendors, chemicals; manages processes and machines',
  FLOOR_OPERATOR: 'Reads processes, machines and chemicals',
  QUALITY_INSPECTOR: 'Reads processes and chemicals',
  STOREKEEPER: 'Manages vendors and chemicals',
  MERCHANDISER: 'Manages customers; reads processes',
  FINANCE_OFFICER: 'Reads customers, vendors and chemicals',
};

interface RoleCheckboxesProps {
  value: RoleName[];
  onChange: (roles: RoleName[]) => void;
  disabled?: boolean;
  /** Roles that may not be unticked (e.g. your own ADMIN role). */
  locked?: Partial<Record<RoleName, string>>;
}

export const RoleCheckboxes: React.FC<RoleCheckboxesProps> = ({ value, onChange, disabled, locked = {} }) => {
  const toggle = (role: RoleName) => {
    onChange(value.includes(role) ? value.filter((r) => r !== role) : [...value, role]);
  };
  return (
    <fieldset className="role-grid" disabled={disabled}>
      <legend className="visually-hidden">Roles</legend>
      {ROLE_NAMES.map((role) => {
        const lockReason = locked[role];
        const checked = value.includes(role);
        return (
          <label key={role} className={`role-option ${checked ? 'role-option--checked' : ''}`}
            title={lockReason || undefined}>
            <input type="checkbox" name="roles" value={role} checked={checked}
              disabled={Boolean(lockReason) && checked} onChange={() => toggle(role)} />
            <span>
              <span className="role-option-name">{formatRole(role)}</span>
              <span className="role-option-desc">{lockReason || ROLE_DESCRIPTIONS[role]}</span>
            </span>
          </label>
        );
      })}
    </fieldset>
  );
};
