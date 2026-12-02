"use client";
import {useState} from "react";
import Link from "next/link";
import {FormField} from "@/components/ui/FormField";
import {passwordPolicy} from "@/lib/password-safety.mjs";
import {resetPassword} from "./actions";

export function ResetForm(){
  const [password,setPassword]=useState("");
  const [confirmation,setConfirmation]=useState("");
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const [done,setDone]=useState(false);
  async function submit(event:React.FormEvent){
    event.preventDefault();
    if(busy||done)return;
    const policy=passwordPolicy(password);
    if(policy){setMessage(policy);return;}
    if(password!==confirmation){setMessage("Passwords do not match.");return;}
    setBusy(true);setMessage("");
    try{
      const result=await resetPassword(password,confirmation);
      setMessage(result.message);
      if(result.ok){setPassword("");setConfirmation("");setDone(true);}
    }catch{setMessage("Unable to update password. Please try again.");}
    finally{setBusy(false)}
  }
  return done?<div className="mt-5 space-y-4">
    <p role="status" className="text-sm text-positive">{message}</p>
    <Link href="/login" className="block rounded bg-gold py-2 text-center text-sm font-medium text-bg">Log in with new password</Link>
  </div>:<form onSubmit={submit} className="mt-6 space-y-4">
    <FormField label="New password" type="password" autoComplete="new-password" value={password} onChange={setPassword}/>
    <FormField label="Confirm new password" type="password" autoComplete="new-password" value={confirmation} onChange={setConfirmation}/>
    <p className="text-xs text-muted">Use a unique passphrase of at least 12 characters. The new password must match and pass the known-exposure check.</p>
    {message&&<p role="alert" className="text-sm text-negative">{message}</p>}
    <button type="submit" disabled={busy} className="w-full rounded bg-gold py-2 text-sm font-medium text-bg disabled:opacity-50">{busy?"Updating…":"Set new password"}</button>
    <Link href="/forgot-password" className="block text-sm text-gold hover:underline">Request another recovery link</Link>
  </form>
}
