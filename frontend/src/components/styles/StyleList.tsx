import React, { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '../../api/client';
import { lookupApi, styleApi } from '../../api/styleApi';
import { useAuth } from '../../auth/AuthContext';
import { CustomerLookup, GarmentStyle, StyleListFilters } from '../../types';
import { Alert } from '../common/Alert';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { Column, DataTable } from '../common/DataTable';
import { PageHeader } from '../common/PageHeader';
import { Pagination } from '../common/Pagination';
import { StyleFormModal } from './StyleFormModal';

type Notice = { type: 'success' | 'danger' | 'info'; message: string } | null;
const PAGE_SIZE = 50;

/** Garment style master: customer-specific style numbers. Never deleted, only deactivated. */
export const StyleList: React.FC = () => {
  const { can } = useAuth();
  const canWrite = can('styles:write');

  const [customers, setCustomers] = useState<CustomerLookup[]>([]);
  const [customersLoading, setCustomersLoading] = useState(true);
  const [styles, setStyles] = useState<GarmentStyle[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [notice, setNotice] = useState<Notice>(null);

  const [search, setSearch] = useState('');
  const [customerFilter, setCustomerFilter] = useState<number | ''>('');
  const [statusFilter, setStatusFilter] = useState<StyleListFilters['status']>('all');
  const [page, setPage] = useState(1);

  const [formFor, setFormFor] = useState<{ style: GarmentStyle | null } | null>(null);
  const [statusFor, setStatusFor] = useState<GarmentStyle | null>(null);
  const requestId = useRef(0);

  useEffect(() => {
    lookupApi.customers().then((res) => setCustomers(res.data))
      .catch((err) => setNotice({ type: 'danger', message: errorMessage(err, 'Failed to load customers') }))
      .finally(() => setCustomersLoading(false));
  }, []);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setIsLoading(true);
    try {
      const res = await styleApi.list({
        q: search.trim(), customer_id: customerFilter, status: statusFilter, page, page_size: PAGE_SIZE,
      });
      if (id !== requestId.current) return;
      setStyles(res.data);
      setTotal(res.meta?.total ?? res.data.length);
    } catch (err) {
      if (id === requestId.current) setNotice({ type: 'danger', message: errorMessage(err, 'Failed to load styles') });
    } finally {
      if (id === requestId.current) setIsLoading(false);
    }
  }, [search, customerFilter, statusFilter, page]);

  useEffect(() => {
    const timer = window.setTimeout(load, search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [load, search]);

  // Any filter change returns to the first page.
  useEffect(() => setPage(1), [search, customerFilter, statusFilter]);

  const handleSaved = async (style: GarmentStyle, reused: boolean) => {
    setNotice(reused
      ? { type: 'info', message: `Style ${style.style_code} already exists for ${style.customer_name}; no duplicate was created.` }
      : { type: 'success', message: `Style ${style.style_code} saved.` });
    await load();
  };

  const handleStatus = async () => {
    if (!statusFor) return;
    const res = await styleApi.setStatus(statusFor.id, !statusFor.is_active);
    setNotice({ type: 'success', message: `Style ${res.data.style_code} is now ${res.data.is_active ? 'active' : 'inactive'}.` });
    await load();
  };

  const openEdit = async (row: GarmentStyle) => {
    try {
      const res = await styleApi.get(row.id); // includes in_use (locks the number)
      setFormFor({ style: res.data });
    } catch (err) {
      setNotice({ type: 'danger', message: errorMessage(err, 'Failed to load the style') });
    }
  };

  const columns: Column<GarmentStyle>[] = [
    {
      header: 'Style number',
      width: '180px',
      render: (s) => <span className="mono-strong">{s.style_code}</span>,
    },
    { header: 'Style name', render: (s) => s.style_name || <span className="field-hint">—</span> },
    {
      header: 'Customer',
      render: (s) => <span>{s.customer_name} <span className="field-hint">({s.customer_code})</span></span>,
    },
    { header: 'Garment type', render: (s) => s.garment_type || <span className="field-hint">—</span> },
    { header: 'Unit weight (kg)', width: '120px', render: (s) => s.standard_unit_weight_kg },
    {
      header: 'Status',
      width: '100px',
      render: (s) => <span className={`badge ${s.is_active ? 'status-success' : 'status-inactive'}`}>{s.is_active ? 'Active' : 'Inactive'}</span>,
    },
  ];
  if (canWrite) {
    columns.push({
      header: 'Actions',
      width: '190px',
      render: (s) => (
        <div className="row-actions">
          <button className="btn btn-secondary btn-sm" onClick={() => openEdit(s)}>Edit</button>
          <button className={`btn btn-sm ${s.is_active ? 'btn-danger' : 'btn-secondary'}`} onClick={() => setStatusFor(s)}>
            {s.is_active ? 'Deactivate' : 'Activate'}
          </button>
        </div>
      ),
    });
  }

  const filtersActive = Boolean(search.trim() || customerFilter || statusFilter !== 'all');

  return (
    <div>
      <PageHeader
        title="Garment Styles"
        description="Customer style numbers, kept exactly as the customer uses them. Styles are deactivated, never deleted."
        actionButton={canWrite ? { label: 'Register Style', onClick: () => setFormFor({ style: null }) } : undefined}
      />
      {notice && <Alert type={notice.type} message={notice.message} onClose={() => setNotice(null)} />}

      <div className="filter-bar">
        <input type="search" className="form-control filter-search" placeholder="Search style number, name or customer…"
          aria-label="Search styles" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="form-control filter-select" aria-label="Filter by customer" value={customerFilter}
          onChange={(e) => setCustomerFilter(e.target.value ? Number(e.target.value) : '')}>
          <option value="">All customers</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
        </select>
        <select className="form-control filter-select" aria-label="Filter by status" value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as StyleListFilters['status'])}>
          <option value="all">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </select>
        {filtersActive && (
          <button type="button" className="btn btn-secondary btn-sm"
            onClick={() => { setSearch(''); setCustomerFilter(''); setStatusFilter('all'); }}>Clear filters</button>
        )}
      </div>

      <DataTable columns={columns} data={styles} keyField="id" isLoading={isLoading}
        emptyMessage={filtersActive ? 'No styles match these filters.' : 'No garment styles registered yet.'} />

      <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="styles" onPageChange={setPage} />

      {formFor && (
        <StyleFormModal key={formFor.style ? `edit-${formFor.style.id}` : 'create'} style={formFor.style}
          customers={customers} customersLoading={customersLoading} onClose={() => setFormFor(null)} onSaved={handleSaved} />
      )}
      <ConfirmDialog
        isOpen={Boolean(statusFor)}
        title={statusFor?.is_active ? 'Deactivate style?' : 'Activate style?'}
        message={statusFor?.is_active
          ? <>Deactivate <strong>{statusFor?.style_code}</strong> ({statusFor?.customer_name})? It can no longer be added to goods received notes, and drafts that use it cannot be confirmed. History is kept.</>
          : <>Activate <strong>{statusFor?.style_code}</strong> ({statusFor?.customer_name}) so it can be received again?</>}
        confirmLabel={statusFor?.is_active ? 'Deactivate' : 'Activate'}
        tone={statusFor?.is_active ? 'danger' : 'primary'}
        onConfirm={handleStatus}
        onClose={() => setStatusFor(null)}
      />
    </div>
  );
};
