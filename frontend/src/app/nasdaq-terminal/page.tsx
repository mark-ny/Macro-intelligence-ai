import {createClient} from "@/lib/supabase/server";
import Link from "next/link";
import NasdaqTerminal from "./NasdaqTerminal";
export const dynamic="force-dynamic";
export default async function Page(){
 const {data:{user}}=await (await createClient()).auth.getUser();
 if(!user||user.app_metadata?.macro_admin!==true)return <section className="rounded border border-border bg-panel p-5"><h1 className="font-display text-xl">Private Nasdaq terminal</h1><p className="text-sm text-muted">Administrator access required. <Link href="/login" className="text-gold">Sign in</Link>.</p></section>;
 return <NasdaqTerminal/>;
}
