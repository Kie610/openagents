'use client';
import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { useOpenAgentsAuth } from '@/lib/openagents-auth-context';
import { ot } from '@/lib/oadev-ui/i18n';

/**
 * The one sign-in page for the new and the legacy UI. OAdev fork (U9 A-4): the same
 * flow as before, in the new UI's dark look and in Japanese (not rebuilt).
 */
function Login() {
  const { user, idToken, loading, signIn } = useOpenAgentsAuth();
  const params = useSearchParams();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const target = params.get('returnTo') || '/';
  // Only same-origin application paths may be used as the return destination.
  const returnTo = target.startsWith('/') && !target.startsWith('//') && !target.includes('\\') && !target.startsWith('/login') ? target : '/';
  useEffect(() => { if (!loading && user && idToken) window.location.replace(returnTo); }, [loading, user, idToken, returnTo]);
  return <main className="oaui-gate oaui-login" data-login>
    <h1 className="oaui-login-title">{ot('login.title')}</h1>
    <p className="oaui-login-body">{ot('login.body')}</p>
    <button className="oaui-btn" disabled={loading || busy} onClick={async () => {
      setBusy(true); setError('');
      try { await signIn(); } catch (e) { setError(e instanceof Error ? e.message : ot('login.failed')); }
      finally { setBusy(false); }
    }}>{loading ? ot('login.checking') : ot('login.signIn')}</button>
    {error && <p role="alert" className="oaui-error">{error}</p>}
  </main>;
}
export default function LoginPage() { return <Suspense><Login /></Suspense>; }
