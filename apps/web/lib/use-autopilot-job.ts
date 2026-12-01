'use client';

import { useEffect, useState } from 'react';

import { autopilot, type Job } from './autopilot-client';

const RUNNING = new Set(['queued', 'running']);

/** Follows an Autopilot AI job until it finishes; `onFinished` runs once when it does. */
export function useAutopilotJob(onFinished?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const id = job && RUNNING.has(job.status) ? job.id : null;

  useEffect(() => {
    if (!id) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const value = await autopilot.job(id);
        if (!active) return;
        setJob(value);
        if (RUNNING.has(value.status)) timer = setTimeout(tick, 2500);
        else onFinished?.(value);
      } catch {
        if (active) timer = setTimeout(tick, 5000);
      }
    };
    timer = setTimeout(tick, 2500);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [id, onFinished]);

  return {
    job,
    start: setJob,
    busy: job !== null && RUNNING.has(job.status),
  };
}
