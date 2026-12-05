import pytest
from django.contrib.auth.models import Group
from django.test import override_settings

from allianceauth.authentication.models import State
from blacklist.models import EveNote

from aa_rallyvox import core
from aa_rallyvox.models import RoleMapRule


def rule(groups=(), states=(), role="", scope="", rv_groups=()):
    return {"aa_groups": set(groups), "aa_states": set(states), "role": role, "scope": scope, "groups": list(rv_groups)}


def test_resolve_takes_highest_role_and_merges_groups():
    rules = [
        rule(states=["Member"], role="member", rv_groups=["g-all"]),
        rule(groups=["Supers"], rv_groups=["g-supers", "g-all"]),
        rule(groups=["Directors"], role="vip", rv_groups=["g-dir"]),
        rule(groups=["FC"], role="ca", scope="room-fleet"),
        rule(groups=["Scouts"], role="ca2", scope="room-scout", rv_groups=["g-scout"]),
    ]
    assert core.resolve(rules, ["Supers", "Directors"], "Member") == ("vip", None, ["g-all", "g-supers", "g-dir"])
    assert core.resolve(rules, ["Scouts", "FC"], "Guest") == ("ca", "room-fleet", ["g-scout"])
    assert core.resolve(rules, ["Scouts"], "Guest") == ("ca2", "room-scout", ["g-scout"])
    # 只命中给组的规则时默认 member
    assert core.resolve(rules, ["Supers"], "Guest") == ("member", None, ["g-supers", "g-all"])
    assert core.resolve(rules, [], "Guest") == ("member", None, [])


META = {"rooms": [{"id": "r-hall", "parent": None}, {"id": "r-fleet", "parent": None}, {"id": "r-wing", "parent": "r-fleet"}],
        "groups": [{"id": "g-old", "name": "Old"}, {"id": "g-supers", "name": "Supers"}]}


def test_stale_channel_rules_lose_only_their_role():
    rules = [
        rule(groups=["FC"], role="ca", scope="r-fleet"),
        rule(groups=["Old FC"], role="ca", scope="r-gone", rv_groups=["g-old"]),  # 频道已删除
        rule(groups=["Wing FC"], role="ca", scope="r-wing"),                     # ca 指向二级频道
        rule(groups=["Hall"], role="ca2", scope="r-hall"),                       # ca2 指向顶级频道
        rule(groups=["Wing"], role="ca2", scope="r-wing"),
        rule(groups=["Typo"], role="ca", scope=""),                              # local.py 里漏填频道
        rule(groups=["Directors"], role="vip"),
    ]
    fixed, stale, gone = core.drop_stale(rules, META)
    assert (stale, gone) == ([rules[1], rules[2], rules[3], rules[5]], [])
    assert [(item["role"], item["scope"], item["groups"]) for item in fixed] == [
        ("ca", "r-fleet", []), ("", "", ["g-old"]), ("", "", []), ("", "", []), ("ca2", "r-wing", []), ("", "", []), ("vip", "", [])]
    # 失效规则的权限组照给,马甲回落到其余命中规则,都没有时为 member
    assert core.resolve(fixed, ["Old FC", "Directors"], "Member") == ("vip", None, ["g-old"])
    assert core.resolve(fixed, ["Old FC", "Wing"], "Member") == ("ca2", "r-wing", ["g-old"])
    assert core.resolve(fixed, ["Old FC"], "Member") == ("member", None, ["g-old"])


def test_deleted_access_groups_are_dropped_from_rules():
    rules = [
        rule(groups=["Supers"], role="vip", rv_groups=["g-supers", "g-gone"]),
        rule(states=["Member"], rv_groups=["g-gone", "g-also-gone"]),
        rule(groups=["Wing"], role="ca", scope="r-wing", rv_groups=["g-old", "g-gone"]),  # 频道层级也不对
    ]
    fixed, stale, gone = core.drop_stale(rules, META)
    assert (stale, gone) == ([rules[2]], ["g-gone", "g-also-gone"])
    assert [(item["role"], item["scope"], item["groups"]) for item in fixed] == [
        ("vip", "", ["g-supers"]), ("", "", []), ("", "", ["g-old"])]
    # 只剩失效组的规则仍然「命中」,不影响准入(AA 的准入看 access_rallyvox 权限),只是不再带组
    assert core.resolve(fixed, [], "Member") == ("member", None, [])
    assert core.resolve(fixed, ["Supers", "Wing"], "Member") == ("vip", None, ["g-supers", "g-old"])


