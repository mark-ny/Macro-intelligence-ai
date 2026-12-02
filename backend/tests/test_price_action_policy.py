from app.services.price_action_service import policy,confirmed_structure,aligned_intermarket
def test_context_cannot_create_reverse_or_block_direction():
    structure={"side":1};targets=[{"level":120}]
    f={"structure":1,"liquidity":1,"timeframes":1,"intermarket":-1,"learning":0}
    a=policy(f,structure,targets,True)
    b=policy({**f,"news":-1,"macro":-1},structure,targets,True)
    assert a==b and a["decision"]=="long"
    assert policy({**f,"structure":0},None,targets,True)["decision"]=="neutral"
    assert policy(f,structure,[],True)["decision"]=="neutral"
    assert policy(f,structure,targets,False)["decision"]=="neutral"
    assert policy({**f,"timeframes":-1},structure,targets,True)["decision"]=="neutral"
def test_confirmed_pivot_required():
    bars=[{"datetime":str(i),"open":100,"high":101,"low":99,"close":100} for i in range(20)]
    assert confirmed_structure(bars) is None
def test_intermarket_missing_is_not_signal():
    assert aligned_intermarket("XAUUSD",[],[])[0] is None

def test_swing_is_only_available_after_confirmation():
    # Two well-separated pivots with a later confirmed bullish close break.
    levels=[100,101,102,105,103,102,101,98,100,101,102,104,106,107,108]
    bars=[{"datetime":str(i),"open":v,"close":v,"high":v+.4,"low":v-.4} for i,v in enumerate(levels)]
    assert confirmed_structure(bars[:11]) is None
    event=confirmed_structure(bars)
    assert event and event["side"]==1 and event["confirmed_at"]=="12"
    invalidated=bars+[{"datetime":"15","open":97,"high":97.4,"low":96.6,"close":97}]
    event2=confirmed_structure(invalidated)
    assert event2 is None or event2["side"]!=1
