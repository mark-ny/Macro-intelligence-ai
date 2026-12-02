"use client";
import {useState} from "react";
import Link from "next/link";
import {createClient} from "@/lib/supabase/client";
import {FormField} from "@/components/ui/FormField";

export default function ForgotPasswordPage(){
  const [email,setEmail]=useState("");
  const [busy,setBusy]=useState(false);
  const [sent,setSent]=useState(false);
  const [error,setError]=useState("");
  async function requestReset(event:React.FormEvent){
    event.preventDefault();
    if(busy||sent)return;
    setBusy(true);setError("");
    try{
      const {error:authError}=await createClient().auth.resetPasswordForEmail(email.trim(),{
        redirectTo:window.location.origin+"/auth/recovery"
      });
      if(authError?.status===429){setError("Too many requests. Please try again later.");return;}
      // A generic result avoids exposing account existence or eligibility.
      setSent(true);
    }catch{
      setError("Password recovery is temporarily unavailable. Please try again.");
    }finally{setBusy(false)}
  }
  return <section className="mx-auto max-w-md rounded border border-border bg-panel p-6">
    <h1 className="font-display text-2xl font-medium text-ink">Forgot your password?</h1>
    <p className="mt-3 text-sm text-muted">Enter the email address associated with your Macro Intelligence AI account.</p>
    {sent?<div role="status" className="mt-5 rounded border border-border p-4 text-sm text-muted">
      If your account is eligible for email recovery, a reset link will be sent. Check your inbox and spam folder. Open the link in the same browser where you requested it. If no message arrives, contact support or request another link later.
    </div>:<form onSubmit={requestReset} className="mt-6 space-y-4">
      <FormField label="Email" type="email" value={email} onChange={setEmail} autoComplete="email"/>
      {error&&<p role="alert" className="text-sm text-negative">{error}</p>}
      <button type="submit" disabled={busy} className="w-full rounded bg-gold py-2 text-sm font-medium text-bg disabled:opacity-50">{busy?"Requesting…":"Send password reset link"}</button>
    </form>}
    <Link href="/login" className="mt-5 inline-block text-sm text-gold hover:underline">Back to login</Link>
  </section>
}
