'''Structured proposal authority target is evidence/context, never a permission grant.'''
import pytest
from buildbible.onboarding.feedback import (CONFIDENCE_WORDS,CORRECTION_TARGETS,EVIDENCE_CONFIDENCES,TARGET_WORDS,
                                            Conflict,FeedbackStore)
from buildbible.onboarding.changes import read_events
from test_feedback_proposals import setup,proposal
from test_manual_work import _snapshot


def test_target_confidence_version_and_legacy_receipt(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];before=read_events(c);files=_snapshot(product)
    old=proposal(first,1)
    legacy=a.propose(issue,"legacy",old)
    assert a.propose(issue,"legacy",old)==legacy
    visible=a.get(issue)["latest_proposal"]
    assert visible["correction_target"] is None and visible["evidence_confidence"]=="unknown"
    # New proposal is a new revision with an explicit target, not a scope grant.
    target={"kind":"tool","reference":"tool_help:feedback_report"}
    new=proposal(first,2,correction_target=target,evidence_confidence="reproduction")
    p=a.propose(issue,"new",new)
    assert a.propose(issue,"new",new)==p
    with pytest.raises(Conflict):
        a.propose(issue,"new",{**new,"correction_target":{"kind":"skill","reference":"other"}})
    row=owner.get(issue)
    assert row["latest_proposal"]["correction_target"]==target
    assert row["latest_proposal"]["evidence_confidence"]=="reproduction"
    assert row["latest_proposal"]["write_scope"]==old["write_scope"]
    history=owner.get(issue,proposal_id=legacy["proposal_id"])["selected_proposal"]
    assert history["correction_target"] is None and history["evidence_confidence"]=="unknown"
    assert a.propose(issue,"legacy",old)==legacy # historical receipt remains exact
    assert read_events(c)==before and _snapshot(product)==files


@pytest.mark.parametrize("extra",[
    {"correction_target":{"kind":"arbitrary","reference":"anything"}},
    {"correction_target":{"kind":"tool","reference":"x","allow_edits":True}},
    {"correction_target":{"kind":"tool","reference":"x\ny"}},
    {"correction_target":{"kind":"tool","reference":""}},
    {"evidence_confidence":"verified"},
    {"evidence_confidence":"reproduction","reproduction":"not_reproduced"},
    {"evidence_confidence":"fact","confirmed_facts":"","hypotheses":"Only a guess"},
])
def test_malformed_target_or_overstated_confidence_rejected(tmp_path,extra):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    before=read_events(c)
    with pytest.raises(ValueError):
        a.propose(first["issue_id"],"bad",proposal(first,1,**extra))
    assert a.get(first["issue_id"])["status"]=="NEW"
    assert read_events(c)==before


def test_every_code_has_its_own_word():
    assert set(TARGET_WORDS)==set(CORRECTION_TARGETS) and len(set(TARGET_WORDS.values()))==len(TARGET_WORDS)
    assert set(CONFIDENCE_WORDS)==set(EVIDENCE_CONFIDENCES)-{"unknown"} and len(set(CONFIDENCE_WORDS.values()))==2


def test_owner_approval_target_preserved_in_normal_task_context_no_extra_authority(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];before=read_events(c);files=_snapshot(product)
    body=proposal(first,1,correction_target={"kind":"canonical_source","reference":"docs/START_HERE.md#scope"},
                  evidence_confidence="fact",reproduction="observed")
    p=a.propose(issue,"authority",body)
    approved=owner.decide(issue,"approve",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Owner reviewed exact version"})
    assert read_events(c)==before
    creator={"expected_revision":approved["revision"],"proposal_id":p["proposal_id"],"target_project_id":pid,"reason":"Append normal task"}
    with pytest.raises(ValueError):
        a.create_task(issue,"bad",creator,owner)
    response=owner.create_task(issue,"create",creator,owner)
    tasks=[e for e in read_events(c) if e["kind"]=="create"]
    assert len(tasks)==1 and tasks[0]["target"]==response["task_id"]
    text=tasks[0]["text"]
    # the owner reads the task, so its kind and confidence are in Russian, one word per code
    assert "главный источник сведений, docs/START_HERE.md#scope" in text
    assert "не разрешение на запись" in text and body["write_scope"] in text
    assert "по словам автора: есть факты" in text and _snapshot(product)==files
    assert owner.create_task(issue,"create",creator,owner)==response
