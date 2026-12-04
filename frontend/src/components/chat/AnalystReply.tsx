/** Plain text presentation shared by the page and widget, never raw HTML. */
export function AnalystReply({text}:{text:string}){
 return <div className="space-y-2 break-words leading-relaxed">
  {text.split(/\n\s*\n/).filter(Boolean).map((block,i)=><div key={i} className="space-y-1">{block.split("\n").map((raw,j)=>{
   const line=raw.trim();const heading=/^#{1,4}\s+/.test(line)||/^\*\*[^*]+\*\*:?$/.test(line)||/^(Market assessment|Executive summary|Evidence|Risk \/ invalidation|Risk and invalidation|Key levels|Data freshness|Sources and limitations|Sources|Conclusion|Outlook|Market context|Learning status):?$/i.test(line);
   const content=line.replace(/^#{1,4}\s+/,"").replace(/\*\*([^*]+)\*\*/g,"$1").replace(/^[-*]\s+/,"• ");
   return heading?<h3 key={j} className="mt-1 font-semibold text-gold">{content}</h3>:<p key={j} className="whitespace-pre-wrap">{content}</p>
  })}</div>)}
 </div>
}
