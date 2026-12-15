"""Private deterministic commands. Call only after webhook destination verification."""
import asyncio,json
from datetime import datetime,timezone,timedelta
from app.services import assistant_research as research,telegram_research_state as store
from app.services.signal_lifecycle_service import destination_hash
from app.services.telegram_alert_service import deliver,configuration,valid_config
from app.config import get_settings

COMMANDS={"/menu","/gold","/nasdaq","/chart","/liquidity","/setups","/sessions","/calendar","/alerts","/alert","/unalert","/learning","/risk","/journal","/review","/settings","/watch","/quiet","/briefings","/memory","/forgetjournal","/manage","/agents","/eventreminders","/marketwatch","/link","/unlink","/voice","/backtest","/mentor","/quiz","/mistake","/forgetmentor","/autonomy","/diagnostics"}
MENU={"inline_keyboard":[[{"text":"Gold","callback_data":"/gold"},{"text":"NAS100","callback_data":"/nasdaq"}],[{"text":"Learning","callback_data":"/learning"},{"text":"Setups","callback_data":"/setups"}],[{"text":"Calendar","callback_data":"/calendar"},{"text":"Sessions","callback_data":"/sessions"}],[{"text":"Alerts","callback_data":"/alerts"},{"text":"Settings","callback_data":"/settings"}],[{"text":"Journal","callback_data":"/journal"},{"text":"Review","callback_data":"/review"}],[{"text":"Analyst desk","callback_data":"/agents"}]]}
def compact(value):return json.dumps(value,default=str,ensure_ascii=False,indent=2)[:3000]
def usage():return ("RESEARCH COMMAND CENTER\n/gold · /nasdaq — multi-timeframe research\n/chart gold — completed candle snapshot\n/liquidity gold — recent range boundaries\n/setups — evidence and objections\n/learning — validation and training\n/sessions — reviewed broker schedules\n/calendar — dated economic events\n/risk EQUITY PERCENT ENTRY STOP MULTIPLIER\n/alerts · /alert gold above 3000 · /unalert ID\n/journal NOTE · /journal · /forgetjournal\n/review — simulated ledger\n/manage ENTRY STOP TARGET OBSERVED FRACTION\n/agents gold — evidence desk\n/eventreminders on|off · /marketwatch on|off\n/watch gold|nasdaq|both\n/quiet START END (UTC) or /quiet off\n/briefings on|off\n/memory on|off · /clear\n/settings — preferences\n/ask QUESTION — AI analysis")
async def run(cmd,uid,token,chat):
    name,_,arg=cmd.partition(" ");arg=arg.strip();scope=destination_hash(token,chat);now=datetime.now(timezone.utc)
    if name=="/menu":return usage()+"\n/link CODE — pair with website administrator\n/unlink — remove shared history\n/voice on|groq|off|status · /backtest gold|nasdaq\n/mentor · /quiz A|B · /mistake TAG NOTE · /mentor progress\n/autonomy on|off · /diagnostics on|off"
    if name=="/voice":
        from app.services import telegram_voice as voice,groq_voice_quota as quota
        if arg=="status":
            _,state=await asyncio.to_thread(store.load,scope)
            provider=state.get("voice_provider","openrouter")
            limits=await asyncio.to_thread(quota.report)
            stt=limits["stt"];tts=limits["tts"]
            return ("VOICE STATUS\nConsent: "+("on" if state.get("voice") else "off")+
                "\nServer: "+("enabled" if get_settings().telegram_voice_enabled else "disabled")+
                "\nTranscription: "+provider+"\nSpeech: "+state.get("speech_provider","openrouter")+
                "\nGroq key: "+("configured" if get_settings().groq_api_key.strip() else "missing")+
                "\nRecording: "+("180 seconds / 5 MB" if provider=="groq" else "45 seconds / 1 MB")+
                f"\nGroq STT local remaining: {stt['remaining_day']} requests/24h, {stt['remaining_minute']}/minute, {stt['remaining_units_hour']} audio seconds/hour, {stt['remaining_units_day']}/24h"+
                f"\nGroq speech local remaining: {tts['remaining_day']} requests/24h, {tts['remaining_units_day']} characters/24h"+
                "\nLocal rolling budgets only; provider/account limits can be lower. AI answers still use OpenRouter.")
        if arg in ("speech groq","speech off","speech openrouter"):
            provider=arg.split()[1]
            await asyncio.to_thread(store.change,scope,lambda s:s.update(speech_provider=provider))
            return "Spoken replies: "+provider+". "+("Groq receives a short excerpt of the AI answer; audio is delivered as WAV. Free-plan quota applies." if provider=="groq" else "")
        if arg.startswith("speaker "):
            speaker=arg.split(" ",1)[1]
            if speaker not in voice.GROQ_VOICES:return "Choose: "+", ".join(voice.GROQ_VOICES)
            await asyncio.to_thread(store.change,scope,lambda s:s.update(groq_voice=speaker))
            return "Groq speaker saved: "+speaker
        if arg not in ("on","groq","off"):return "Use /voice groq for Groq transcription (recordings sent to Groq), /voice on for OpenRouter, /voice speech groq to consent to Groq speech from answer excerpts, /voice speech off to disable spoken replies, /voice speaker troy to change Groq speaker, /voice status for limits, or /voice off."
        provider="groq" if arg=="groq" else "openrouter"
        await asyncio.to_thread(store.change,scope,lambda s:s.update(voice=arg!="off",voice_provider=provider))
        if arg=="off":return "Voice disabled."
        if arg=="groq":return "Groq transcription consent saved. Requires GROQ_API_KEY on the server. Up to 180 seconds / 5 MB. AI answers use OpenRouter. Use /voice speech groq to opt into Groq spoken excerpts."
        return "Voice preference saved. OpenRouter transcription selected; spoken replies require a configured voice ID."
    if name=="/link":
        from app.services import assistant_link
        if not await asyncio.to_thread(assistant_link.pair,scope,arg):return "Pairing code invalid or expired."
        return "Account paired. Shared history starts empty; memory enabled."
    if name=="/unlink":
        await asyncio.to_thread(store.change,scope,lambda s:s.update(linked_user=None,pair=None,memory=False,history=[]))
        from app.services import telegram_assistant_service as assistant
        async with assistant.LOCK:assistant.HISTORY.clear()
        return "Account unlinked and shared history cleared."
    if name in ("/mentor","/quiz","/mistake","/forgetmentor"):
        from app.services import assistant_mentor as mentor
        if name=="/quiz":return await asyncio.to_thread(store.change,scope,lambda s:mentor.quiz(s,arg.upper()))
        if name=="/mistake":return await asyncio.to_thread(store.change,scope,lambda s:mentor.mistake(s,arg,uid))
        if name=="/forgetmentor":
            if arg!="confirm":return "Use /forgetmentor confirm to clear mentorship progress and tagged notes."
            await asyncio.to_thread(store.change,scope,lambda s:s.pop("mentor",None));return "Mentorship data cleared."
        _,s=await asyncio.to_thread(store.load,scope)
        return compact(mentor.progress(s)) if arg=="progress" else mentor.lesson(s)
    if name in ("/autonomy","/diagnostics"):
        if arg not in ("on","off"):return "Choose on or off."
        await asyncio.to_thread(store.change,scope,lambda s:s.update({name[1:]:arg=="on"}))
        return "Preference saved. Requires server personal research enablement. Autonomous analysts also require TELEGRAM_AUTONOMOUS_RESEARCH_ENABLED."
    if name=="/backtest":
        from app.services import assistant_backtest
        asset=research.asset_name(arg or "gold")
        if not asset:raise ValueError("Choose gold or nasdaq.")
        result=await assistant_backtest.run(asset)
        lines=[result["source"],result["state"],str(result.get("start",""))+" — "+str(result.get("end",""))]
        for row in result.get("comparisons",[]):
            a,b=row["fixed_exit"],row["trailing_exit"]
            lines.append(str(row["rule"])+"\nFixed: "+str(a["trades"])+" trades, "+str(a["net_sum_pct"])+"% additive net, "+str(a["unresolved"])+" unresolved\nTrailing: "+str(b["trades"])+" trades, "+str(b["net_sum_pct"])+"% additive net, "+str(b["unresolved"])+" unresolved")
        return "\n\n".join(lines)+"\n\nHistorical comparison only. No prospective qualification or orders."
    if name=="/manage":
        try:v=research.management_scenario(*[float(x) for x in arg.split()])
        except (ValueError,TypeError):raise ValueError("Usage: /manage ENTRY STOP TARGET OBSERVED REMAINING_FRACTION") from None
        return "Hypothetical partial-exit and break-even analysis\n"+compact(v)
    if name in ("/gold","/nasdaq","/chart","/liquidity","/learning","/setups","/agents"):
        assets=[research.asset_name(arg)] if arg else (["XAUUSD"] if name in ("/gold","/chart","/liquidity","/agents") else ["NAS100"] if name=="/nasdaq" else list(research.ASSETS))
        if None in assets:raise ValueError("Choose gold or nasdaq.")
        output=[]
        for asset in assets:
            if name=="/agents":
                pack=await research.specialist_summary(asset)
                output.append(pack["source"]+"\nDeterministic specialist views · "+pack["checked_at"]+"\n"+"\n".join(item["role"]+": "+compact(item["assessment"])[:260] for item in pack["specialists"]));continue
            d=await research.desk(asset)
            if name=="/learning":output.append(d["source"]+"\n"+compact({"learning":d["learning"],"validation":d["validation"]}))
            elif name=="/liquidity":output.append(d["source"]+"\n"+compact({"frames":d["frames"],"scenarios":d["scenarios"]}))
            else:output.append(research.format_desk(d))
        return "\n\n".join(output)[:3600]
    if name=="/sessions":
        from app.services import broker_session_calendar as cal,gold_broker_learning as gl,marginpad_service as mp
        return "Reviewed provider sessions (not independently verified)\n"+compact({a:cal.status(sym,now,p) for a,sym,p in (("Gold",gl.symbol(),"tickerall"),("NAS100",mp.symbol(),"marginpad")) if sym})
    if name=="/calendar":
        from app.services import news_service
        rows=await news_service.get_upcoming_calendar(7)
        return "Stored economic calendar · UTC/source dates; verify schedule before relying on it.\n"+compact(rows[:8])
    if name=="/risk":
        try:v=research.risk(*[float(x) for x in arg.split()])
        except (ValueError,TypeError):raise ValueError("Usage: /risk EQUITY RISK_PERCENT ENTRY STOP MULTIPLIER; multiplier is currency per price unit.") from None
        return "Hypothetical position sizing\n"+compact(v)
    if name=="/review":
        assets=[research.asset_name(arg)] if arg else research.ASSETS
        if None in assets:raise ValueError("Choose gold or nasdaq.")
        return "\n\n".join([compact(await research.paper_summary(a))[:(3000 if len(assets)==1 else 1700)] for a in assets])
    if name=="/alert":
        parts=arg.split()
        if len(parts)!=3:raise ValueError("Usage: /alert gold above 3000")
        ident=await asyncio.to_thread(store.change,scope,lambda s:store.add_alert(s,research.asset_name(parts[0]),parts[1],float(parts[2]),uid,now))
        return "Price alert "+ident+" saved. "+("Monitoring enabled." if getattr(get_settings(),"telegram_personal_research_enabled",False) else "Server monitoring disabled until TELEGRAM_PERSONAL_RESEARCH_ENABLED is enabled.")+" Scheduled completed M15 crossings only; delivery may be delayed or missed during gaps."
    if name=="/unalert":
        await asyncio.to_thread(store.change,scope,lambda s:s.update(alerts=[a for a in s["alerts"] if a["id"]!=arg]))
        return "Alert removed if present."
    if name=="/journal" and arg:return await asyncio.to_thread(store.change,scope,lambda s:store.append_journal(s,uid,arg,now))
    if name=="/forgetjournal":
        if arg!="confirm":return "Use /forgetjournal confirm to erase Telegram journal notes."
        await asyncio.to_thread(store.change,scope,lambda s:s.update(journal=[]));return "Journal cleared."
    if name in ("/watch","/quiet","/briefings","/memory","/eventreminders","/marketwatch"):
        def modify(s):
            if name=="/watch":
                a=research.asset_name(arg)
                if arg!="both" and not a:raise ValueError("Use /watch gold, nasdaq or both.")
                s["watchlist"]=list(research.ASSETS) if arg=="both" else [a]
            elif name=="/quiet":
                if arg=="off":s["quiet"]=None
                else:
                    try:a,b=map(int,arg.split())
                    except ValueError:raise ValueError("Use /quiet 22 6 (UTC) or /quiet off.") from None
                    if not 0<=a<=23 or not 0<=b<=23 or a==b:raise ValueError("Distinct UTC hours 0–23 required.")
                    s["quiet"]=[a,b]
            else:
                if arg not in ("on","off"):raise ValueError("Choose on or off.")
                s[{"/briefings":"briefings","/memory":"memory","/eventreminders":"eventreminders","/marketwatch":"marketwatch"}[name]]=arg=="on"
                if name=="/memory" and arg=="off":s["history"]=[]
        await asyncio.to_thread(store.change,scope,modify)
        if name=="/memory" and arg=="off":
            from app.services import telegram_assistant_service as assistant
            async with assistant.LOCK:assistant.HISTORY.clear()
        return "Preference updated. Quiet hours apply to new personal alerts and briefings, not existing validated-signal deliveries."
    _,s=await asyncio.to_thread(store.load,scope)
    if name=="/alerts":return "Personal alerts\n"+("\n".join(f'{a["id"]} · {a["asset"]} {a["direction"]} {a["level"]} · {a["status"]}' for a in s["alerts"]) or "None.")
    if name=="/journal":return "Self-reported journal (latest 8)\n"+("\n".join(x["at"]+" · "+x["note"] for x in s["journal"][-8:]) or "No notes.")[:3200]
    return "Preferences (UTC)\n"+compact({k:s[k] for k in ("watchlist","quiet","briefings","memory","eventreminders","marketwatch")})+"\n"+usage()

