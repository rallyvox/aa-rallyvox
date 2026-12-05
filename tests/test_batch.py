import pytest
from django.core.management import call_command
from django.test import override_settings

from allianceauth.authentication.models import State
from blacklist.models import EveNote

from aa_rallyvox import tasks
from aa_rallyvox.models import RallyVoxUser

from .conftest import API, member
from .test_views import META

pytestmark = pytest.mark.django_db


def linked(make_user, name, **kwargs):
    user = make_user(name, **kwargs)
    RallyVoxUser.objects.create(user=user, member_id=f"m-{name}", character_id=user.profile.main_character.character_id)
    return user


def crowd(make_user, http, access_group, keep, gone):
    """keep 名有权限的成员 + gone 名已失权的成员(都已关联);登记 sync-batch 与每个失权者的 DELETE。"""
    for i in range(keep):
        linked(make_user, f"Keep {i:03}")
    for i in range(gone):
        linked(make_user, f"Gone {i:03}").groups.remove(access_group)
        http.delete(f"{API}/members/m-Gone {i:03}", json={"ok": True})
    http.post(f"{API}/members/sync-batch", json=batch_ok)


def batch_ok(request, context):
    items = request.json()["members"]
    return {"results": [{"index": i, "ok": True, "created": False, "protected": False, "member": member(item["externalId"])} for i, item in enumerate(items)],
            "summary": {"total": len(items), "created": 0, "updated": len(items), "unchanged": 0, "failed": 0}}


def test_full_sync_sends_batches_of_100(make_user, http):
    for i in range(250):
        linked(make_user, f"Pilot {i:03}")
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    summary = tasks.update_all_groups()
    assert [len(call.json()["members"]) for call in http.request_history] == [100, 100, 50]
    assert summary["total"] == 250
    first = http.request_history[0].json()["members"][0]
    assert first["role"] == "member" and first["identities"][0]["main"] is True


def test_members_who_lost_access_are_demoted_in_the_batch_then_kicked(make_user, http, access_group):
    keep = linked(make_user, "Keep")
    gone = linked(make_user, "Gone")
    gone.groups.remove(access_group)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    http.delete(f"{API}/members/m-Gone", json={"ok": True})
    tasks.update_all_groups()
    batch, kick = http.request_history
    assert [(item["externalId"], item["role"]) for item in batch.json()["members"]] == [
        (str(keep.profile.main_character.character_id), "member"), (str(gone.profile.main_character.character_id), "guest")]
    assert kick.method == "DELETE" and kick.qs == {}
    assert list(RallyVoxUser.objects.values_list("member_id", flat=True)) == ["m-Keep"]


@override_settings(RALLYVOX_KICK_ON_REVOKE="demote_guest")
def test_demote_mode_needs_no_extra_requests(make_user, http, access_group):
    linked(make_user, "Gone").groups.remove(access_group)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    tasks.update_all_groups()
    assert [call.method for call in http.request_history] == ["POST"]
    assert not RallyVoxUser.objects.exists()


def test_rate_limit_leaves_the_rest_for_the_next_run(make_user, http, access_group):
    for name in ("Gone A", "Gone B", "Gone C"):
        linked(make_user, name).groups.remove(access_group)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    http.delete(f"{API}/members/m-Gone A", json={"ok": True})
    http.delete(f"{API}/members/m-Gone B", status_code=429, json={"error": "x", "code": "err.botRate"})
    tasks.update_all_groups()
    assert sorted(RallyVoxUser.objects.values_list("member_id", flat=True)) == ["m-Gone B", "m-Gone C"]


def test_kicks_per_run_are_capped(make_user, http, access_group, monkeypatch):
    monkeypatch.setattr(tasks, "KICKS_PER_RUN", 2)
    for name in ("Gone A", "Gone B", "Gone C"):
        linked(make_user, name).groups.remove(access_group)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    http.delete(f"{API}/members/m-Gone A", json={"ok": True})
    http.delete(f"{API}/members/m-Gone B", json={"ok": True})
    tasks.update_all_groups()
    assert list(RallyVoxUser.objects.values_list("member_id", flat=True)) == ["m-Gone C"]


