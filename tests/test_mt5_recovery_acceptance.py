import pytest
from mt5_recovery_acceptance import evaluate

def row(phase,t):
    d={"phase":phase,"pass":True,"identity_match":True,"process_set_stable":True,
       "symbol":"FIXTURE","interval":"5","tab_id":"fixture","pane_id":1,"mode":"live",
       "market_source":"fixture","sample_start_epoch":t}
    if phase=="baseline":
        d.update(processes=[[101,500]],stale=False,connection="receiving",received_time=t)
    elif phase=="outage":
        d.update(processes=[],stale=True,connection="unknown",received_time=1000)
    else:
        d.update(processes=[[101,1211]],stale=False,connection="receiving",received_time=t-1)
    return d

def fixture():
    return [row("baseline",1000)]+[row("outage",t) for t in range(1020,1201,15)]+[row("recovery",1215),row("recovery",1220)]

def test_complete_sampled_recovery():
    result=evaluate(fixture())
    assert result["pass"] and result["sampled_outage_s"]==180

@pytest.mark.parametrize("edit,reason",[
    (lambda a:a.pop(-3),"outage_too_short"),
    (lambda a:a.pop(5),"outage_sampling_gap"),
    (lambda a:a[-1].update(tab_id="other"),"chart_identity_changed_or_missing"),
    (lambda a:a[0].pop("pane_id"),"chart_identity_changed_or_missing"),
    (lambda a:a[4].update({"pass":False}),"observation_failed"),
    (lambda a:a[4].update(processes=[[101,500]]),"outage_not_confirmed"),
    (lambda a:a[4].update(stale=False,connection="receiving"),"outage_not_confirmed"),
    (lambda a:a[4].update(stale=1),"outage_not_confirmed"),
    (lambda a:[x.update(processes=[[101,500]]) for x in a[-2:]],"new_process_not_confirmed"),
    (lambda a:[x.update(processes=[[101,1199]]) for x in a[-2:]],"restart_time_invalid"),
    (lambda a:a[-1].update(stale=True),"recovery_not_fresh"),
    (lambda a:a[-2].update(received_time=1209),"old_quote_receipt"),
    (lambda a:a[-1].update(received_time=a[-2]["received_time"]),"quote_receipts_not_advancing"),
    (lambda a:a.pop(),"need_two_recovery_samples"),
    (lambda a:a[3].update(sample_start_epoch=1001),"invalid_observation_clock"),
    (lambda a:a[-1].update(processes=[[True,1211]]),"invalid_process_identity"),
])
def test_invalid_recovery(edit,reason):
    rows=fixture()
    edit(rows)
    assert evaluate(rows)=={"pass":False,"reason":reason}
