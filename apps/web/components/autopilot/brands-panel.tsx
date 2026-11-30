'use client';

import { type FormEvent, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import {
  autopilot,
  type Brand,
  type BrandDetail,
} from '../../lib/autopilot-client';

export type Access = { edit: boolean; manage: boolean };

const FIELDS: { key: keyof Brand; label: string; long?: boolean }[] = [
  { key: 'industry', label: 'Setor' },
  { key: 'description', label: 'Descrição', long: true },
  { key: 'tone_of_voice', label: 'Tom de comunicação', long: true },
  { key: 'target_audience', label: 'Público-alvo', long: true },
  { key: 'products_services', label: 'Produtos e serviços', long: true },
  { key: 'business_goals', label: 'Objetivos comerciais', long: true },
  { key: 'guidelines', label: 'Diretrizes de comunicação', long: true },
  { key: 'words_to_avoid', label: 'Palavras a evitar' },
  { key: 'website', label: 'Website' },
  { key: 'logo_url', label: 'Endereço do logótipo' },
];

const split = (value: string) =>
  value
    .split(/[\s,]+/)
    .map((item) => item.trim())
    .filter(Boolean);

function emptyForm(): Record<string, string> {
  return {
    name: '',
    colors: '',
    default_hashtags: '',
    language: 'pt-PT',
    ...Object.fromEntries(FIELDS.map((field) => [field.key, ''])),
  };
}

function formFrom(brand: Brand): Record<string, string> {
  return {
    name: brand.name,
    colors: brand.colors.join(' '),
    default_hashtags: brand.default_hashtags.join(' '),
    language: brand.language,
    ...Object.fromEntries(
      FIELDS.map((field) => [field.key, String(brand[field.key] ?? '')]),
    ),
  };
}

export function BrandsPanel({
  brands,
  loaded,
  brand,
  access,
  onChanged,
  onSelect,
}: {
  brands: Brand[];
  loaded: boolean;
  brand: Brand | null;
  access: Access;
  onChanged: (select?: string) => Promise<void>;
  onSelect: (id: string) => void;
}) {
  const [mode, setMode] = useState<'view' | 'new' | 'edit'>('view');
  const [form, setForm] = useState<Record<string, string>>(emptyForm);
  const [detail, setDetail] = useState<BrandDetail | null>(null);
  const [asset, setAsset] = useState({ name: '', kind: 'logo', locator: '' });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!brand) {
      setDetail(null);
      return;
    }
    autopilot
      .brand(brand.id)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [brand]);

  useEffect(() => {
    if (loaded && brands.length === 0 && access.edit) setMode('new');
  }, [loaded, brands.length, access.edit]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const value = {
      ...Object.fromEntries(
        FIELDS.map((field) => [field.key, form[field.key]]),
      ),
      name: form.name,
      language: form.language as 'pt-PT' | 'en',
      colors: split(form.colors),
      default_hashtags: split(form.default_hashtags),
    };
    try {
      const saved =
        mode === 'edit' && brand
          ? await autopilot.updateBrand(brand.id, value)
          : await autopilot.createBrand(value);
      setMode('view');
      await onChanged(saved.id);
      onSelect(saved.id);
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível guardar a marca.'));
    } finally {
      setSaving(false);
    }
  }

  if (mode !== 'view')
    return (
      <section className="workflow-panel">
        <h2>{mode === 'edit' ? `Editar ${brand?.name}` : 'Nova marca'}</h2>
        <p>
          Este perfil é o contexto permanente que os agentes usam para escrever
          por esta marca.
        </p>
        {error && <p className="workflow-alert">{error}</p>}
        <form className="workflow-form autopilot-form" onSubmit={save}>
          <label>
            Nome da marca
            <input
              required
              maxLength={160}
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
            />
          </label>
          {FIELDS.map((field) => (
            <label key={field.key}>
              {field.label}
              {field.long ? (
                <textarea
                  value={form[field.key]}
                  onChange={(event) =>
                    setForm({ ...form, [field.key]: event.target.value })
                  }
                />
              ) : (
                <input
                  value={form[field.key]}
                  type={
                    field.key === 'website' || field.key === 'logo_url'
                      ? 'url'
                      : 'text'
                  }
                  onChange={(event) =>
                    setForm({ ...form, [field.key]: event.target.value })
                  }
                />
              )}
            </label>
          ))}
          <label>
            Cores (hexadecimal, separadas por espaço)
            <input
              placeholder="#FF995F #1B1020"
              value={form.colors}
              onChange={(event) =>
                setForm({ ...form, colors: event.target.value })
              }
            />
          </label>
          <label>
            Hashtags da marca
            <input
              placeholder="#pixart #design"
              value={form.default_hashtags}
              onChange={(event) =>
                setForm({ ...form, default_hashtags: event.target.value })
              }
            />
          </label>
          <label>
            Língua dos conteúdos
            <select
              value={form.language}
              onChange={(event) =>
                setForm({ ...form, language: event.target.value })
              }
            >
              <option value="pt-PT">Português (Portugal)</option>
              <option value="en">Inglês</option>
            </select>
          </label>
          <div className="autopilot-actions">
            <button disabled={saving}>Guardar marca</button>
            {brands.length > 0 && (
              <button
                type="button"
                className="secondary-button"
                onClick={() => setMode('view')}
              >
                Cancelar
              </button>
            )}
          </div>
        </form>
      </section>
    );

  return (
    <>
      <section className="workflow-panel">
        <div className="workflow-panel__heading">
          <div>
            <p className="eyebrow">Brand Intelligence</p>
            <h2>{brand ? brand.name : 'Marcas'}</h2>
          </div>
          {access.edit && (
            <div className="autopilot-actions">
              {brand && (
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => {
                    setForm(formFrom(brand));
                    setMode('edit');
                  }}
                >
                  Editar perfil
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setForm(emptyForm());
                  setMode('new');
                }}
              >
                Nova marca
              </button>
            </div>
          )}
        </div>
        {!brand && <p className="empty-state">Ainda não há marcas.</p>}
        {brand && (
          <dl className="autopilot-profile">
            {FIELDS.filter((field) => brand[field.key]).map((field) => (
              <div key={field.key}>
                <dt>{field.label}</dt>
                <dd>{String(brand[field.key])}</dd>
              </div>
            ))}
            {brand.colors.length > 0 && (
              <div>
                <dt>Cores</dt>
                <dd className="autopilot-swatches">
                  {brand.colors.map((color) => (
                    <span key={color}>
                      <i style={{ background: color }} aria-hidden="true" />
                      {color}
                    </span>
                  ))}
                </dd>
              </div>
            )}
            {brand.default_hashtags.length > 0 && (
              <div>
                <dt>Hashtags</dt>
                <dd>{brand.default_hashtags.join(' ')}</dd>
              </div>
            )}
          </dl>
        )}
        {detail && (
          <p className="autopilot-meta">
            {detail.campaign_count} campanhas · {detail.content_count} conteúdos
            · {detail.social_accounts.length} contas sociais
          </p>
        )}
      </section>
      {brand && detail && (
        <section className="workflow-panel">
          <h2>Biblioteca de recursos</h2>
          <p>
            Logótipos, imagens, tipos de letra e modelos da marca, por endereço
            (por exemplo um link partilhado).
          </p>
          <ul className="autopilot-list">
            {detail.assets.map((item) => (
              <li key={item.id}>
                <strong>{item.name}</strong> · {item.kind} ·{' '}
                <a href={item.locator} target="_blank" rel="noreferrer">
                  abrir
                </a>
              </li>
            ))}
          </ul>
          {detail.assets.length === 0 && (
            <p className="empty-state">Nenhum recurso registado.</p>
          )}
          {access.edit && (
            <form
              className="workflow-form autopilot-inline"
              onSubmit={async (event) => {
                event.preventDefault();
                setError('');
                try {
                  await autopilot.addAsset(brand.id, asset);
                  setAsset({ name: '', kind: 'logo', locator: '' });
                  setDetail(await autopilot.brand(brand.id));
                } catch (failure) {
                  setError(
                    failureMessage(failure, 'Não foi possível guardar.'),
                  );
                }
              }}
            >
              <label>
                Nome
                <input
                  required
                  value={asset.name}
                  onChange={(event) =>
                    setAsset({ ...asset, name: event.target.value })
                  }
                />
              </label>
              <label>
                Tipo
                <select
                  value={asset.kind}
                  onChange={(event) =>
                    setAsset({ ...asset, kind: event.target.value })
                  }
                >
                  <option value="logo">Logótipo</option>
                  <option value="image">Imagem</option>
                  <option value="video">Vídeo</option>
                  <option value="font">Tipo de letra</option>
                  <option value="template">Modelo</option>
                  <option value="document">Documento</option>
                  <option value="other">Outro</option>
                </select>
              </label>
              <label>
                Endereço
                <input
                  required
                  type="url"
                  value={asset.locator}
                  onChange={(event) =>
                    setAsset({ ...asset, locator: event.target.value })
                  }
                />
              </label>
              <button>Adicionar recurso</button>
            </form>
          )}
          {error && <p className="workflow-alert">{error}</p>}
        </section>
      )}
    </>
  );
}
