'use client';

import { useCallback, useEffect, useState } from 'react';

import { AdsPanel } from '../../../../components/autopilot/ads-panel';
import { BrandsPanel } from '../../../../components/autopilot/brands-panel';
import { PerformancePanel } from '../../../../components/autopilot/performance-panel';
import { PublisherPanel } from '../../../../components/autopilot/publisher-panel';
import { StudioPanel } from '../../../../components/autopilot/studio-panel';
import { DashboardNav } from '../../../../components/dashboard-nav';
import { failureMessage } from '../../../../lib/api-messages';
import {
  autopilot,
  type AutopilotStatus,
  type Brand,
} from '../../../../lib/autopilot-client';
import { useAuthenticatedUser } from '../../../../lib/use-authenticated-user';
import {
  canEdit,
  canManage,
  useWorkspaceAccess,
} from '../../../../lib/workspace-access';

const TABS = [
  { id: 'brands', label: 'Marcas' },
  { id: 'studio', label: 'Estúdio de conteúdos' },
  { id: 'publisher', label: 'Publicação' },
  { id: 'ads', label: 'Anúncios' },
  { id: 'performance', label: 'Desempenho' },
] as const;

type Tab = (typeof TABS)[number]['id'];

export default function AutopilotPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const [tab, setTab] = useState<Tab>('brands');
  const [brands, setBrands] = useState<Brand[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [brandId, setBrandId] = useState('');
  const [status, setStatus] = useState<AutopilotStatus | null>(null);
  const [error, setError] = useState('');

  const refreshBrands = useCallback(async (select?: string) => {
    try {
      const values = await autopilot.brands();
      setBrands(values);
      setLoaded(true);
      setBrandId((current) => select || current || values[0]?.id || '');
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar as marcas.'));
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    void refreshBrands();
    autopilot
      .status()
      .then(setStatus)
      .catch(() => undefined);
  }, [user, refreshBrands]);

  if (loading || !user)
    return (
      <main className="loading-page">A carregar o Marketing Autopilot…</main>
    );

  const brand = brands.find((item) => item.id === brandId) || null;
  const access = { edit: canEdit(role), manage: canManage(role) };

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Marketing Autopilot</p>
          <h1>Marketing de várias marcas, com aprovação humana</h1>
          <p>
            O Kiko cria, prepara e analisa automaticamente. Publicar, ativar
            anúncios e mudar orçamentos só acontece quando um responsável
            aprova.
          </p>
        </div>
        {brands.length > 0 && (
          <label>
            Marca
            <select
              value={brandId}
              onChange={(event) => setBrandId(event.target.value)}
            >
              {brands.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </section>
      {status && !status.meta_integration_enabled && (
        <p className="autopilot-notice" role="note">
          <strong>Modo de simulação local.</strong> A ligação à Meta (Facebook,
          Instagram, Meta Ads) não está configurada nesta instalação. As
          publicações e os anúncios ficam em simulação neste computador e os
          resultados são simulados, não reais.
        </p>
      )}
      {error && <p className="workflow-alert">{error}</p>}
      <div className="autopilot-tabs" role="tablist" aria-label="Módulos">
        {TABS.map((item) => (
          <button
            key={item.id}
            role="tab"
            type="button"
            id={`tab-${item.id}`}
            aria-selected={tab === item.id}
            aria-controls={`panel-${item.id}`}
            className={tab === item.id ? 'is-active' : ''}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`panel-${tab}`}
        aria-labelledby={`tab-${tab}`}
        className="autopilot-panel"
      >
        {tab === 'brands' && (
          <BrandsPanel
            brands={brands}
            loaded={loaded}
            brand={brand}
            access={access}
            onChanged={refreshBrands}
            onSelect={setBrandId}
          />
        )}
        {tab !== 'brands' && !brand && (
          <p className="empty-state">
            Crie primeiro uma marca no separador Marcas.
          </p>
        )}
        {tab === 'studio' && brand && (
          <StudioPanel brand={brand} access={access} />
        )}
        {tab === 'publisher' && brand && (
          <PublisherPanel brand={brand} access={access} status={status} />
        )}
        {tab === 'ads' && brand && <AdsPanel brand={brand} access={access} />}
        {tab === 'performance' && brand && (
          <PerformancePanel brand={brand} access={access} />
        )}
      </div>
    </main>
  );
}
