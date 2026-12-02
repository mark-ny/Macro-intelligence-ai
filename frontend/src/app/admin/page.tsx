import {createClient} from "@/lib/supabase/server";
import {AdminConsole} from "./AdminConsole";
import Link from "next/link";
export const dynamic="force-dynamic";
export default async function AdminPage(){
 const supabase=await createClient();
 const {data:{user}}=await supabase.auth.getUser();
 if(!user || user.app_metadata?.macro_admin!==true)return <section className="rounded border border-border bg-panel p-5"><h1 className="font-display text-xl">Administration</h1><p className="text-sm text-muted">Administrator access is required. <Link href="/login" className="text-gold">Sign in</Link>.</p></section>;
 return <AdminConsole/>;
}
