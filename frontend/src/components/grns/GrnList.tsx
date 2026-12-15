import React, { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '../../api/client';
import { grnApi } from '../../api/grnApi';
import { lookupApi } from '../../api/styleApi';
import { useAuth } from '../../auth/AuthContext';
import { CustomerLookup, GrnStatus, GrnSummary } from '../../types';
import { Alert } from '../common/Alert';
import { Column, DataTable } from '../common/DataTable';
import { PageHeader } from '../common/PageHeader';
import { Pagination } from '../common/Pagination';
import { GrnReference, GrnStatusBadge } from './GrnStatusBadge';

interface GrnListProps {
  flash: string | null;
  onClearFlash: () => void;
  onNew: () => void;
  onOpen: (id: number) => void;
}

const PAGE_SIZE = 50;

export const GrnList: React.FC<GrnListProps> = ({ flash, onClearFlash, onNew, onOpen }) => {
  const { can } = useAuth();
  const [customers, setCustomers] = useState<CustomerLookup[]>([]);
  const [rows, setRows] = useState<GrnSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [customerFilter, setCustomerFilter] = useState<number | ''>('');
  const [statusFilter, setStatusFilter] = useState<GrnStatus | ''>('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [page, setPage] = useState(1);
  const requestId = useRef(0);

  useEffect(() => {
    lookupApi.customers().then((res) => setCustomers(res.data))
      .catch((err) => setError(errorMessage(err, 'Failed to load customers')));
  }, []);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setIsLoading(true);
    try {
      const res = await grnApi.list({
        q: search.trim(), customer_id: customerFilter, status: statusFilter,
        date_from: dateFrom, date_to: dateTo, page, page_size: PAGE_SIZE,
      });
      if (id !== requestId.current) return;
      setRows(res.data);
      setTotal(res.meta?.total ?? res.data.length);
    } catch (err) {
      if (id === requestId.current) setError(errorMessage(err, 'Failed to load goods received notes'));
    } finally {
      if (id === requestId.current) setIsLoading(false);
    }
  }, [search, customerFilter, statusFilter, dateFrom, dateTo, page]);

  useEffect(() => {
    const timer = window.setTimeout(load, search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [load, search]);
  useEffect(() => setPage(1), [search, customerFilter, statusFilter, dateFrom, dateTo]);

  const columns: Column<GrnSummary>[] = [
    {
      header: 'Paper GRN no. / System no.',
      width: '190px',
      render: (g) => (
        <button type="button" className="link-button" onClick={() => onOpen(g.id)}
          aria-label={`Open ${g.paper_grn_number ?? g.grn_number}`}>
          <GrnReference paper={g.paper_grn_number} system={g.grn_number} />
        </button>
      ),
    },
    { header: 'Received', width: '110px', render: (g) => <span style={{ whiteSpace: 'nowrap' }}>{g.received_date}</span> },
    { header: 'Customer', render: (g) => <span>{g.customer_name} <span className="field-hint">({g.customer_code})</span></span> },
    { header: 'Customer ref.', render: (g) => g.customer_reference || <span className="field-hint">—</span> },
    { header: 'Lines', width: '70px', render: (g) => g.item_count },
    { header: 'Total qty', width: '100px', render: (g) => g.total_qty.toLocaleString() },
    { header: 'Status', width: '110px', render: (g) => <GrnStatusBadge status={g.status} /> },
    {
      header: '',
      width: '90px',
      render: (g) => (
        <button className="btn btn-secondary btn-sm" onClick={() => onOpen(g.id)}>
          {g.status === 'DRAFT' && can('grns:write') ? 'Edit' : 'View'}
        </button>
      ),
    },
  ];

  const filtersActive = Boolean(search.trim() || customerFilter || statusFilter || dateFrom || dateTo);

  return (
    <div>
      <PageHeader
        title="Goods Received Notes"
        description="Garments received from customers. Confirmed GRNs are locked and become the basis for production and dispatch."
        actionButton={can('grns:write') ? { label: 'New GRN', onClick: onNew } : undefined}
      />
      {flash && <Alert type="success" message={flash} onClose={onClearFlash} />}
      {error && <Alert type="danger" message={error} onClose={() => setError(null)} />}

      <div className="filter-bar">
        <input type="search" className="form-control filter-search" placeholder="Search paper or system GRN no., reference, vehicle…"
          aria-label="Search GRNs" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="form-control filter-select" aria-label="Filter by customer" value={customerFilter}
          onChange={(e) => setCustomerFilter(e.target.value ? Number(e.target.value) : '')}>
          <option value="">All customers</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
        </select>
        <select className="form-control filter-select" aria-label="Filter by status" value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as GrnStatus | '')}>
          <option value="">All statuses</option>
          <option value="DRAFT">Draft</option>
          <option value="CONFIRMED">Confirmed</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
        <input type="date" className="form-control filter-select" aria-label="Received from" value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)} />
        <input type="date" className="form-control filter-select" aria-label="Received to" value={dateTo}
          onChange={(e) => setDateTo(e.target.value)} />
        {filtersActive && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
            setSearch(''); setCustomerFilter(''); setStatusFilter(''); setDateFrom(''); setDateTo('');
          }}>Clear filters</button>
        )}
      </div>

      <DataTable columns={columns} data={rows} keyField="id" isLoading={isLoading}
        emptyMessage={filtersActive ? 'No GRNs match these filters.' : 'No goods received notes yet.'} />

      <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="GRNs" onPageChange={setPage} />
    </div>
  );
};
