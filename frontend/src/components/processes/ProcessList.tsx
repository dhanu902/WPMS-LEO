import React, { useState, useEffect } from 'react';
import { ProcessDefinition, Machine } from '../../types';
import { processApi } from '../../api/processApi';
import { PageHeader } from '../common/PageHeader';
import { DataTable, Column } from '../common/DataTable';
import { Alert } from '../common/Alert';
import { useAuth } from '../../auth/AuthContext';
import { errorMessage } from '../../api/client';
import { ProcessFormModal } from './ProcessFormModal';
import { MachineFormModal } from './MachineFormModal';

type ProcessSubTab = 'processes' | 'machines';

interface ProcessListProps {
  initialTab: ProcessSubTab;
  onTabChange: (tab: ProcessSubTab) => void;
}

export const ProcessList: React.FC<ProcessListProps> = ({ initialTab, onTabChange, }) => {
  const { can } = useAuth();
  const canReadProcesses = can('processes:read');
  const canWriteProcesses = can('processes:write');
  const canReadMachines = can('machines:read');
  const canWriteMachines = can('machines:write');
  const [processes, setProcesses] = useState<ProcessDefinition[]>([]);
  const [machines, setMachines] = useState<Machine[]>([]);
  const [activeSubTab, setActiveSubTab] = useState<ProcessSubTab>(initialTab);

  useEffect(() => { setActiveSubTab(initialTab); }, [initialTab]);

  const [isLoading, setIsLoading] = useState(true);
  const [alert, setAlert] = useState<{ type: 'danger' | 'success'; message: string } | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingProcess, setEditingProcess] = useState<ProcessDefinition | null>(null);
  const [isMachineModalOpen, setIsMachineModalOpen] = useState(false);
  const [editingMachine, setEditingMachine] = useState<Machine | null>(null);

  const openMachineModal = (machine: Machine | null) => {
    setEditingMachine(machine);
    setIsMachineModalOpen(true);
  };

  const handleCreateOrUpdateMachine = async (formData: Partial<Machine>) => {
    if (editingMachine) {
      await processApi.updateMachine(editingMachine.id, formData);
      setAlert({ type: 'success', message: `Machine ${editingMachine.code} updated successfully` });
    } else {
      await processApi.createMachine(formData);
      setAlert({ type: 'success', message: 'Machine registered successfully' });
    }
    await fetchData();
  };

  const fetchData = async () => {
    setIsLoading(true);
    try {
      // Only request what this user may see (e.g. a Quality Inspector
      // reads processes but not machines).
      const [procRes, macRes] = await Promise.all([
        canReadProcesses ? processApi.getAll() : Promise.resolve(null),
        canReadMachines ? processApi.getMachines() : Promise.resolve(null),
      ]);
      setProcesses(procRes?.data ?? []);
      setMachines(macRes?.data ?? []);
    } catch (err: unknown) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Failed to load process data') });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleCreateOrUpdateProcess = async (formData: Partial<ProcessDefinition>) => {
    if (editingProcess) {
      await processApi.update(editingProcess.id, formData);
      setAlert({ type: 'success', message: 'Process definition updated successfully' });
    } else {
      await processApi.create(formData);
      setAlert({ type: 'success', message: 'Process definition created successfully' });
    }
    fetchData();
  };

  const handleDeactivateProcess = async (id: number) => {
    if (!window.confirm('Are you sure you want to deactivate this process?')) return;
    try {
      await processApi.delete(id);
      setAlert({ type: 'success', message: 'Process marked inactive' });
      fetchData();
    } catch (err: any) {
      setAlert({ type: 'danger', message: errorMessage(err, 'Deactivation failed') });
    }
  };

  const allProcessColumns: Column<ProcessDefinition>[] = [
    {
      header: 'Code',
      accessor: 'code',
      width: '140px',
      render: (p) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>
          {p.code}
        </span>
      ),
    },
    {
      header: 'Process Name',
      accessor: 'name',
      render: (p) => <div style={{ fontWeight: 600 }}>{p.name}</div>,
    },
    {
      header: 'Category / Stage',
      accessor: 'category',
      width: '140px',
      render: (p) => <span className="badge badge-info">{p.category}</span>,
    },
    {
      header: 'Cycle Parameters',
      render: (p) => (
        <div style={{ fontSize: '0.8rem' }}>
          <div>Duration: <strong>{p.standard_duration_minutes} mins</strong></div>
          <div style={{ color: 'var(--text-muted)' }}>
            Ratio: {p.standard_liquor_ratio} | Temp: {p.standard_temp_celsius ? `${p.standard_temp_celsius}°C` : 'Ambient'}
          </div>
        </div>
      ),
    },
    {
      header: 'Status',
      width: '90px',
      render: (p) => (
        <span className={`badge ${p.is_active ? 'status-success' : 'status-inactive'}`}>
          {p.is_active ? 'Active' : 'Inactive'}
        </span>
      ),
    },
    {
      header: 'Actions',
      width: '140px',
      render: (p) => (
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setEditingProcess(p);
              setIsModalOpen(true);
            }}
          >
            Edit
          </button>
          {p.is_active && (
            <button
              className="btn btn-danger btn-sm"
              onClick={() => handleDeactivateProcess(p.id)}
            >
              Disable
            </button>
          )}
        </div>
      ),
    },
  ];
  const processColumns = allProcessColumns.filter((col) => canWriteProcesses || col.header !== 'Actions');

  const allMachineColumns: Column<Machine>[] = [
    {
      header: 'Code',
      accessor: 'code',
      width: '130px',
      render: (m) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--primary-text)' }}>
          {m.code}
        </span>
      ),
    },
    {
      header: 'Machine Equipment Name',
      accessor: 'name',
      render: (m) => <div style={{ fontWeight: 600 }}>{m.name}</div>,
    },
    {
      header: 'Equipment Type',
      accessor: 'machine_type',
      width: '180px',
    },
    {
      header: 'Rated Capacity',
      accessor: 'max_capacity_kg',
      width: '140px',
      render: (m) => {
        const capNum = parseFloat(m.max_capacity_kg || '0');
        return <span><strong>{capNum.toFixed(1)}</strong> kg / batch</span>;
      },
    },
    {
      header: 'Operational Status',
      width: '120px',
      render: (m) => (
        <span className={`badge ${m.is_operational ? 'status-success' : 'status-inactive'}`}>
          {m.is_operational ? 'Operational' : 'Maintenance'}
        </span>
      ),
    },
    {
      header: 'Actions',
      width: '90px',
      render: (m) => (
        <button className="btn btn-secondary btn-sm" onClick={() => openMachineModal(m)}>
          Edit
        </button>
      ),
    },
  ];
  const machineColumns = allMachineColumns.filter((col) => canWriteMachines || col.header !== 'Actions');

  return (
    <div>
      <PageHeader
        title="Washing Processes & Floor Equipment"
        description="Standardized technical recipes, cycle times, temperature controls, and machine capacity registry."
        actionButton={
          activeSubTab === 'processes'
            ? canWriteProcesses
              ? {
                  label: 'Define Process',
                  onClick: () => {
                    setEditingProcess(null);
                    setIsModalOpen(true);
                  },
                }
              : undefined
            : canWriteMachines
              ? { label: 'Register Machine', onClick: () => openMachineModal(null) }
              : undefined
        }
      />

      {alert && (
        <Alert
          type={alert.type}
          message={alert.message}
          onClose={() => setAlert(null)}
        />
      )}

      {/* Sub Tabs */}
      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1.25rem' }}>
        {canReadProcesses && (
          <button
            className={`btn ${activeSubTab === 'processes' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => onTabChange('processes')}
          >
            Washing & Finishing Recipes ({processes.length})
          </button>
        )}
        {canReadMachines && (
          <button
            className={`btn ${activeSubTab === 'machines' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => onTabChange('machines')}
          >
            Plant Machinery & Washers ({machines.length})
          </button>
        )}
      </div>

      {activeSubTab === 'processes' ? (
        <DataTable
          columns={processColumns}
          data={processes}
          keyField="id"
          isLoading={isLoading}
          emptyMessage="No processes defined yet. Click '+ Define Process' to create standard recipes."
        />
      ) : (
        <DataTable
          columns={machineColumns}
          data={machines}
          keyField="id"
          isLoading={isLoading}
          emptyMessage="No machines registered. Equipment records will populate here."
        />
      )}

      <ProcessFormModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        onSubmit={handleCreateOrUpdateProcess}
        initialData={editingProcess}
      />
      <MachineFormModal
        isOpen={isMachineModalOpen}
        onClose={() => setIsMachineModalOpen(false)}
        onSubmit={handleCreateOrUpdateMachine}
        machine={editingMachine}
      />
    </div>
  );
};
