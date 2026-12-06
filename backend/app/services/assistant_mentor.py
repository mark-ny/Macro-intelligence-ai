"""Educational progression, no trading suitability or psychological diagnosis."""
from datetime import datetime,timezone
LESSONS=(
 ("Market data and instruments","Gold demo and NAS100 index are not identical to exchange futures.","Which source is verified CME MNQ? A: NAS100 index. B: Neither native feed is verified CME MNQ.","B"),
 ("Risk and invalidation","Planned risk is not guaranteed loss; gaps and costs can exceed it.","If a stop gaps through its level, is the intended stop price guaranteed? A: Yes. B: No.","B"),
 ("Confirmed price action","A completed close differs from a forming candle or wick.","Which is a completed-bar observation? A: A closed candle. B: An unfinished candle.","A"),
 ("Evidence and backtesting","Historical selection is not prospective validation.","Which is stronger for a frozen policy? A: Selecting the best historical fit. B: Evaluating on unseen subsequent observations.","B"),
 ("Trade review","Record planned risk, source, decision, invalidation and outcome; unknown outcomes stay unknown.","An unresolved simulated trade should count as: A: a win. B: unknown.","B"),
)
TAGS=("early_entry","late_entry","risk_exceeded","moved_stop","revenge_trade","no_plan","ignored_invalidation","other")
def progress(s):
    m=s.get("mentor") or {};level=min(len(LESSONS),max(0,int(m.get("level",0))))
    counts={}
    for row in m.get("mistakes",[]):
        tag=row["tag"];counts[tag]=counts.get(tag,0)+1
    return {"completed":level,"total":len(LESSONS),"mistakes":counts,"notes":"Counts of voluntarily tagged self-reports; not inferred psychological traits."}
def lesson(s):
    p=progress(s);i=p["completed"]
    if i>=len(LESSONS):return "All five introductory research lessons complete. Continue the platform Academy for evidence-based practice."
    name,body,question,_=LESSONS[i]
    return f"Lesson {i+1}/{len(LESSONS)} — {name}\n{body}\n\n{question}\nReply /quiz A or /quiz B."
def quiz(s,arg):
    m=s.setdefault("mentor",{"level":0,"mistakes":[]});i=progress(s)["completed"]
    if i>=len(LESSONS):return "All introductory lessons complete."
    if arg not in ("A","B"):raise ValueError("Use /quiz A or /quiz B.")
    if arg!=LESSONS[i][3]:return "Not quite. Review the lesson with /mentor; progress is unchanged."
    m["level"]=i+1
    return "Correct. "+lesson(s)
def mistake(s,arg,uid):
    tag,_,note=arg.partition(" ")
    if tag not in TAGS or len(note)>300:raise ValueError("Choose a self-reported tag: "+", ".join(TAGS)+"; optional note <=300 characters.")
    m=s.setdefault("mentor",{"level":0,"mistakes":[]})
    if not any(x["id"]==str(uid) for x in m["mistakes"]):
        m["mistakes"]=[*m["mistakes"][-29:],{"id":str(uid),"tag":tag,"note":note,"at":datetime.now(timezone.utc).isoformat()}]
    return "Self-reported review tag saved. /mentor progress shows the recorded patterns."