def test_failed_rows_do_not_stop_the_batch(make_user, http, caplog):
    linked(make_user, "Spy")
    linked(make_user, "Fine")

    def respond(request, context):
        data = batch_ok(request, context)
        data["results"][0] = {"index": 0, "ok": False, "status": 403, "code": "err.banned", "error": "banned"}
        return data

    http.post(f"{API}/members/sync-batch", json=respond)
    tasks.update_all_groups()
    assert "err.banned" in caplog.text and RallyVoxUser.objects.count() == 2


def test_blacklisting_a_character_bans_the_member(make_user, http, django_capture_on_commit_callbacks):
    """真实联动:allianceauth-blacklist 拉黑主角色 → 账号进 Blacklist 状态失去服务权限 → AA 调本插件 → DELETE ?ban=1。
    (AA 的状态只看主角色;只拉黑小号时不变状态,但之后任何一次失权处置都会因 core.blacklisted 命中而改为拉黑。)"""
    call_command("blacklist_state")
    member_state = State.objects.get(name="Member")
    # AA 5 的 State.permissions 指向 Permission 的代理模型,按主键添加两个版本都通用
    member_state.permissions.add(*tasks_access_perm().values_list("pk", flat=True))
    spy = make_user("Spy", alts=["Spy Alt"], access=False)
    member_state.member_characters.add(spy.profile.main_character)
    spy.refresh_from_db()
    assert spy.profile.state == member_state
    RallyVoxUser.objects.create(user=spy, member_id="m-Spy", character_id=spy.profile.main_character.character_id)
    http.delete(f"{API}/members/m-Spy", json={"ok": True, "ban": {}})
    # AA 在事务提交后才重算状态、通知各服务,这里执行提交回调
    with django_capture_on_commit_callbacks(execute=True):
        EveNote.objects.create(eve_id=spy.profile.main_character.character_id, eve_name="Spy", eve_catagory="character", added_by="t", reason="spy", blacklisted=True)
    (call,) = http.request_history
    assert (call.method, call.qs) == ("DELETE", {"ban": ["1"], "reason": ["alliance auth blacklist"]})
    assert not RallyVoxUser.objects.exists()
    spy.refresh_from_db()
    assert spy.profile.state.name == "Blacklist"


def tasks_access_perm():
    from django.contrib.auth.models import Permission
    return Permission.objects.filter(codename="access_rallyvox")


def test_preban_command_bans_blacklisted_characters(http, capsys):
    note = dict(added_by="t", reason="r", blacklisted=True)
    EveNote.objects.bulk_create([
        EveNote(eve_id=9001, eve_name="Known Spy", eve_catagory="character", **note),
        EveNote(eve_id=9002, eve_name="New Spy", eve_catagory="character", **note),
        EveNote(eve_id=6666, eve_name="Bad Corp", eve_catagory="corporation", **note),
        EveNote(eve_id=9003, eve_name="Just a note", eve_catagory="character", **{**note, "blacklisted": False}),
    ])
    http.get(f"{API}/bans", json={"bans": [{"id": "b1", "name": "Known Spy", "userId": None, "externalIds": ["eve:9001"], "reason": "", "by": "AA", "at": 1}]})
    http.post(f"{API}/bans", status_code=201, json={"ban": {}, "created": True})
    call_command("rallyvox_preban_blacklist")
    posts = [call.json() for call in http.request_history if call.method == "POST"]
    assert posts == [{"provider": "eve", "externalId": "9002", "name": "New Spy", "reason": "Alliance Auth blacklist"}]
    out = capsys.readouterr().out
    assert "Banned 1 characters; 1 were already" in out and "1 corporation / alliance entries" in out


def test_removal_limit_is_twenty_percent_but_never_below_five():
    assert [tasks.removal_limit(managed) for managed in (0, 1, 25, 26, 30, 500)] == [5, 5, 5, 6, 6, 100]
    with override_settings(RALLYVOX_REMOVAL_GUARD=50):
        assert tasks.removal_limit(30) == 15
    with override_settings(RALLYVOX_REMOVAL_GUARD=0):
        assert tasks.removal_limit(30) is None


@pytest.mark.parametrize("value", [-1, 101, "20", 0.2])
def test_removal_guard_setting_is_validated(value):
    with override_settings(RALLYVOX_REMOVAL_GUARD=value), pytest.raises(ValueError):
        tasks.removal_limit(30)