@pytest.mark.django_db
@override_settings(RALLYVOX_ROLE_MAP=[{"aa_states": ["Member"], "role": "member", "groups": ["g-static"]}])
def test_rules_merge_local_settings_and_admin():
    stored = RoleMapRule.objects.create(name="Supers", role="vip", groups=["g-supers"])
    stored.aa_groups.add(Group.objects.create(name="Supers"))
    stored.aa_states.add(State.objects.get(name="Member"))
    assert core.rules() == [rule(states=["Member"], role="member", rv_groups=["g-static"]),
                            rule(groups=["Supers"], states=["Member"], role="vip", rv_groups=["g-supers"])]


@pytest.mark.django_db
def test_payload_carries_main_and_alts(make_user):
    user = make_user("Xerxes", alts=["Zeta Alt", "Alpha Alt"], groups=["Supers"])
    RoleMapRule.objects.create(name="Supers", groups=["g-supers"]).aa_groups.add(Group.objects.get(name="Supers"))
    body = core.payload(user, core.rules())
    assert body["provider"] == "eve" and body["externalId"] == str(user.profile.main_character.character_id)
    assert body["name"] == "[ALPHA] Xerxes"
    assert (body["role"], body["groups"], "scope" in body) == ("member", ["g-supers"], False)
    assert [(item["name"], item["main"]) for item in body["identities"]] == [("Xerxes", True), ("Alpha Alt", False), ("Zeta Alt", False)]
    assert body["identities"][0] | {"id": "x"} == {"provider": "eve", "id": "x", "name": "Xerxes", "corpId": "1001", "corpName": "Corp ALPHA",
                                                   "corpTicker": "ALPHA", "allianceId": "5001", "allianceName": "Alpha Alliance", "allianceTicker": "AAA", "main": True}


@pytest.mark.django_db
def test_identities_capped_at_20(make_user):
    user = make_user("Main", alts=[f"Alt {i:02}" for i in range(25)])
    ids = core.identities(user)
    assert len(ids) == 20 and ids[0]["name"] == "Main" and ids[0]["main"]


@pytest.mark.django_db
@override_settings(RALLYVOX_NICKNAME_FORMAT="{main_name} <{alliance_or_corp_ticker}>")
def test_nickname_format_is_configurable(make_user):
    assert core.nickname(make_user("Xerxes")) == "Xerxes <AAA>"


@pytest.mark.django_db
def test_blacklisted_by_character_corporation_or_alliance(make_user):
    clean = make_user("Clean")
    spy = make_user("Spy", alts=["Spy Alt"])
    hostile_corp = make_user("Hostile", corp_id=6666, corp_ticker="BAD", alliance_id=None)
    hostile_alliance = make_user("Ally", alliance_id=7777)
    alt = spy.character_ownerships.get(character__character_name="Spy Alt").character
    note = dict(eve_name="x", added_by="t", reason="r", blacklisted=True)
    # bulk_create 不触发黑名单插件自己的信号(它会去 ESI 建军团 / 联盟资料),这里只测判断口径
    EveNote.objects.bulk_create([
        EveNote(eve_id=alt.character_id, eve_catagory="character", **note),
        EveNote(eve_id=6666, eve_catagory="corporation", **note),
        EveNote(eve_id=7777, eve_catagory="alliance", **note),
        # 只是备注、没拉黑的不算
        EveNote(eve_id=clean.profile.main_character.character_id, eve_catagory="character", **{**note, "blacklisted": False}),
    ])
    assert [core.blacklisted(user) for user in (clean, spy, hostile_corp, hostile_alliance)] == [False, True, True, True]
