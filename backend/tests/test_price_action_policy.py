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
