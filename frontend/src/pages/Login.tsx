import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { ApiError, errorMessage, warmupApi } from '../lib/api';
import { DEMO_EMAIL, DEMO_PASSWORD } from '../lib/demo';
import { Button, ErrorBanner } from '../components/UI';

const MAX_LOGIN_ATTEMPTS = 4;
const RETRY_DELAY_MS = 3_000;

function isTransientError(caught: unknown): boolean {
  return (
    caught instanceof ApiError &&
    (caught.status === 0 || caught.status === 502 || caught.status === 503 || caught.status === 504)
  );
}

export default function Login() {
  const { login, loginDemo, user, loading } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [email, setEmail] = useState(DEMO_EMAIL);
  const [password, setPassword] = useState(DEMO_PASSWORD);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const autoDemoRef = useRef(false);

  const busy = submitting || demoLoading;

  useEffect(() => {
    // Warm the API proxy/Render service while the visitor is reading the page.
    void warmupApi();
  }, []);

  const runWithRetry = useCallback(async (action: () => Promise<void>) => {
    setElapsed(0);
    setNotice('');
    const timer = window.setInterval(() => setElapsed((value) => value + 1), 1000);
    try {
      for (let attempt = 1; attempt <= MAX_LOGIN_ATTEMPTS; attempt += 1) {
        try {
          await action();
          return;
        } catch (caught) {
          if (!isTransientError(caught) || attempt === MAX_LOGIN_ATTEMPTS) throw caught;
          setNotice('Demo server is waking up — retrying automatically…');
          await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAY_MS));
        }
      }
    } finally {
      window.clearInterval(timer);
    }
  }, []);

  const handleDemoLogin = useCallback(async () => {
    setError('');
    setDemoLoading(true);
    try {
      await runWithRetry(() => loginDemo());
      navigate('/', { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setDemoLoading(false);
      setNotice('');
    }
  }, [loginDemo, navigate, runWithRetry]);

  useEffect(() => {
    if (searchParams.get('demo') !== '1' || loading || user || autoDemoRef.current) return;
    autoDemoRef.current = true;
    void handleDemoLogin();
  }, [searchParams, loading, user, handleDemoLogin]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError('');
    setSubmitting(true);
    try {
      await runWithRetry(() => login(email, password));
      navigate('/', { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
      setNotice('');
    }
  }

  if (!loading && user) return <Navigate to="/" replace />;

  return (
    <div className="auth-shell flex min-h-screen">
      <div className="auth-hero relative hidden w-1/2 flex-col justify-between overflow-hidden p-12 lg:flex">
        <div className="absolute -right-24 -top-24 h-96 w-96 rounded-full bg-brand/20 blur-3xl" />
        <div className="absolute -bottom-32 -left-20 h-96 w-96 rounded-full bg-butter/20 blur-3xl" />
        <div className="relative">
          <div className="flex items-center gap-3">
            <div className="brand-mark text-sm">R</div>
            <span className="text-lg font-semibold">RevenueOps Agent</span>
          </div>
        </div>
        <div className="relative max-w-md">
          <p className="mb-3 text-xs font-semibold uppercase tracking-widest text-sky-300">Operations command center</p>
          <h1 className="text-4xl font-semibold leading-tight">Turn pipeline risk into controlled action.</h1>
          <p className="mt-4 text-sm leading-6 text-cream/80">
            Monitor revenue signals, investigate with an AI agent, and approve every outbound action before it executes.
          </p>
          <Link
            to="/demo"
            className="mt-6 inline-flex items-center gap-2 rounded-lg bg-white/10 px-4 py-2.5 text-sm font-medium text-white ring-1 ring-white/20 transition hover:bg-white/15"
          >
            Try the live demo in one click →
          </Link>
        </div>
        <div className="relative grid grid-cols-3 gap-3 text-xs text-cream/80">
          <div className="auth-chip p-3">Multi-tenant by design</div>
          <div className="auth-chip p-3">Human-in-the-loop</div>
          <div className="auth-chip p-3">Audit-ready actions</div>
        </div>
      </div>

      <div className="flex flex-1 items-center justify-center px-4 py-12">
        <div className="w-full max-w-md">
          <div className="mb-8 lg:hidden">
            <div className="brand-mark text-sm">R</div>
          </div>
          <h2 className="page-title text-slate-900 dark:text-white">Sign in</h2>
          <p className="mt-1.5 text-sm text-slate-500 dark:text-slate-400">Access your organization workspace or launch the live demo.</p>

          {error ? (
            <div className="mt-5">
              <ErrorBanner message={error} />
            </div>
          ) : null}

          <div className="mt-6 rounded-xl border border-sky-200 bg-sky-50/80 p-5 dark:border-sky-500/30 dark:bg-sky-500/10">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-900 dark:text-white">Live demo — instant access</h3>
              <span className="inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-medium text-sky-700 dark:bg-sky-500/20 dark:text-sky-200">
                No signup needed
              </span>
            </div>
            <p className="mt-1.5 text-xs leading-5 text-slate-600 dark:text-slate-300">
              Jump straight into a seeded workspace with mock HubSpot, Gmail, and Sheets data. You can reset the demo data anytime.
            </p>
            <Button
              type="button"
              variant="primary"
              loading={demoLoading}
              disabled={busy}
              onClick={() => void handleDemoLogin()}
              className="mt-4 w-full"
            >
              {demoLoading ? 'Opening live demo…' : 'Launch live demo'}
            </Button>
          </div>

          {busy ? (
            <p className="mt-3 rounded-md bg-slate-100 px-3 py-2 text-xs leading-5 text-slate-600 dark:bg-slate-800/70 dark:text-slate-300" role="status">
              {notice ||
                (elapsed >= 6
                  ? `Still connecting… ${elapsed}s elapsed. The free demo server may be waking up (first request can take 30–60s).`
                  : 'Connecting to the demo server…')}
            </p>
          ) : null}

          <div className="my-5 flex items-center gap-3 text-xs text-slate-400 dark:text-slate-500">
            <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
            <span>or sign in with email</span>
            <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
          </div>

          <div className="card-surface p-5">
            <div className="mb-4 flex items-center justify-between gap-2">
              <p className="text-xs text-slate-500 dark:text-slate-400">Demo credentials are pre-filled.</p>
              <button
                type="button"
                onClick={() => {
                  setEmail(DEMO_EMAIL);
                  setPassword(DEMO_PASSWORD);
                }}
                className="text-xs font-semibold text-brand-deep hover:underline dark:text-brand"
              >
                Use demo credentials
              </button>
            </div>
            <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4">
              <div>
                <label className="label-field" htmlFor="email">Email</label>
                <input
                  id="email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@company.com"
                  className="input-field"
                />
              </div>
              <div>
                <label className="label-field" htmlFor="password">Password</label>
                <input
                  id="password"
                  type="password"
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                  className="input-field"
                />
              </div>
              <Button type="submit" variant="secondary" loading={submitting} disabled={busy} className="w-full">
                Sign in
              </Button>
            </form>
          </div>

          <p className="mt-5 text-center text-sm text-slate-500 dark:text-slate-400">
            New here?{' '}
            <Link to="/register" className="font-semibold text-brand-deep hover:underline dark:text-brand">
              Create an organization
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
