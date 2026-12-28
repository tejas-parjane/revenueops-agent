import { useState } from 'react';
import { api, errorMessage } from '../lib/api';
import { useAuth } from '../lib/auth';
import { DEMO_EMAIL } from '../lib/demo';
import { Button } from './UI';

export default function DemoBanner() {
  const { user } = useAuth();
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState('');

  if (user?.email?.toLowerCase() !== DEMO_EMAIL.toLowerCase()) return null;

  async function resetDemo() {
    if (resetting) return;
    setError('');
    setResetting(true);
    try {
      await api.post('/organizations/demo/reset', { confirm: true });
      window.location.reload();
    } catch (caught) {
      setError(errorMessage(caught));
      setResetting(false);
    }
  }

  return (
    <div className="mb-5 rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 dark:border-sky-500/30 dark:bg-sky-500/10">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-2.5 text-xs text-sky-900 dark:text-sky-100">
          <span className="mt-0.5 inline-flex shrink-0 rounded bg-sky-600 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-white">
            Live demo
          </span>
          <p className="leading-5">
            Shared demo workspace with seeded mock data. Run investigations and approve actions freely — restore the clean starting state anytime.
          </p>
        </div>
        <Button size="sm" variant="secondary" loading={resetting} onClick={() => void resetDemo()}>
          {resetting ? 'Resetting…' : 'Reset demo data'}
        </Button>
      </div>
      {error ? <p className="mt-2 text-xs text-rose-600 dark:text-rose-300">{error}</p> : null}
    </div>
  );
}
