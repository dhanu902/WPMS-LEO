import React, { useEffect, useMemo, useState } from 'react';
import { Sidebar, NavTab, sectionOf } from './components/common/Sidebar';
import { Navbar } from './components/common/Navbar';
import { useSidebar } from './hooks/useSidebar';
import { CustomerList } from './components/customers/CustomerList';
import { VendorList } from './components/vendors/VendorList';
import { ChemicalList } from './components/chemicals/ChemicalList';
import { ProcessList } from './components/processes/ProcessList';
import { LoginPage } from './components/auth/LoginPage';
import { ChangePasswordPage } from './components/auth/ChangePasswordPage';
import { UserManagement } from './components/users/UserManagement';
import { StyleList } from './components/styles/StyleList';
import { GrnModule } from './components/grns/GrnModule';
import { ProductionLotsPage } from './components/productionLots/ProductionLotsPage';
import { useAuth } from './auth/AuthContext';
import { Permission } from './types';

const TAB_ORDER: NavTab[] = ['customers', 'styles', 'vendors', 'chemicals', 'processes', 'machines', 'grns', 'lots', 'users'];

/** Read permission needed to open each tab (the backend enforces the same rule). */
const TAB_PERMISSION: Record<NavTab, Permission> = {
  customers: 'customers:read',
  styles: 'styles:read',
  grns: 'grns:read',
  lots: 'production_lots:read',
  vendors: 'vendors:read',
  chemicals: 'chemicals:read',
  processes: 'processes:read',
  machines: 'machines:read',
  users: 'users:manage',
};

const TAB_TITLES: Record<NavTab, string> = {
  customers: 'Garment Manufacturers & Rate Cards',
  styles: 'Garment Style Master',
  grns: 'Goods Received Notes',
  lots: 'Production Lots',
  vendors: 'Chemical & Auxiliary Suppliers',
  chemicals: 'Chemical Raw Materials & Auxiliary Catalog',
  processes: 'Washing & Finishing Recipe Engineering',
  machines: 'Industrial Machine & Extractor Capacity',
  users: 'User Management',
};

const AppShell: React.FC = () => {
  const { can } = useAuth();
  const sidebar = useSidebar();
  const allowedTabs = useMemo(() => TAB_ORDER.filter((tab) => can(TAB_PERMISSION[tab])), [can]);
  const [activeTab, setActiveTab] = useState<NavTab | null>(allowedTabs[0] ?? null);

  // Keep the active tab valid if permissions change.
  useEffect(() => {
    if (!activeTab || !allowedTabs.includes(activeTab)) setActiveTab(allowedTabs[0] ?? null);
  }, [activeTab, allowedTabs]);

  const handleTabChange = (tab: NavTab) => {
    if (!allowedTabs.includes(tab)) return;
    setActiveTab(tab);
    if (sidebar.isMobile) sidebar.setOpen(false); // close the overlay after picking a page
  };

  return (
    <div className="app-container">
      <Sidebar
        activeTab={activeTab ?? 'customers'}
        onTabChange={handleTabChange}
        isOpen={sidebar.isOpen}
        allowedTabs={allowedTabs}
      />
      {sidebar.isMobile && sidebar.isOpen && (
        <div className="sidebar-backdrop" onClick={() => sidebar.setOpen(false)} aria-hidden="true" />
      )}
      <div className="main-content">
        <Navbar
          activeTabTitle={activeTab ? TAB_TITLES[activeTab] : 'Welcome'}
          section={activeTab ? sectionOf(activeTab) : undefined}
          isSidebarOpen={sidebar.isOpen}
          onToggleSidebar={sidebar.toggle}
        />
        <main className="content-body">
          {activeTab === null && (
            <div className="no-access">
              <h2 style={{ color: 'var(--text-main)', fontSize: '1.1rem' }}>No modules available</h2>
              <p>
                Your account does not have access to any module yet. Ask an administrator to assign
                you a role.
              </p>
            </div>
          )}
          {activeTab === 'customers' && <CustomerList />}
          {activeTab === 'styles' && <StyleList />}
          {activeTab === 'grns' && <GrnModule />}
          {activeTab === 'lots' && <ProductionLotsPage />}
          {activeTab === 'vendors' && <VendorList />}
          {activeTab === 'chemicals' && <ChemicalList />}
          {activeTab === 'users' && <UserManagement />}
          {(activeTab === 'processes' || activeTab === 'machines') && (
            <ProcessList initialTab={activeTab} onTabChange={handleTabChange} />
          )}
        </main>
      </div>
    </div>
  );
};

export const App: React.FC = () => {
  const { status, user } = useAuth();

  if (status === 'loading') {
    return <div className="app-splash">Loading…</div>;
  }
  if (status === 'anonymous' || !user) {
    return <LoginPage />;
  }
  if (user.must_change_password) {
    // Temporary password: nothing else is usable until it is changed.
    return <ChangePasswordPage />;
  }
  // Re-mount the shell per user so nothing from a previous session lingers.
  return <AppShell key={user.id} />;
};

export default App;
