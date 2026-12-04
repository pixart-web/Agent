'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import { kiko } from '../../lib/autonomy-client';

const MAX_SECONDS = 60;

/**
 * Speak a request to Kiko. The audio is transcribed on this computer (local Whisper) and, if
 * the person confirms, becomes a normal command with the usual planning and approvals.
 */
export function VoiceButton() {
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const [commandId, setCommandId] = useState('');
  const [error, setError] = useState('');
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      recorder.current?.stream.getTracks().forEach((track) => track.stop());
    },
    [],
  );

  async function start() {
    setError('');
    setText('');
    setCommandId('');
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === 'undefined'
    ) {
      setError('Este ambiente não permite gravar áudio.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const media = new MediaRecorder(stream);
      chunks.current = [];
      media.ondataavailable = (event) => {
        if (event.data.size) chunks.current.push(event.data);
      };
      media.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        void transcribe(new Blob(chunks.current, { type: media.mimeType }));
      };
      recorder.current = media;
      media.start();
      setRecording(true);
      timer.current = setTimeout(stop, MAX_SECONDS * 1000);
    } catch {
      setError(
        'Sem acesso ao microfone. Autoriza o Kiko em Definições do Sistema › Privacidade › Microfone.',
      );
    }
  }

  function stop() {
    if (timer.current) clearTimeout(timer.current);
    if (recorder.current?.state === 'recording') recorder.current.stop();
    setRecording(false);
  }

  async function transcribe(audio: Blob) {
    setBusy(true);
    try {
      const result = await kiko.voice(audio, false);
      setText(result.text);
    } catch (failure) {
      setError(
        failureMessage(failure, 'Não foi possível transcrever o áudio.'),
      );
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    setBusy(true);
    try {
      const result = await kiko.command(`[Pedido por voz] ${text}`);
      setCommandId(result.command_id);
      setText('');
    } catch (failure) {
      setError(failureMessage(failure, 'O pedido não foi criado.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="kos-card" aria-live="polite">
      <div className="kos-voice" data-recording={recording}>
        <button
          type="button"
          onClick={recording ? stop : start}
          disabled={busy}
          aria-pressed={recording}
        >
          {recording ? '■ Parar gravação' : '🎙 Falar com o Kiko'}
        </button>
        <span className="kos-muted">
          {recording
            ? `A gravar… (máx. ${MAX_SECONDS} s)`
            : busy
              ? 'A transcrever no teu computador…'
              : 'A transcrição é feita localmente.'}
        </span>
      </div>
      {text && (
        <>
          <label>
            O que entendi (podes corrigir)
            <textarea
              rows={3}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <div className="kos-row">
            <button
              type="button"
              disabled={busy || text.trim().length < 3}
              onClick={send}
            >
              Enviar como pedido
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setText('')}
            >
              Descartar
            </button>
          </div>
        </>
      )}
      {commandId && (
        <p>
          Pedido criado.{' '}
          <Link href={`/dashboard/commands/${commandId}`}>Ver o comando</Link>
        </p>
      )}
      {error && <p className="workflow-alert">{error}</p>}
    </div>
  );
}
