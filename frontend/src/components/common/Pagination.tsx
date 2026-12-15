import React from 'react';

interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  /** Plural noun for the count, e.g. "styles". */
  noun?: string;
  onPageChange: (page: number) => void;
}

/** Shared pager: hidden when everything fits on one page. */
export const Pagination: React.FC<PaginationProps> = ({ page, pageSize, total, noun = 'records', onPageChange }) => {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <nav className="pager" aria-label="Pagination">
      <span className="pager-info">{from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()} {noun}</span>
      <button type="button" className="btn btn-secondary btn-sm" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
        Previous
      </button>
      <span className="pager-page">Page {page} of {pages}</span>
      <button type="button" className="btn btn-secondary btn-sm" disabled={page >= pages} onClick={() => onPageChange(page + 1)}>
        Next
      </button>
    </nav>
  );
};
