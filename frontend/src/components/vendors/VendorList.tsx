import React, { useState, useEffect } from 'react';
import { Vendor } from '../../types';
import { vendorApi } from '../../api/vendorApi';
import { PageHeader } from '../common/PageHeader';
import { DataTable, Column } from '../common/DataTable';
import { Alert } from '../common/Alert';
import { useAuth } from '../../auth/AuthContext';
import { errorMessage } from '../../api/client';
import { VendorFormModal } from './VendorFormModal';

export const VendorList: React.FC = () => {
  const { can } = useAuth();
  const canWrite = can('vendors:write');
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [alert, setAlert] = useState<{ type: 'danger' | 'success'; message: string } | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingVendor, setEditingVendor] = useState<Vendor | null>(null);

  const fetchVendors = async () => {
    setIsLoading(true);
    try {
      const res = await vendorApi.getAll();
      setVendors(res.data);
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Failed to load chemical suppliers') });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchVendors();
  }, []);

  const handleCreateOrUpdate = async (formData: Partial<Vendor>) => {
    if (editingVendor) {
      await vendorApi.update(editingVendor.id, formData);
      setAlert({ type: 'success', message: 'Vendor updated successfully' });
    } else {
      await vendorApi.create(formData);
      setAlert({ type: 'success', message: 'Vendor registered successfully' });
    }
    fetchVendors();
  };

  const handleDeactivate = async (id: number) => {
    if (!window.confirm('Are you sure you want to deactivate this vendor?')) return;
    try {
      await vendorApi.delete(id);
      setAlert({ type: 'success', message: 'Vendor marked inactive' });
      fetchVendors();
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Deactivation failed') });
    }
  };

  const allColumns: Column<Vendor>[] = [
    {
      header: 'Code',
      accessor: 'code',
      width: '120px',
      render: (v) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>
          {v.code}
        </span>
      ),
    },
    {
      header: 'Vendor / Company',
      accessor: 'company_name',
      render: (v) => (
        <div>
          <div style={{ fontWeight: 600 }}>{v.company_name}</div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            {v.contact_person ? `Contact: ${v.contact_person}` : ''}
          </div>
        </div>
      ),
    },
    {
      header: 'Communication',
      render: (v) => (
        <div style={{ fontSize: '0.8rem' }}>
          <div>{v.email || '-'}</div>
          <div style={{ color: 'var(--text-muted)' }}>{v.phone || '-'}</div>
        </div>
      ),
    },
    {
      header: 'Terms',
      accessor: 'payment_terms_days',
      width: '110px',
      render: (v) => <span>{v.payment_terms_days} Net Days</span>,
    },
    {
      header: 'Status',
      width: '90px',
      render: (v) => (
        <span className={`badge ${v.is_active ? 'status-success' : 'status-inactive'}`}>
          {v.is_active ? 'Active' : 'Inactive'}
        </span>
      ),
    },
    {
      header: 'Actions',
      width: '150px',
      render: (v) => (
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setEditingVendor(v);
              setIsModalOpen(true);
            }}
          >
            Edit
          </button>
          {v.is_active && (
            <button
              className="btn btn-danger btn-sm"
              onClick={() => handleDeactivate(v.id)}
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
        title="Chemical & Auxiliary Vendors"
        description="Authorized chemical manufacturers, distributors, dyes suppliers, and enzyme providers."
        actionButton={canWrite ? {
          label: 'Register Vendor',
          onClick: () => {
            setEditingVendor(null);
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

      <DataTable
        columns={columns}
        data={vendors}
        keyField="id"
        isLoading={isLoading}
        emptyMessage="No chemical suppliers registered yet. Click '+ Register Vendor' to begin."
      />

      <VendorFormModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        onSubmit={handleCreateOrUpdate}
        initialData={editingVendor}
      />
    </div>
  );
};
