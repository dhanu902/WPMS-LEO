import React, { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '../../api/client';
import { productionLotApi } from '../../api/productionLotApi';
import { CustomerLookup, LotSort, ProductionLotStatus, ProductionLotSummary } from '../../types';
import { Alert } from '../common/Alert';
import { Column, DataTable } from '../common/DataTable';
import { Pagination } from '../common/Pagination';
import { GrnReference } from '../grns/GrnStatusBadge';
import { LotStatusBadge, formatDate, qty } from './lotUi';

const PAGE_SIZE = 25;

interface Props {
  customers: CustomerLookup[];
  refreshKey: number;
  onOpen: (lotId: number) => void;
}

export const LotsTab: React.FC<Props> = ({ customers, refreshKey, onOpen }) => {
  const [rows, setRows] = useState<ProductionLotSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<ProductionLotStatus | ''>('');
  const [customerId, setCustomerId] = useState<number | ''>('');
  const [sort, setSort] = useState<LotSort>('newest');
  const [page, setPage] = useState(1);
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setIsLoading(true);
    try {
      const res = await productionLotApi.list({
        q: search.trim(), status, customer_id: customerId, sort, page, page_size: PAGE_SIZE,
      });
      if (id !== requestId.current) return;
      setRows(res.data);
      setTotal(res.meta?.total ?? res.data.length);
      setError(null);
    } catch (err) {
      if (id === requestId.current) setError(errorMessage(err, 'Failed to load production lots'));
    } finally {
      if (id === requestId.current) setIsLoading(false);
    }
  }, [search, status, customerId, sort, page]);

  useEffect(() => {
    const timer = window.setTimeout(load, search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [load, search, refreshKey]);
  useEffect(() => setPage(1), [search, status, customerId, sort]);

  const columns: Column<ProductionLotSummary>[] = [
    {
      header: 'Lot number',
      width: '170px',
      render: (r) => (
        <div className="cell-stack">
          <button type="button" className="link-button mono-strong" onClick={() => onOpen(r.id)}>{r.lot_number}</button>
          {r.lot_name && <span className="cell-meta">{r.lot_name}</span>}
        </div>
      ),
    },
    { header: 'Paper GRN', width: '160px', render: (r) => <GrnReference paper={r.paper_grn_number} system={r.grn_number} /> },
    { header: 'Customer', render: (r) => <div className="cell-stack"><span>{r.customer_name}</span><span className="cell-meta">{r.customer_code}</span></div> },
    { header: 'Garment style', render: (r) => <span className="mono-strong">{r.style_code}</span> },
    { header: 'Planned qty', align: 'right', width: '110px', render: (r) => qty(r.planned_qty) },
    { header: 'Status', width: '120px', render: (r) => <LotStatusBadge status={r.status} /> },
    { header: 'Created', width: '120px', render: (r) => <span className="nowrap">{formatDate(r.created_at)}</span> },
    {
      header: '',
      width: '90px',
      align: 'right',
      render: (r) => (
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpen(r.id)}
          aria-label={`Open ${r.lot_number}`}>Open</button>
      ),
    },
  ];

  const filtersActive = Boolean(search.trim() || status || customerId);

  return (
    <div>
      {error && <Alert type="danger" message={error} onClose={() => setError(null)} />}
      <div className="filter-bar">
        <input type="search" className="form-control filter-search" aria-label="Search production lots"
          placeholder="Search lot no., name, GRN no., style or customer…" value={search}
          onChange={(e) => setSearch(e.target.value)} />
        <select className="form-control filter-select" aria-label="Filter by lot status" value={status}
          onChange={(e) => setStatus(e.target.value as ProductionLotStatus | '')}>
          <option value="">All statuses</option>
          <option value="DRAFT">Draft</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
        <select className="form-control filter-select" aria-label="Filter by customer" value={customerId}
          onChange={(e) => setCustomerId(e.target.value ? Number(e.target.value) : '')}>
          <option value="">All customers</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
        </select>
        <select className="form-control filter-select" aria-label="Sort lots" value={sort}
          onChange={(e) => setSort(e.target.value as LotSort)}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="lot_number">Lot number</option>
          <option value="qty_desc">Largest quantity</option>
          <option value="qty_asc">Smallest quantity</option>
        </select>
        {filtersActive && (
          <button type="button" className="btn btn-secondary btn-sm"
            onClick={() => { setSearch(''); setStatus(''); setCustomerId(''); }}>Clear filters</button>
        )}
      </div>
      <DataTable columns={columns} data={rows} keyField="id" isLoading={isLoading} caption="Production lots"
        emptyMessage={filtersActive ? 'No production lots match these filters.' : 'No production lots yet.'} />
      <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="lots" onPageChange={setPage} />
    </div>
  );
};
