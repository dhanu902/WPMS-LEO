import React, { useState } from 'react';
import { GrnList } from './GrnList';
import { GrnEditor } from './GrnEditor';
import { GrnDetail } from './GrnDetail';

type View = { mode: 'list' } | { mode: 'new' } | { mode: 'open'; id: number; notice?: string };

/** Goods Received Notes: list → create/edit draft → read-only confirmed view. */
export const GrnModule: React.FC = () => {
  const [view, setView] = useState<View>({ mode: 'list' });
  const [flash, setFlash] = useState<string | null>(null);

  const backToList = (message?: string) => {
    setFlash(message ?? null);
    setView({ mode: 'list' });
  };

  if (view.mode === 'new') {
    return (
      <GrnEditor
        key="new"
        onBack={() => backToList()}
        onSaved={(grn) => setView({ mode: 'open', id: grn.id, notice: `Draft ${grn.paper_grn_number ?? grn.grn_number} saved (system no. ${grn.grn_number}).` })}
      />
    );
  }
  if (view.mode === 'open') {
    return <GrnDetail key={view.id} grnId={view.id} initialNotice={view.notice} onBack={backToList} />;
  }
  return (
    <GrnList
      flash={flash}
      onClearFlash={() => setFlash(null)}
      onNew={() => setView({ mode: 'new' })}
      onOpen={(id) => setView({ mode: 'open', id })}
    />
  );
};
