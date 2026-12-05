"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import Link from "next/link";

import { createClient } from "@/lib/supabase/client";
import { FormField } from "@/components/ui/FormField";

export default function LoginPage() {
  return <Suspense fallback={<p className="text-sm text-muted">Loading login…</p>}><LoginForm/></Suspense>;
}

function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const resetSuccess = useSearchParams().get("reset") === "success";
  const [currentEmail, setCurrentEmail] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getUser().then(({ data }) => setCurrentEmail(data.user?.email ?? null));
  }, []);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError(null);

    const supabase = createClient();
    const { error: signInError } = await supabase.auth.signInWithPassword({ email, password });

    setLoading(false);
    if (signInError) {
      setError(signInError.message);
      return;
    }
    router.push("/");
    router.refresh();
  }

  async function handleLogout() {
    const supabase = createClient();
    await supabase.auth.signOut();
    setCurrentEmail(null);
    router.refresh();
  }

  if (currentEmail) {
    return (
      <div className="auth-card">
        <p className="terminal-kicker mb-2">Account access</p><h1 className="font-display text-3xl font-semibold tracking-tight text-ink">Welcome back</h1>
        <p className="mt-3 text-sm text-muted">
          You&apos;re logged in as <span className="text-ink">{currentEmail}</span>.
        </p>
        <div className="mt-6 flex gap-3">
          <Link
            href="/settings"
            className="rounded bg-gold px-4 py-2 text-sm font-medium text-bg transition-opacity hover:opacity-90"
          >
            Go to settings
          </Link>
          <button
            onClick={handleLogout}
            className="rounded border border-border px-4 py-2 text-sm text-ink transition-colors hover:bg-white/5"
          >
            Log out
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="auth-card">
      <h1 className="font-display text-2xl font-medium text-ink">Log in</h1>
      {resetSuccess && <p role="status" className="mt-3 text-sm text-positive">Password updated. Log in with your new password.</p>}
      <form onSubmit={handleSubmit} className="mt-6 space-y-4">
        <FormField label="Email" type="email" value={email} onChange={setEmail} autoComplete="email" />
        <FormField
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        <div className="text-right"><Link href="/forgot-password" className="text-sm text-gold hover:underline">Forgot password?</Link></div>
        {error && <p className="text-sm text-negative">{error}</p>}
        <button
          type="submit"
          disabled={loading}
          className="w-full min-h-11 rounded-lg bg-gold py-2.5 text-sm font-medium text-bg transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {loading ? "Logging in…" : "Log in"}
        </button>
      </form>
      <p className="mt-4 text-sm text-muted">
        No account?{" "}
        <Link href="/signup" className="text-gold hover:underline">
          Sign up
        </Link>
      </p>
    </div>
  );
}
