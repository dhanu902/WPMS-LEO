import React from 'react';

interface PageHeaderProps {
  title: string;
  description?: string;
  actionButton?: {
    label: string;
    onClick: () => void;
  };
  /** Extra controls rendered next to the action button. */
  actions?: React.ReactNode;
}

export const PageHeader: React.FC<PageHeaderProps> = ({ title, description, actionButton, actions }) => {
  return (
    <div className="page-header">
      <div>
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-description">{description}</p>}
      </div>
      {(actionButton || actions) && (
        <div className="page-actions">
          {actions}
          {actionButton && (
            <button type="button" className="btn btn-primary" onClick={actionButton.onClick}>
              <span>+</span>
              <span>{actionButton.label}</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
};
