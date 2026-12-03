import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

from aa_rallyvox.admin import RoleMapRuleForm
from aa_rallyvox.models import RallyVoxUser

from .conftest import API, member

pytestmark = pytest.mark.django_db

META = {
    "guild": {"name": "Test", "number": 12345678, "reception": "r-hall", "lang": "en", "timeZone": "UTC"},
    "rooms": [
        {"id": "r-hall", "num": 1001, "name": "Hall", "parent": None, "mode": "free", "minRole": None, "hidden": False, "allowedGroups": []},
        {"id": "r-fleet", "num": 1002, "name": "Fleet", "parent": None, "mode": "free", "minRole": None, "hidden": False, "allowedGroups": []},
        {"id": "r-wing", "num": 1003, "name": "Wing", "parent": "r-fleet", "mode": "free", "minRole": None, "hidden": False, "allowedGroups": []},
    ],
    "groups": [{"id": "g-supers", "name": "Supers"}, {"id": "g-scouts", "name": "Scouts"}],
    "roles": [],
}


@pytest.fixture
def director(client, make_user):
    user = make_user("Director")
    user.user_permissions.add(*Permission.objects.filter(codename__in=["view_reports", "view_audit"]))
    client.force_login(user)
    return user


def test_activity_report_sorts_by_last_week_and_filters_inactive(client, director, http):
    linked = director
    RallyVoxUser.objects.create(user=linked, member_id="m-a", character_id=linked.profile.main_character.character_id)
    http.get(f"{API}/meta", json=META)
    http.get(f"{API}/members", json={"members": [
        member("m-a", name="Busy", voiceSeconds=72000, weekVoiceSeconds=36000, active=True, online=True, room="r-fleet"),
        member("m-b", name="Idle", voiceSeconds=3600, weekVoiceSeconds=0),
    ]})
    page = client.get(reverse("aa_rallyvox:activity")).content.decode()
    assert page.index("Busy") < page.index("Idle") and "Fleet" in page and "10.0" in page and "Director" in page
    idle = client.get(reverse("aa_rallyvox:activity") + "?inactive=1").content.decode()
    assert "Idle" in idle and "Busy" not in idle


def test_roster_lists_channel_and_exports_safe_csv(client, director, http):
    http.get(f"{API}/meta", json=META)
    http.get(f"{API}/members", json={"members": [member("m-a", name="=cmd()", identities=[
        {"provider": "eve", "id": "9001", "name": "Xerxes", "corpTicker": "ALPHA", "main": True}])]})
    page = client.get(reverse("aa_rallyvox:roster") + "?room=r-fleet").content.decode()
    assert "Xerxes" in page and http.request_history[-1].qs == {"room": ["r-fleet"]}
    response = client.get(reverse("aa_rallyvox:roster") + "?room=r-fleet&format=csv")
    body = response.content.decode("utf-8")
    assert response["Content-Type"].startswith("text/csv") and body.startswith("﻿")
    assert "'=cmd(),Xerxes,9001,ALPHA,member" in body
    assert response["Content-Disposition"] == 'attachment; filename="rallyvox-roster-r-fleet.csv"'
    # 下载文件名里的频道 id 只留安全字符,全是特殊字符时回退为 room
    odd = client.get(reverse("aa_rallyvox:roster") + "?room=r%22x%3B.y&format=csv")
    assert odd["Content-Disposition"] == 'attachment; filename="rallyvox-roster-rxy.csv"'
    bad = client.get(reverse("aa_rallyvox:roster") + "?room=%22%3B%20&format=csv")
    assert bad["Content-Disposition"] == 'attachment; filename="rallyvox-roster-room.csv"'


def test_alts_page_explains_missing_scope(client, director, http):
    http.get(f"{API}/alts", status_code=403, json={"error": "x", "code": "err.botScope"})
    assert "audit:read" in client.get(reverse("aa_rallyvox:alts")).content.decode()
    http.get(f"{API}/alts", json={"groups": [[member("m-1", name="Twin A"), member("m-2", name="Twin B", role="guest")]]})
    page = client.get(reverse("aa_rallyvox:alts")).content.decode()
    assert "Twin A" in page and "Twin B" in page


def test_reports_need_permission(client, make_user):
    client.force_login(make_user("Pleb"))
    assert client.get(reverse("aa_rallyvox:activity")).status_code == 302
    assert client.get(reverse("aa_rallyvox:alts")).status_code == 302


def test_services_page_renders_the_card(client, make_user):
    client.force_login(make_user("Pilot"))
    page = client.get(reverse("services:services")).content.decode()
    assert "RallyVox" in page and reverse("aa_rallyvox:activate") in page


def test_admin_form_offers_groups_and_checks_channel_level(http):
    http.get(f"{API}/meta", json=META)
    form = RoleMapRuleForm()
    assert form.fields["groups"].choices == [("g-supers", "Supers"), ("g-scouts", "Scouts")]
    assert ("r-wing", "1003 · — Wing") in form.fields["scope"].choices
    bad = RoleMapRuleForm(data={"name": "FC", "role": "ca", "scope": "r-wing", "groups": ["g-supers"]})
    assert not bad.is_valid() and "scope" in bad.errors
    good = RoleMapRuleForm(data={"name": "FC", "role": "ca", "scope": "r-fleet", "groups": ["g-supers"]})
    assert good.is_valid(), good.errors
    assert good.save().groups == ["g-supers"]
    plain = RoleMapRuleForm(data={"name": "Supers", "role": "", "scope": "r-fleet", "groups": ["g-scouts"]})
    assert plain.is_valid() and plain.save().scope == ""


def test_admin_form_survives_rallyvox_outage(http):
    http.get(f"{API}/meta", status_code=503, json={})
    form = RoleMapRuleForm()
    assert form.fields["groups"].choices == [] and "Could not load" in str(form.fields["groups"].help_text)