def test_removal_guard_holds_everyone_who_lost_access(make_user, http, access_group, caplog):
    """30 名已关联成员里 7 人失权(上限 max(5, ceil(30 × 20%)) = 6):这 7 人不降级、不移出、不删关联,其余 23 人照常同步。"""
    crowd(make_user, http, access_group, keep=23, gone=7)
    tasks.update_all_groups()
    (batch,) = http.request_history
    assert len(batch.json()["members"]) == 23 and {item["role"] for item in batch.json()["members"]} == {"member"}
    assert RallyVoxUser.objects.count() == 30
    assert "removal guard: 7 of 30 linked members would lose access in this run (limit 6)" in caplog.text


def test_removals_up_to_the_limit_go_through(make_user, http, access_group):
    crowd(make_user, http, access_group, keep=24, gone=6)
    tasks.update_all_groups()
    assert [call.method for call in http.request_history] == ["POST"] + ["DELETE"] * 6
    assert RallyVoxUser.objects.count() == 24


def test_small_communities_may_always_lose_five(make_user, http, access_group):
    """只有 5 名已关联成员且全部失权:20% 只有 1 人,但下限是 5 人,照常移出。"""
    crowd(make_user, http, access_group, keep=0, gone=5)
    tasks.update_all_groups()
    assert [call.method for call in http.request_history] == ["POST"] + ["DELETE"] * 5
    assert not RallyVoxUser.objects.exists()


@override_settings(RALLYVOX_KICK_ON_REVOKE="demote_guest")
def test_removal_guard_also_holds_demotions(make_user, http, access_group):
    crowd(make_user, http, access_group, keep=23, gone=7)
    tasks.update_all_groups()
    (batch,) = http.request_history
    assert "guest" not in {item["role"] for item in batch.json()["members"]}
    assert RallyVoxUser.objects.count() == 30


@pytest.mark.parametrize("guard", [0, 50])
def test_removal_guard_can_be_turned_off_or_loosened(make_user, http, access_group, guard):
    crowd(make_user, http, access_group, keep=23, gone=7)
    with override_settings(RALLYVOX_REMOVAL_GUARD=guard):
        tasks.update_all_groups()
    assert [call.method for call in http.request_history] == ["POST"] + ["DELETE"] * 7
    assert RallyVoxUser.objects.count() == 23


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_groups": ["FC"], "role": "ca", "scope": "r-gone", "groups": ["g-supers"]},
                                      {"aa_groups": ["Wing"], "role": "ca2", "scope": "r-wing"}])
def test_stale_channel_mappings_are_skipped_in_full_sync(make_user, http, caplog):
    """r-gone 已删除:那条规则只丢马甲、权限组照给,整批只取一次 /meta,其他人的有效映射不受影响。"""
    linked(make_user, "Fc", groups=["FC"])
    linked(make_user, "Wing", groups=["Wing"])
    linked(make_user, "Both", groups=["FC", "Wing"])
    http.get(f"{API}/meta", json=META)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    tasks.update_all_groups()
    meta, batch = http.request_history
    assert meta.method == "GET"
    assert [(item["role"], item.get("scope"), item["groups"]) for item in batch.json()["members"]] == [
        ("member", None, ["g-supers"]), ("ca2", "r-wing", []), ("ca2", "r-wing", ["g-supers"])]
    assert caplog.text.count("ca → r-gone no longer matches a channel") == 1


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_groups": ["Supers"], "role": "vip", "groups": ["g-supers", "g-gone"]},
                                      {"aa_groups": ["Old"], "groups": ["g-gone", "g-scouts"]}])
def test_deleted_access_groups_are_left_out_in_full_sync(make_user, http, caplog):
    """权限组 g-gone 已删除:全团同步整批 0 失败,各人只带还在的组,马甲照常;每个失效组只记一条警告。"""
    linked(make_user, "Super", groups=["Supers"])
    linked(make_user, "Oldie", groups=["Old"])
    linked(make_user, "Both", groups=["Supers", "Old"])
    http.get(f"{API}/meta", json=META)
    http.post(f"{API}/members/sync-batch", json=batch_ok)
    tasks.update_all_groups()
    meta, batch = http.request_history
    assert meta.method == "GET"
    assert [(item["role"], item["groups"]) for item in batch.json()["members"]] == [
        ("vip", ["g-supers"]), ("member", ["g-scouts"]), ("vip", ["g-supers", "g-scouts"])]
    assert caplog.text.count("refers to access group g-gone, which no longer exists") == 1
