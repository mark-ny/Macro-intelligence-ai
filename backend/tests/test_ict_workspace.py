from app.services.ict_workspace_service import structure_events,gap_zones,zone_status,smt_pair,setup_grade
def bar(i,v):
    return {"datetime":str(i),"open":v,"close":v,"high":v+.4,"low":v-.4}
def test_confirmation_and_inversion():
    bars=[bar(i,v) for i,v in enumerate([100,101,102,105,103,102,101,98,100,101,102,104,106,107,108])]
    assert not structure_events(bars[:11])
    assert structure_events(bars)[-1]["side"]==1
    z=gap_zones([bar(0,100),bar(1,102),bar(2,104),bar(3,99)])
    assert any(x["kind"]=="inverse_FVG" for x in z)
def test_missing_smt_and_unconfirmed_grade():
    assert smt_pair([],[])["state"]=="insufficient_data"
    assert not setup_grade({},[],[],[],{})["eligible"]
