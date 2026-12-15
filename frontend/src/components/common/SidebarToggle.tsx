import React from 'react';
import { isMacPlatform } from '../../hooks/useSidebar';

interface SidebarToggleProps {
  isOpen: boolean;
  onToggle: () => void;
}

/** Panel icon button with a "Hide sidebar ⌘B" tooltip, like the Claude app. */
export const SidebarToggle: React.FC<SidebarToggleProps> = ({ isOpen, onToggle }) => {
  const label = isOpen ? 'Hide sidebar' : 'Show sidebar';
  const shortcut = isMacPlatform() ? '⌘ B' : 'Ctrl B';

  return (
    <button
      type="button"
      className="sidebar-toggle"
      onClick={onToggle}
      aria-label={label}
      aria-expanded={isOpen}
      aria-controls="app-sidebar"
    >
      <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <rect x="2.75" y="3.75" width="14.5" height="12.5" rx="2.25" stroke="currentColor" strokeWidth="1.5" />
        <line x1="7.5" y1="4" x2="7.5" y2="16" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      <span className="sidebar-toggle-tooltip" role="tooltip">
        {label} <kbd>{shortcut}</kbd>
      </span>
    </button>
  );
};
