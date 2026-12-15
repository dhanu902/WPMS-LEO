import React, { useState, useEffect } from 'react';
import { Customer, CustomerCreatePayload, CustomerUpdatePayload } from '../../types';
import { customerApi } from '../../api/customerApi';
import { PageHeader } from '../common/PageHeader';
import { DataTable, Column } from '../common/DataTable';
import { Alert } from '../common/Alert';
import { useAuth } from '../../auth/AuthContext';
import { errorMessage } from '../../api/client';
import { CustomerFormModal } from './CustomerFormModal';
import { ConfirmDialog } from '../common/ConfirmDialog';

export const CustomerList: React.FC = () => {
  const { can } = useAuth();
  const canWrite = can('customers:write');
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [alert, setAlert] = useState<{ type: 'danger' | 'success' | 'info'; message: string } | null>(null);
  // `form` is null while closed; { customer: null } = register; otherwise edit that customer.
  const [form, setForm] = useState<{ customer: Customer | null } | null>(null);
  const [openingId, setOpeningId] = useState<number | null>(null);
  const [statusFor, setStatusFor] = useState<Customer | null>(null);

  const fetchCustomers = async () => {
    setIsLoading(true);
    try {
      const res = await customerApi.getAll();
      setCustomers(res.data);
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Failed to load customers') });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchCustomers();
  }, []);

  const handleCreate = async (payload: CustomerCreatePayload) => {
    await customerApi.create(payload);
    setAlert({ type: 'success', message: `Customer ${payload.code} registered successfully` });
    fetchCustomers();
  };

  const handleUpdate = async (id: number, changes: CustomerUpdatePayload) => {
    const res = await customerApi.update(id, changes);
    setAlert({ type: 'success', message: `Customer ${res.data.code} updated successfully` });
    fetchCustomers();
  };

  /** Load the customer's current saved values before opening the edit form. */
  const openEdit = async (c: Customer) => {
    setOpeningId(c.id);
    try {
      const res = await customerApi.getById(c.id);
      setForm({ customer: res.data });
    } catch (err) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Failed to load the customer') });
    } finally {
      setOpeningId(null);
    }
  };

  const handleStatus = async () => {
    if (!statusFor) return;
    const res = await customerApi.setStatus(statusFor.id, !statusFor.is_active);
    setAlert({ type: 'success', message: `Customer ${res.data.code} is now ${res.data.is_active ? 'active' : 'inactive'}.` });
    fetchCustomers();
  };

  const allColumns: Column<Customer>[] = [
    {
      header: 'Code',
      accessor: 'code',
      width: '120px',
      render: (c) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>
          {c.code}
        </span>
      ),
    },
    {
      header: 'Company Name',
      accessor: 'company_name',
      render: (c) => (
        <div>
          <div style={{ fontWeight: 600 }}>{c.company_name}</div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            {c.contact_person ? `Attn: ${c.contact_person}` : ''}
          </div>
        </div>
      ),
    },
    {
      header: 'Contact Info',
      render: (c) => (
        <div style={{ fontSize: '0.8rem' }}>
          <div>{c.email || '-'}</div>
          <div style={{ color: 'var(--text-muted)' }}>{c.phone || '-'}</div>
        </div>
      ),
    },
    {
      header: 'Credit Terms',
      render: (c) => {
        const limitNum = parseFloat(c.credit_limit || '0');
        return (
          <div>
            <div>{c.payment_terms_days} Days</div>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              Limit: ${limitNum.toLocaleString()}
            </div>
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
      width: '190px',
      render: (c) => (
        <div className="row-actions">
          <button className="btn btn-secondary btn-sm" disabled={openingId === c.id} onClick={() => openEdit(c)}>
            {openingId === c.id ? 'Opening…' : 'Edit'}
          </button>
          <button className={`btn btn-sm ${c.is_active ? 'btn-danger' : 'btn-secondary'}`} onClick={() => setStatusFor(c)}>
            {c.is_active ? 'Deactivate' : 'Activate'}
          </button>
        </div>
      ),
    },
  ];
  // Users without write permission do not see Edit/Disable (the API would refuse anyway).
  const columns = allColumns.filter((col) => canWrite || col.header !== 'Actions');

  return (
    <div>
      <PageHeader
        title="Garment Manufacturers (Customers)"
        description="Master directory of apparel exporters, contracted processes, and historical credit profiles."
        actionButton={canWrite ? {
          label: 'Register Customer',
          onClick: () => setForm({ customer: null }),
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
        data={customers}
        keyField="id"
        isLoading={isLoading}
        emptyMessage="No customer accounts registered yet. Click '+ Register Customer' to get started."
      />

      {form && (
        <CustomerFormModal
          key={form.customer ? `edit-${form.customer.id}-${form.customer.updated_at ?? ''}` : 'create'}
          customer={form.customer}
          onClose={() => setForm(null)}
          onCreate={handleCreate}
          onUpdate={handleUpdate}
          onNoChanges={() => setAlert({ type: 'info', message: 'No changes to save.' })}
        />
      )}

      <ConfirmDialog
        isOpen={Boolean(statusFor)}
        title={statusFor?.is_active ? 'Deactivate customer?' : 'Activate customer?'}
        message={statusFor?.is_active
          ? <>Deactivate <strong>{statusFor?.company_name}</strong> ({statusFor?.code})? New garment styles and goods received notes cannot be created for an inactive customer, and its draft GRNs cannot be confirmed. All existing records stay available.</>
          : <>Activate <strong>{statusFor?.company_name}</strong> ({statusFor?.code})? New styles and goods received notes can then be recorded for this customer again.</>}
        confirmLabel={statusFor?.is_active ? 'Deactivate' : 'Activate'}
        tone={statusFor?.is_active ? 'danger' : 'primary'}
        onConfirm={handleStatus}
        onClose={() => setStatusFor(null)}
      />
    </div>
  );
};
