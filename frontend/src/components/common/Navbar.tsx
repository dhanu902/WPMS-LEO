import React from 'react';
import { SidebarToggle } from './SidebarToggle';
import { UserMenu } from './UserMenu';

interface NavbarProps {
  activeTabTitle: string;
  /** Navigation group of the current page (Master Data / Operations / Administration). */
  section?: string;
  isSidebarOpen: boolean;
  onToggleSidebar: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({ activeTabTitle, section, isSidebarOpen, onToggleSidebar }) => {
  return (
    <header className="top-navbar">
      <div className="top-navbar-left">
        <SidebarToggle isOpen={isSidebarOpen} onToggle={onToggleSidebar} />
        <nav className="breadcrumbs" aria-label="Breadcrumb">
          <ol>
            <li className="breadcrumb-root">WPMS-LEO</li>
            {section && <li className="top-navbar-section">{section}</li>}
            <li className="top-navbar-title" aria-current="page">{activeTabTitle}</li>
          </ol>
        </nav>
      </div>
      <div className="top-navbar-right">
        <UserMenu />
      </div>
    </header>
  );
};
