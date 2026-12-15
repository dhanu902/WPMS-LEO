import React, { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '../../api/client';
import { productionLotApi } from '../../api/productionLotApi';
import { AllocationFilter, AvailableGrnItem, CustomerLookup } from '../../types';
import { Alert } from '../common/Alert';
import { Column, DataTable } from '../common/DataTable';
import { Pagination } from '../common/Pagination';
import { GrnReference } from '../grns/GrnStatusBadge';
import { AllocationBadge, AllocationBar, InactiveTags, formatDate, qty } from './lotUi';

const PAGE_SIZE = 25;

interface Props {
  customers: CustomerLookup[];
  canWrite: boolean;
  refreshKey: number;
  onAllocate: (item: AvailableGrnItem) => void;
}

/** Items of confirmed GRNs and how much of each is still unallocated. */
export const AvailableItemsTab: React.FC<Props> = ({ customers, canWrite, refreshKey, onAllocate }) => {
  const [rows, setRows] = useState<AvailableGrnItem[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [customerId, setCustomerId] = useState<number | ''>('');
  const [allocation, setAllocation] = useState<AllocationFilter>('open');
  const [page, setPage] = useState(1);
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setIsLoading(true);
    try {
      const res = await productionLotApi.availableItems({
        q: search.trim(), customer_id: customerId, allocation, page, page_size: PAGE_SIZE,
      });
      if (id !== requestId.current) return;
      setRows(res.data);
      setTotal(res.meta?.total ?? res.data.length);
      setError(null);
    } catch (err) {
      if (id === requestId.current) setError(errorMessage(err, 'Failed to load GRN items'));
    } finally {
      if (id === requestId.current) setIsLoading(false);
    }
  }, [search, customerId, allocation, page]);

  useEffect(() => {
    const timer = window.setTimeout(load, search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [load, search, refreshKey]);
  useEffect(() => setPage(1), [search, customerId, allocation]);

  const columns: Column<AvailableGrnItem>[] = [
    { header: 'GRN (paper / system)', width: '150px', render: (r) => <GrnReference paper={r.paper_grn_number} system={r.grn_number} /> },
    { header: 'Date', width: '100px', render: (r) => <span className="nowrap">{formatDate(r.received_date)}</span> },
    {
      header: 'Customer',
      render: (r) => (
        <div className="cell-stack">
          <span className="cell-ellipsis" title={r.customer_name}>{r.customer_name}</span>
          <span className="cell-meta">{r.customer_code} <InactiveTags which="customer" customerActive={r.customer_is_active} /></span>
        </div>
      ),
    },
    {
      header: 'Garment style',
      render: (r) => (
        <div className="cell-stack">
          <span className="mono-strong cell-ellipsis" title={r.style_code}>{r.style_code}</span>
          <span className="cell-meta">{r.style_name ?? ''} <InactiveTags which="style" styleActive={r.style_is_active} /></span>
        </div>
      ),
    },
    { header: 'Received', align: 'right', width: '80px', render: (r) => qty(r.received_qty) },
    { header: 'Allocated', align: 'right', width: '80px', render: (r) => qty(r.allocated_qty) },
    {
      header: 'Available',
      align: 'right',
      width: '110px',
      render: (r) => (
        <div className="cell-stack cell-right">
          <strong>{qty(r.available_qty)}</strong>
          <AllocationBar allocated={r.allocated_qty} received={r.received_qty} />
        </div>
      ),
    },
    { header: 'Status', width: '140px', render: (r) => <AllocationBadge status={r.allocation_status} /> },
  ];
  if (canWrite) {
    columns.push({
      header: '',
      width: '88px',
      align: 'right',
      render: (r) => (
        <button type="button" className="btn btn-primary btn-sm" disabled={r.available_qty <= 0}
          title={r.available_qty <= 0 ? 'Fully allocated — nothing left to allocate' : undefined}
          aria-label={`Allocate from ${r.paper_grn_number ?? r.grn_number} ${r.style_code}`}
          onClick={() => onAllocate(r)}>
          Allocate
        </button>
      ),
    });
  }

  const filtersActive = Boolean(search.trim() || customerId || allocation !== 'open');

  return (
    <div>
      {error && <Alert type="danger" message={error} onClose={() => setError(null)} />}
      <div className="filter-bar">
        <input type="search" className="form-control filter-search" aria-label="Search GRN items"
          placeholder="Search paper/system GRN no., style or customer…" value={search}
          onChange={(e) => setSearch(e.target.value)} />
        <select className="form-control filter-select" aria-label="Filter by customer" value={customerId}
          onChange={(e) => setCustomerId(e.target.value ? Number(e.target.value) : '')}>
          <option value="">All customers</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
        </select>
        <select className="form-control filter-select" aria-label="Filter by allocation" value={allocation}
          onChange={(e) => setAllocation(e.target.value as AllocationFilter)}>
          <option value="open">With quantity available</option>
          <option value="unallocated">Unallocated</option>
          <option value="partial">Partially allocated</option>
          <option value="full">Fully allocated</option>
          <option value="all">All confirmed items</option>
        </select>
        {filtersActive && (
          <button type="button" className="btn btn-secondary btn-sm"
            onClick={() => { setSearch(''); setCustomerId(''); setAllocation('open'); }}>Clear filters</button>
        )}
      </div>
      <DataTable columns={columns} data={rows} keyField="grn_item_id" isLoading={isLoading}
        caption="Confirmed GRN items and their allocation"
        emptyMessage={filtersActive ? 'No GRN items match these filters.'
          : 'No confirmed GRN items with quantity available. Confirm a GRN first, or show all confirmed items.'} />
      <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="items" onPageChange={setPage} />
    </div>
  );
};
