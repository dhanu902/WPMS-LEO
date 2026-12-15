import React from 'react';

interface AlertProps {
  type: 'danger' | 'success' | 'info' | 'warning';
  message: React.ReactNode;
  onClose?: () => void;
}

export const Alert: React.FC<AlertProps> = ({ type, message, onClose }) => {
  return (
    <div className={`alert alert-${type}`} role={type === 'danger' ? 'alert' : 'status'}>
      <span>{message}</span>
      {onClose && (
        <button type="button" className="alert-close" onClick={onClose} aria-label="Dismiss message">
          &times;
        </button>
      )}
    </div>
  );
};
