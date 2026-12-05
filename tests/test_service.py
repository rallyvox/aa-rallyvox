import pytest
from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse

from allianceauth.notifications.models import Notification

from aa_rallyvox.auth_hooks import RallyVoxService
from aa_rallyvox.models import RallyVoxUser

from .conftest import API, member
from .test_views import META

pytestmark = pytest.mark.django_db


def test_activate_syncs_main_and_alts_then_redirects(client, make_user, http):
    user = make_user("Xerxes", alts=["Xerxes Alt"])
    http.post(f"{API}/members/sync", status_code=201, json={"member": member("m-1"), "created": True})
    http.post(f"{API}/members/activate", json={"url": "https://voice.example.com/api/auth/activate?token=abc", "expiresAt": 1})
    client.force_login(user)
    response = client.get(reverse("aa_rallyvox:activate"))
    assert response.status_code == 302 and response["Location"] == "https://voice.example.com/api/auth/activate?token=abc"
    sync, activate = http.request_history
    assert [item["name"] for item in sync.json()["identities"]] == ["Xerxes", "Xerxes Alt"]
    assert activate.json() == {"memberId": "m-1"}
    link = RallyVoxUser.objects.get(user=user)
    assert (link.member_id, link.character_id) == ("m-1", user.profile.main_character.character_id)


def test_activate_needs_permission(client, make_user):
    client.force_login(make_user("Nobody", access=False))
    assert client.get(reverse("aa_rallyvox:activate")).status_code == 302
    assert not RallyVoxUser.objects.exists()


@pytest.mark.parametrize("code, text", [
    ("err.botProtectedRole", "owner or admin"),
    ("err.botCrossGuild", "other communities"),
])
def test_protected_members_are_told_to_use_their_password(client, make_user, http, code, text):
    user = make_user("Boss")
    http.post(f"{API}/members/sync", json={"member": member("m-boss", role="ma"), "created": False, "protected": True})
    http.post(f"{API}/members/activate", status_code=403, json={"error": "x", "code": code})
    client.force_login(user)
    response = client.get(reverse("aa_rallyvox:activate"))
    assert response["Location"] == reverse("services:services")
    assert text in str(list(get_messages(response.wsgi_request))[0])
    # 同步本身成功了,照常关联,之后的权限组同步对他依然生效
    assert RallyVoxUser.objects.filter(user=user, member_id="m-boss").exists()


def test_banned_player_cannot_activate(client, make_user, http):
    http.post(f"{API}/members/sync", status_code=403, json={"error": "x", "code": "err.banned"})
    client.force_login(make_user("Spy"))
    response = client.get(reverse("aa_rallyvox:activate"))
    assert "banned" in str(list(get_messages(response.wsgi_request))[0])
    assert not RallyVoxUser.objects.exists()


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_groups": ["FC"], "role": "ca", "scope": "r-wing", "groups": ["g-supers"]}])
def test_activate_with_a_stale_channel_mapping_still_works(client, make_user, http, caplog):
    """映射的 ca 指向二级频道(层级不符):不再让服务端以 err.caScope 拒绝激活,这条规则只丢掉马甲,权限组照给。"""
    user = make_user("Xerxes", groups=["FC"])
    http.get(f"{API}/meta", json=META)
    http.post(f"{API}/members/sync", status_code=201, json={"member": member("m-1"), "created": True})
    http.post(f"{API}/members/activate", json={"url": "https://voice.example.com/api/auth/activate?token=abc", "expiresAt": 1})
    client.force_login(user)
    response = client.get(reverse("aa_rallyvox:activate"))
    assert response.status_code == 302 and response["Location"] == "https://voice.example.com/api/auth/activate?token=abc"
    meta, sync, _ = http.request_history
    assert (meta.method, sync.json()["role"], "scope" in sync.json(), sync.json()["groups"]) == ("GET", "member", False, ["g-supers"])
    assert "ca → r-wing no longer matches a channel" in caplog.text


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_groups": ["FC"], "role": "ca", "scope": "r-fleet"}])
def test_single_sync_keeps_a_valid_channel_mapping(make_user, http, caplog):
    http.get(f"{API}/meta", json=META)
    http.post(f"{API}/members/sync", json={"member": member("m-Fc"), "created": False, "protected": False})
    RallyVoxService().update_groups(linked(make_user, "Fc", groups=["FC"]))
    meta, sync = http.request_history
    assert (sync.json()["role"], sync.json()["scope"]) == ("ca", "r-fleet")
    assert "no longer matches" not in caplog.text


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_groups": ["Supers"], "groups": ["g-supers", "g-gone"]}, {"aa_groups": ["Old"], "groups": ["g-gone"]}])
def test_single_sync_drops_a_deleted_access_group(make_user, http, caplog):
    """权限组 g-gone 已在 RallyVox 删除:单人同步不再被 400 err.params 拒绝,只带还在的组;只命中失效组的人照常同步(不带组)。"""
    http.get(f"{API}/meta", json=META)
    http.post(f"{API}/members/sync", [{"json": {"member": member(f"m-{name}"), "created": False, "protected": False}} for name in ("Super", "Oldie")])
    service = RallyVoxService()
    service.update_groups(linked(make_user, "Super", groups=["Supers"]))
    service.update_groups(linked(make_user, "Oldie", groups=["Old"]))
    syncs = [call.json() for call in http.request_history if call.method == "POST"]
    assert [(body["role"], body["groups"]) for body in syncs] == [("member", ["g-supers"]), ("member", [])]
    assert "refers to access group g-gone, which no longer exists" in caplog.text


