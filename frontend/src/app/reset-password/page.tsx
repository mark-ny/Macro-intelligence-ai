import Link from "next/link";
import {cookies} from "next/headers";
import {createClient} from "@/lib/supabase/server";
import {ResetForm} from "./ResetForm";

export const dynamic="force-dynamic";
export const metadata={title:"Reset password | Macro Intelligence AI",robots:{index:false,follow:false},referrer:"no-referrer" as const};

export default async function ResetPasswordPage(){
  const cookieStore=await cookies();
  const marker=cookieStore.get("macro_recovery")?.value;
  let verified=false;
  if(marker){
    try{
      const {data,error}=await (await createClient()).auth.getUser();
      verified=!error&&!!data.user&&data.user.id===marker;
    }catch{}
  }
  return <section className="mx-auto max-w-md rounded border border-border bg-panel p-6">
    <h1 className="font-display text-2xl font-medium text-ink">Reset your password</h1>
    {verified?<ResetForm/>:<>
      <p role="alert" className="mt-4 text-sm text-muted">This recovery link is invalid, expired or was opened in a different browser. Request a fresh link and open it in the same browser.</p>
      <Link href="/forgot-password" className="mt-5 inline-block rounded bg-gold px-4 py-2 text-sm font-medium text-bg">Request a new link</Link>
      <Link href="/login" className="mt-5 block text-sm text-gold hover:underline">Back to login</Link>
    </>}
  </section>
}
