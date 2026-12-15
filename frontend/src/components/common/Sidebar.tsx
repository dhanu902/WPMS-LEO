import React, { useEffect, useRef } from 'react';
import { Icon, IconName } from './Icon';
import { formatRole, useAuth } from '../../auth/AuthContext';
import { initialsOf } from './UserMenu';

export type NavTab =
  | 'customers' | 'styles' | 'vendors' | 'chemicals' | 'processes' | 'machines'
  | 'grns' | 'lots'
  | 'users';

interface NavItem { id: NavTab; label: string; icon: IconName }

/** Navigation groups. Only implemented modules appear here. */
export const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: 'Master Data',
    items: [
      { id: 'customers', label: 'Garment Customers', icon: 'customers' },
      { id: 'styles', label: 'Garment Styles', icon: 'styles' },
      { id: 'vendors', label: 'Chemical Vendors', icon: 'vendors' },
      { id: 'chemicals', label: 'Chemical Catalog', icon: 'chemicals' },
      { id: 'processes', label: 'Washing Recipes & Defs', icon: 'recipes' },
      { id: 'machines', label: 'Equipment & Machines', icon: 'machines' },
    ],
  },
  {
    label: 'Operations',
    items: [
      { id: 'grns', label: 'Goods Received (GRN)', icon: 'grn' },
      { id: 'lots', label: 'Production Lots', icon: 'lots' },
    ],
  },
  {
    label: 'Administration',
    items: [{ id: 'users', label: 'User Management', icon: 'users' }],
  },
];

export const sectionOf = (tab: NavTab): string =>
  NAV_GROUPS.find((g) => g.items.some((i) => i.id === tab))?.label ?? '';

interface SidebarProps {
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  isOpen: boolean;
  /** Tabs the signed-in user may open (others are hidden). */
  allowedTabs: NavTab[];
}

export const Sidebar: React.FC<SidebarProps> = ({ activeTab, onTabChange, isOpen, allowedTabs }) => {
  const { user } = useAuth();
  // Keep hidden nav buttons out of the Tab order (React 18 has no `inert` prop yet).
  const asideRef = useRef<HTMLElement>(null);
  useEffect(() => {
    asideRef.current?.toggleAttribute('inert', !isOpen);
  }, [isOpen]);

  return (
    <aside
      ref={asideRef}
      id="app-sidebar"
      className={`sidebar ${isOpen ? 'sidebar--open' : 'sidebar--closed'}`}
      aria-hidden={!isOpen}
    >
      <div className="sidebar-inner">
        <div className="sidebar-header">
          <div className="sidebar-brand">
            <span className="sidebar-logo" aria-hidden="true">W</span>
            <div>
              <div className="sidebar-title">WPMS-LEO</div>
              <div className="sidebar-subtitle">LEO Industrial Finishing</div>
            </div>
          </div>
        </div>
        <nav className="sidebar-nav" aria-label="Main navigation">
          {NAV_GROUPS.map((group) => {
            const items = group.items.filter((item) => allowedTabs.includes(item.id));
            if (items.length === 0) return null;
            return (
              <div className="sidebar-group" key={group.label}>
                <div className="sidebar-section-label">{group.label}</div>
                {items.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`nav-item ${activeTab === item.id ? 'active' : ''}`}
                    aria-current={activeTab === item.id ? 'page' : undefined}
                    onClick={() => onTabChange(item.id)}
                  >
                    <Icon name={item.icon} />
                    <span>{item.label}</span>
                  </button>
                ))}
              </div>
            );
          })}
        </nav>
        {user && (
          <div className="sidebar-footer">
            {/* Display only: account actions stay in the user menu at the top right. */}
            <div className="sidebar-profile">
              <span className="avatar avatar-online" aria-hidden="true">{initialsOf(user.full_name)}</span>
              <div className="sidebar-profile-text">
                <div className="sidebar-profile-name">{user.full_name}</div>
                <div className="sidebar-profile-role">
                  {user.roles.length ? user.roles.map(formatRole).join(', ') : 'No role assigned'}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
};