@override_settings(RALLYVOX_ROLE_MAP=[{"aa_states": ["Guest"], "role": "vip"}])
def test_rules_without_channels_or_groups_need_no_meta(make_user, http):
    http.post(f"{API}/members/sync", json={"member": member("m-Vip"), "created": False, "protected": False})
    RallyVoxService().update_groups(linked(make_user, "Vip"))
    (sync,) = http.request_history
    assert sync.json()["role"] == "vip"


def linked(make_user, name, **kwargs):
    user = make_user(name, **kwargs)
    RallyVoxUser.objects.create(user=user, member_id=f"m-{name}", character_id=user.profile.main_character.character_id)
    return user


@pytest.mark.parametrize("mode, method, query", [
    ("kick", "DELETE", {}),
    ("ban", "DELETE", {"ban": ["1"], "reason": ["alliance auth: access revoked"]}),
    ("demote_guest", "POST", {}),
])
def test_delete_user_follows_kick_mode(make_user, http, mode, method, query):
    user = linked(make_user, "Leaver")
    http.delete(f"{API}/members/m-Leaver", json={"ok": True})
    http.post(f"{API}/members/sync", json={"member": member("m-Leaver", role="guest"), "created": False, "protected": False})
    with override_settings(RALLYVOX_KICK_ON_REVOKE=mode):
        assert RallyVoxService().delete_user(user) is True
    (call,) = http.request_history
    assert (call.method, call.qs) == (method, query)
    if mode == "demote_guest":
        assert call.json() == {"provider": "eve", "externalId": str(user.profile.main_character.character_id), "role": "guest", "groups": []}
    assert not RallyVoxUser.objects.filter(user=user).exists()


def test_protected_member_is_ignored_on_revoke(make_user, http):
    user = linked(make_user, "Boss")
    http.delete(f"{API}/members/m-Boss", status_code=403, json={"error": "x", "code": "err.botProtectedRole"})
    assert RallyVoxService().delete_user(user) is True
    assert len(http.request_history) == 1 and not RallyVoxUser.objects.exists()


def test_failed_revoke_keeps_the_link(make_user, http):
    user = linked(make_user, "Leaver")
    http.delete(f"{API}/members/m-Leaver", status_code=503, json={})
    assert RallyVoxService().delete_user(user) is False
    assert RallyVoxUser.objects.filter(user=user).exists()


def test_validate_user_kicks_members_who_lost_access(make_user, http, access_group):
    user = linked(make_user, "Leaver")
    service = RallyVoxService()
    service.validate_user(user)
    assert http.request_history == []
    user.groups.remove(access_group)
    http.delete(f"{API}/members/m-Leaver", json={"ok": True})
    service.validate_user(type(user).objects.get(pk=user.pk))
    assert [call.method for call in http.request_history] == ["DELETE"]
    assert Notification.objects.filter(user=user, title="RallyVox Account Disabled").exists()


def test_update_groups_resyncs_linked_members_only(make_user, http):
    http.post(f"{API}/members/sync", json={"member": member("m-Linked"), "created": False, "protected": False})
    service = RallyVoxService()
    service.update_groups(make_user("Unlinked"))
    service.update_groups(linked(make_user, "Linked", groups=["Supers"]))
    (call,) = http.request_history
    assert call.json()["name"] == "[ALPHA] Linked"
