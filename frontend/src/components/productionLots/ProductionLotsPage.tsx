import React, { useCallback, useEffect, useState } from 'react';
import { errorMessage } from '../../api/client';
import { productionLotApi } from '../../api/productionLotApi';
import { lookupApi } from '../../api/styleApi';
import { useAuth } from '../../auth/AuthContext';
import { AvailableGrnItem, CustomerLookup, ProductionLotTotals } from '../../types';
import { Alert } from '../common/Alert';
import { PageHeader } from '../common/PageHeader';
import { AvailableItemsTab } from './AvailableItemsTab';
import { LotDetailModal } from './LotDetailModal';
import { LotFormModal } from './LotFormModal';
import { LotsTab } from './LotsTab';
import { qty } from './lotUi';

type TabId = 'items' | 'lots';
type Notice = { type: 'success' | 'danger' | 'info'; message: string } | null;

/**
 * Production Lots: allocate portions of confirmed GRN items to draft lots.
 * Summary cards are global totals over all confirmed GRN items; the table
 * filters below do not change them.
 */
export const ProductionLotsPage: React.FC = () => {
  const { can } = useAuth();
  const canWrite = can('production_lots:write');
  const [tab, setTab] = useState<TabId>('items');
  const [totals, setTotals] = useState<ProductionLotTotals | null>(null);
  const [totalsError, setTotalsError] = useState<string | null>(null);
  const [customers, setCustomers] = useState<CustomerLookup[]>([]);
  const [notice, setNotice] = useState<Notice>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [createFor, setCreateFor] = useState<{ item: AvailableGrnItem | null } | null>(null);
  const [openLotId, setOpenLotId] = useState<number | null>(null);

  const loadTotals = useCallback(async () => {
    try {
      const res = await productionLotApi.summary();
      setTotals(res.data);
      setTotalsError(null);
    } catch (err) {
      setTotalsError(errorMessage(err, 'Failed to load the allocation summary'));
    }
  }, []);

  useEffect(() => { loadTotals(); }, [loadTotals, refreshKey]);
  useEffect(() => {
    lookupApi.customers().then((res) => setCustomers(res.data)).catch(() => setCustomers([]));
  }, []);

  /** Refresh summary cards and both tables after any change. */
  const refreshAll = () => setRefreshKey((k) => k + 1);

  // `look` is presentation only (card colour); `tone` keeps its existing meaning.
  const cards: { label: string; value: string; hint: string; tone?: string; look: string }[] = totals ? [
    { label: 'Confirmed received', value: qty(totals.confirmed_received_qty), hint: `pcs · ${totals.confirmed_item_count} GRN item(s)`, look: 'navy' },
    { label: 'Allocated to lots', value: qty(totals.allocated_qty), hint: 'pcs reserved by draft lots', tone: 'info', look: 'blue' },
    { label: 'Unallocated', value: qty(totals.unallocated_qty), hint: 'pcs not yet in a lot', tone: totals.unallocated_qty > 0 ? 'warning' : undefined, look: 'amber' },
    { label: 'Draft lots', value: qty(totals.draft_lot_count), hint: `${totals.cancelled_lot_count} cancelled`, look: 'plain' },
  ] : [];

  return (
    <div>
      <PageHeader
        title="Production Lots"
        description="Manage garment allocations and production planning."
        actionButton={canWrite ? { label: 'Create Lot', onClick: () => setCreateFor({ item: null }) } : undefined}
      />
      {notice && <Alert type={notice.type} message={notice.message} onClose={() => setNotice(null)} />}

      <section className="kpi-grid" aria-label="Allocation summary (all confirmed GRNs)">
        {totalsError && <Alert type="danger" message={totalsError} />}
        {!totals && !totalsError && <div className="kpi-card kpi-loading" aria-busy="true">Loading summary…</div>}
        {cards.map((c) => (
          <div key={c.label} className={`kpi-card kpi-look-${c.look} ${c.tone ? `kpi-${c.tone}` : ''}`} data-testid="kpi-card">
            <span className="kpi-chip" aria-hidden="true" />
            <div className="kpi-label">{c.label}</div>
            <div className="kpi-value">{c.value}</div>
            <div className="kpi-hint">{c.hint}</div>
          </div>
        ))}
      </section>
      {totals && <p className="kpi-note">Totals cover all confirmed GRNs and are not affected by the filters below.</p>}

      <div className="tabs" role="tablist" aria-label="Production lot views">
        <button type="button" role="tab" id="tab-items" aria-controls="panel-items" aria-selected={tab === 'items'}
          className={`tab ${tab === 'items' ? 'active' : ''}`} onClick={() => setTab('items')}>
          Available GRN Items
        </button>
        <button type="button" role="tab" id="tab-lots" aria-controls="panel-lots" aria-selected={tab === 'lots'}
          className={`tab ${tab === 'lots' ? 'active' : ''}`} onClick={() => setTab('lots')}>
          Production Lots
        </button>
      </div>

      <div role="tabpanel" id="panel-items" aria-labelledby="tab-items" hidden={tab !== 'items'}>
        {tab === 'items' && (
          <AvailableItemsTab
            customers={customers}
            canWrite={canWrite}
            refreshKey={refreshKey}
            onAllocate={(item) => setCreateFor({ item })}
          />
        )}
      </div>
      <div role="tabpanel" id="panel-lots" aria-labelledby="tab-lots" hidden={tab !== 'lots'}>
        {tab === 'lots' && (
          <LotsTab customers={customers} refreshKey={refreshKey} onOpen={(id) => setOpenLotId(id)} />
        )}
      </div>

      {createFor && (
        <LotFormModal
          key={createFor.item ? `create-${createFor.item.grn_item_id}` : 'create'}
          mode="create"
          initialItem={createFor.item}
          onClose={() => setCreateFor(null)}
          onSaved={(lot) => {
            setNotice({ type: 'success', message: `Production lot ${lot.lot_number} created (${qty(lot.planned_qty)} pcs).` });
            setCreateFor(null);
            refreshAll();
          }}
        />
      )}
      {openLotId !== null && (
        <LotDetailModal
          key={openLotId}
          lotId={openLotId}
          canWrite={canWrite}
          onClose={() => setOpenLotId(null)}
          onChanged={(message) => { setNotice({ type: 'success', message }); refreshAll(); }}
        />
      )}
    </div>
  );
};