async def refresh_personal():
    enabled,token,chat=configuration()
    if not enabled or not getattr(get_settings(),"telegram_personal_research_enabled",False):return {"state":"disabled","asset_errors":{}}
    if not valid_config(token,chat) or not chat.isdigit():return {"state":"private_destination_required","asset_errors":{}}
    scope=destination_hash(token,chat);now=datetime.now(timezone.utc);errors={};sent=0
    try:
        revision,s=await asyncio.to_thread(store.load,scope)
        if store.quiet(s,now):return {"state":"quiet_hours","asset_errors":{}}
        for asset in research.ASSETS:
            active=[a for a in s["alerts"] if a["asset"]==asset and a["status"]=="armed"]
            if not active:continue
            rows=await asyncio.to_thread(research.native_rows,asset,"M15",8)
            for a in active:
                hit=store.crossing(a,rows,now)
                if not hit:continue
                def claim(state):
                    current=next((x for x in state["alerts"] if x["id"]==a["id"]),None)
                    if not current or current["status"]!="armed":return False
                    current.update(status="delivery_pending",observation=hit);return True
                if not await asyncio.to_thread(store.change,scope,claim):continue
                status,error=await deliver("personal-cross:"+scope[:16]+":"+a["id"],"TEST",{"kind":"personal_crossing"},research.LABELS[asset]+"\nCompleted M15 close crossed "+str(a["level"])+" "+a["direction"]+" at "+hit["at"]+"\nObserved close: "+str(hit["close"])+"\nNot a trade signal.",token,chat)
                def finish(state):
                    for x in state["alerts"]:
                        if x["id"]==a["id"]:x["status"]="triggered" if status in ("sent","duplicate") else "delivery_unconfirmed"
                await asyncio.to_thread(store.change,scope,finish)
                if status=="sent":sent+=1
                elif status!="duplicate":errors["personal_alert"]=error or "DeliveryUnconfirmed"
        # Fixed UTC windows are research briefings, not claimed exchange opening times.
        slot=next((label for start,end,label in ((0,2,"Asia-window"),(6,8,"London-window"),(12,14,"New York-window"),(20,22,"End-of-day")) if start<=now.hour<end),None)
        if s["briefings"] and slot and now.weekday()<5:
            key="personal-brief:"+scope[:16]+":"+now.date().isoformat()+":"+slot
            existing=await asyncio.to_thread(lambda:store.load(scope))
            if existing[1]["last_brief"].get(slot)!=now.date().isoformat():
                lines=[slot+" · scheduled UTC research briefing (not verified exchange hours)"]
                for asset in s["watchlist"]:lines.append(research.format_desk(await research.desk(asset)))
                status,error=await deliver(key,"TEST",{"kind":"session_briefing"},"\n\n".join(lines)[:3800],token,chat)
                if status in ("sent","duplicate"):
                    await asyncio.to_thread(store.change,scope,lambda state:state["last_brief"].update({slot:now.date().isoformat()}));sent+=int(status=="sent")
                else:errors["briefing"]=error or "DeliveryUnconfirmed"
        if s["eventreminders"]:
            from app.services import news_service
            rows=await news_service.get_upcoming_calendar(2)
            tomorrow=(now.date()+timedelta(days=1)).isoformat()
            events=[str(x["release_name"])[:100] for x in rows if str(x.get("scheduled_at",""))[:10]==tomorrow and x.get("importance")=="high"][:10]
            if events:
                status,error=await deliver("personal-events:"+scope[:16]+":"+tomorrow,"TEST",{"kind":"calendar_date_reminder"},"Upcoming high-importance release dates · "+tomorrow+"\n"+"\n".join(events)+"\nStored calendar has dates only, not verified release times. Verify the official schedule.",token,chat)
                if status=="sent":sent+=1
                elif status not in ("duplicate","previous_attempt"):errors["calendar"]=error or "DeliveryUnconfirmed"
        if s["marketwatch"]:
            for asset in s["watchlist"]:
                rows=await asyncio.to_thread(research.native_rows,asset,"M15",30)
                v=research.frame_view(rows,now,15)
                if v.get("state")!="recent":continue
                tags=[k for k in ("close_break_above","close_break_below","upper_sweep_candidate","lower_sweep_candidate") if v.get(k)]
                if not tags:continue
                stamp=v["as_of"]
                key="personal-structure:"+scope[:16]+":"+asset+":"+stamp
                status,error=await deliver(key,"TEST",{"kind":"structure_observation"},research.LABELS[asset]+"\nCompleted M15 range observation · "+stamp+"\n"+", ".join(k.replace("_"," ") for k in tags)+"\nClose "+str(v["close"])+" · preceding 19-bar bounds "+str(v["window_low"])+" / "+str(v["window_high"])+"\nHeuristic observation, not an independently validated trade signal.",token,chat)
                if status=="sent":sent+=1
                elif status not in ("duplicate","previous_attempt"):errors["marketwatch"]=error or "DeliveryUnconfirmed"
        from app.services import assistant_autonomy
        advanced=await assistant_autonomy.refresh(token,chat,s,now)
        sent+=advanced["sent"];errors.update(advanced["asset_errors"])
        return {"state":"active","sent":sent,"asset_errors":errors}
    except Exception as exc:return {"state":"unavailable","asset_errors":{"personal_research":type(exc).__name__}}
