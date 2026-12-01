'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import { type Asset, productivity } from '../../lib/productivity-client';
import { useAutopilotJob } from '../../lib/use-autopilot-job';

const SIZES: [string, string][] = [
  ['square', 'Quadrada'],
  ['portrait', 'Vertical 4:5'],
  ['story', 'Story 9:16'],
  ['landscape', 'Horizontal'],
];

function Thumbnail({ asset }: { asset: Asset }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    let active = true;
    let created = '';
    productivity
      .mediaUrl(asset.id)
      .then((value) => {
        created = value;
        if (active) setUrl(value);
      })
      .catch(() => undefined);
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [asset.id]);
  if (!url)
    return <div className="autopilot-thumb is-loading" aria-hidden="true" />;
  return (
    <a href={url} download={`${asset.name}.png`} className="autopilot-thumb">
      {/* eslint-disable-next-line @next/next/no-img-element -- local blob URL */}
      <img
        src={url}
        alt={String(asset.metadata_payload.prompt || asset.name)}
      />
    </a>
  );
}

/** Images generated on this machine by the local image model for one content item. */
export function ContentImages({
  contentId,
  editable,
}: {
  contentId: string;
  editable: boolean;
}) {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [size, setSize] = useState('square');
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      setAssets(
        (await productivity.assets(contentId)).filter((a) =>
          a.media_type.startsWith('image/'),
        ),
      );
    } catch {
      setAssets([]);
    }
  }, [contentId]);

  const { job, start, busy } = useAutopilotJob(
    useCallback(() => void refresh(), [refresh]),
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <div className="autopilot-images">
      {assets.length > 0 && (
        <div className="autopilot-thumbs">
          {assets.map((asset) => (
            <Thumbnail key={asset.id} asset={asset} />
          ))}
        </div>
      )}
      {editable && (
        <div className="autopilot-inline">
          <label>
            Formato da imagem
            <select
              value={size}
              onChange={(event) => setSize(event.target.value)}
            >
              {SIZES.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={async () => {
              setError('');
              try {
                start(await productivity.generateImage(contentId, size));
              } catch (failure) {
                setError(failureMessage(failure, 'A imagem não foi pedida.'));
              }
            }}
          >
            {busy ? 'A gerar a imagem…' : 'Gerar imagem (IA local)'}
          </button>
        </div>
      )}
      {busy && (
        <p role="status" className="autopilot-meta">
          A imagem é criada neste computador e pode demorar alguns minutos.
        </p>
      )}
      {job?.status === 'failed' && (
        <p className="workflow-alert">
          {job.error?.includes('cannot generate images')
            ? 'O motor de IA local deste computador ainda não gera imagens. É preciso instalar uma versão do Ollama com suporte de imagem.'
            : `A imagem falhou: ${job.error}`}
        </p>
      )}
      {error && <p className="workflow-alert">{error}</p>}
    </div>
  );
}
