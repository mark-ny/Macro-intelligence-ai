import {api} from "@/lib/apiClient";
import TerminalClient from "./TerminalClient";
export default async function Page(){
 const [gold,nq,strategies]=await Promise.all([api.terminal("XAUUSD"),api.terminal("NQ"),api.strategyLab()]);
 return <TerminalClient data={{XAUUSD:gold,NQ:nq}} strategies={strategies}/>;
}
