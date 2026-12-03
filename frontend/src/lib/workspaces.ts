import data from "./workspaces.json";
export type WorkspaceTab={href:string;label:string;aliases?:string[];restricted?:boolean};
export type Workspace={id:string;label:string;description:string;href:string;section:string;tabs:WorkspaceTab[]};
export const WORKSPACES:Workspace[]=data;
export function normalizePath(pathname:string|null):string {
 return (pathname??"").replace(/\/+$/,"")||"/";
}
export function findWorkspace(pathname:string|null){
 const path=normalizePath(pathname);
 for(const workspace of WORKSPACES){
   const tab=workspace.tabs.find(t=>t.href===path||t.aliases?.includes(path));
   if(tab)return {workspace,tab};
 }
 return null;
}
