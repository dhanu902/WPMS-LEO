import React, { useState, useEffect } from 'react';
import { ChemicalItem } from '../../types';
import { chemicalApi } from '../../api/chemicalApi';
import { PageHeader } from '../common/PageHeader';
import { DataTable, Column } from '../common/DataTable';
import { Alert } from '../common/Alert';
import { useAuth } from '../../auth/AuthContext';
import { errorMessage } from '../../api/client';
import { ChemicalFormModal } from './ChemicalFormModal';

export const ChemicalList: React.FC = () => {
  const { can } = useAuth();
  const canWrite = can('chemicals:write');
  const [chemicals, setChemicals] = useState<ChemicalItem[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [selectedCategory, setSelectedCategory] = useState<string>('');
  const [isLoading, setIsLoading] = useState(true);
  const [alert, setAlert] = useState<{ type: 'danger' | 'success'; message: string } | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingChemical, setEditingChemical] = useState<ChemicalItem | null>(null);

  const fetchChemicals = async (cat?: string) => {
    setIsLoading(true);
    try {
      const res = await chemicalApi.getAll(cat);
      setChemicals(res.data);
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Failed to load chemical catalog') });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    chemicalApi.getCategories().then((res) => {
      if (res.data) setCategories(res.data);
    }).catch(console.error);

    fetchChemicals();
  }, []);

  const handleCategoryFilter = (cat: string) => {
    setSelectedCategory(cat);
    fetchChemicals(cat);
  };

  const handleCreateOrUpdate = async (formData: Partial<ChemicalItem>) => {
    if (editingChemical) {
      await chemicalApi.update(editingChemical.id, formData);
      setAlert({ type: 'success', message: 'Chemical item updated successfully' });
    } else {
      await chemicalApi.create(formData);
      setAlert({ type: 'success', message: 'Chemical item registered successfully' });
    }
    fetchChemicals(selectedCategory);
  };

  const handleDeactivate = async (id: number) => {
    if (!window.confirm('Are you sure you want to deactivate this chemical item?')) return;
    try {
      await chemicalApi.delete(id);
      setAlert({ type: 'success', message: 'Chemical marked inactive' });
      fetchChemicals(selectedCategory);
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Deactivation failed') });
    }
  };

  const allColumns: Column<ChemicalItem>[] = [
    {
      header: 'Code',
      accessor: 'code',
      width: '130px',
      render: (c) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>
          {c.code}
        </span>
      ),
    },
    {
      header: 'Item Name & Details',
      accessor: 'name',
      render: (c) => (
        <div>
          <div style={{ fontWeight: 600 }}>{c.name}</div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            {c.hazard_class ? `Hazard: ${c.hazard_class}` : 'Standard Handling'}
          </div>
        </div>
      ),
    },
    {
      header: 'Category',
      accessor: 'category',
      width: '130px',
      render: (c) => (
        <span className="badge badge-info">{c.category}</span>
      ),
    },
    {
      header: 'Stock Balance',
      width: '140px',
      render: (c) => {
        const stockNum = parseFloat(c.current_stock_total || '0');
        const reorderNum = parseFloat(c.reorder_level || '0');
        const isLow = stockNum <= reorderNum;
        return (
          <div>
            <div style={{ fontWeight: 600, color: isLow ? 'var(--danger-text)' : 'inherit' }}>
              {stockNum.toLocaleString()} {c.uom}
            </div>
            <div style={{ fontSize: '0.725rem', color: isLow ? 'var(--danger)' : 'var(--text-muted)' }}>
              Reorder: {reorderNum.toLocaleString()} {c.uom} {isLow ? '⚠️ Low' : ''}
            </div>
          </div>
        );
      },
    },
    {
      header: 'WAVCO Unit Cost',
      accessor: 'moving_avg_unit_cost',
      width: '130px',
      render: (c) => {
        const costNum = parseFloat(c.moving_avg_unit_cost || '0');
        return (
          <div>
            <span style={{ fontWeight: 600 }}>${costNum.toFixed(2)}</span>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}> /{c.uom}</span>
          </div>
        );
      },
    },
    {
      header: 'Status',
      width: '90px',
      render: (c) => (
        <span className={`badge ${c.is_active ? 'status-success' : 'status-inactive'}`}>
          {c.is_active ? 'Active' : 'Inactive'}
        </span>
      ),
    },
    {
      header: 'Actions',
      width: '140px',
      render: (c) => (
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setEditingChemical(c);
              setIsModalOpen(true);
            }}
          >
            Edit
          </button>
          {c.is_active && (
            <button
              className="btn btn-danger btn-sm"
              onClick={() => handleDeactivate(c.id)}
            >
              Disable
            </button>
          )}
        </div>
      ),
    },
  ];
  // Users without write permission do not see Edit/Disable (the API would refuse anyway).
  const columns = allColumns.filter((col) => canWrite || col.header !== 'Actions');

  return (
    <div>
      <PageHeader
        title="Chemical Inventory Master"
        description="Catalog of enzymes, bleaching agents, softeners, dyestuffs, resins and stone auxiliaries."
        actionButton={canWrite ? {
          label: 'Register Chemical',
          onClick: () => {
            setEditingChemical(null);
            setIsModalOpen(true);
          },
        } : undefined}
      />

      {alert && (
        <Alert
          type={alert.type}
          message={alert.message}
          onClose={() => setAlert(null)}
        />
      )}

      {/* Filter Toolbar */}
      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap', alignItems: 'center' }}>
        <span style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-muted)' }}>
          Category:
        </span>
        <button
          className={`btn btn-sm ${selectedCategory === '' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => handleCategoryFilter('')}
        >
          All
        </button>
        {categories.map((cat) => (
          <button
            key={cat}
            className={`btn btn-sm ${selectedCategory === cat ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => handleCategoryFilter(cat)}
          >
            {cat}
          </button>
        ))}
      </div>

      <DataTable
        columns={columns}
        data={chemicals}
        keyField="id"
        isLoading={isLoading}
        emptyMessage="No chemical products found in this category. Click '+ Register Chemical' to create one."
      />

      <ChemicalFormModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        onSubmit={handleCreateOrUpdate}
        initialData={editingChemical}
      />
    </div>
  );
};
