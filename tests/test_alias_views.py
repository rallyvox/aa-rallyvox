"""服务卡片上的「Set alias」按钮与外号设置页:保存后当场同步,语音昵称立即更新。"""
import pytest
from django.contrib import admin
from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse

from aa_rallyvox.models import RallyVoxUser

from .conftest import API, member

pytestmark = pytest.mark.django_db

ALIAS_FORMAT = "【{corp_name}】{main_name}/{alias}"


def linked(make_user, name, alias=""):
    user = make_user(name)
    RallyVoxUser.objects.create(user=user, member_id=f"m-{name}", character_id=user.profile.main_character.character_id, alias=alias)
    return user


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def test_services_card_shows_alias_button_only_when_the_format_uses_alias(client, make_user):
    user = linked(make_user, "Pilot", "老王")
    client.force_login(user)
    # 默认格式没有 {alias}:没有按钮,但已激活的卡片显示当前语音昵称
    page = client.get(reverse("services:services")).content.decode()
    assert reverse("aa_rallyvox:alias") not in page and "[ALPHA] Pilot" in page
    assert reverse("aa_rallyvox:deactivate") in page
    with override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT):
        page = client.get(reverse("services:services")).content.decode()
        assert f'href="{reverse("aa_rallyvox:alias")}"' in page and "fa-pen-to-square" in page and "Set alias" in page
        assert "【Corp ALPHA】Pilot/老王" in page
        # 清空外号后卡片上的昵称跟着变
        RallyVoxUser.objects.filter(user=user).update(alias="")
        page = client.get(reverse("services:services")).content.decode()
        assert "【Corp ALPHA】Pilot" in page and "Pilot/" not in page


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_services_card_hides_alias_button_until_activated(client, make_user):
    client.force_login(make_user("Newbie"))
    page = client.get(reverse("services:services")).content.decode()
    assert reverse("aa_rallyvox:activate") in page
    assert reverse("aa_rallyvox:alias") not in page and reverse("aa_rallyvox:deactivate") not in page
    assert "【Corp ALPHA】Newbie" not in page


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_alias_page_requires_an_activated_account(client, make_user, http):
    client.force_login(make_user("Newbie"))
    for response in (client.get(reverse("aa_rallyvox:alias")), client.post(reverse("aa_rallyvox:alias"), {"alias": "老王"})):
        assert response.status_code == 302 and response["Location"] == reverse("services:services")
        assert "Activate your RallyVox account" in messages_of(response)[-1]
    assert http.request_history == [] and not RallyVoxUser.objects.exists()


def test_alias_page_needs_the_service_permission(client, make_user, http):
    user = make_user("Nobody", access=False)
    RallyVoxUser.objects.create(user=user, member_id="m-x", character_id=1)
    client.force_login(user)
    response = client.post(reverse("aa_rallyvox:alias"), {"alias": "老王"})
    assert response.status_code == 302 and response["Location"] != reverse("services:services")
    assert RallyVoxUser.objects.get(user=user).alias == "" and http.request_history == []


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_alias_page_shows_preview_and_prefilled_input(client, make_user):
    client.force_login(linked(make_user, "Pilot", "老王"))
    page = client.get(reverse("aa_rallyvox:alias")).content.decode()
    assert "【Corp ALPHA】Pilot/老王" in page
    assert 'name="alias"' in page and 'value="老王"' in page and 'maxlength="32"' in page
    assert "csrfmiddlewaretoken" in page and reverse("services:services") in page


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_saving_alias_syncs_the_new_nickname_at_once(client, make_user, http):
    user = linked(make_user, "Pilot")
    http.post(f"{API}/members/sync", json={"member": member("m-Pilot"), "created": False, "protected": False})
    client.force_login(user)
    response = client.post(reverse("aa_rallyvox:alias"), {"alias": "  老王\r\n"})
    assert response.status_code == 302 and response["Location"] == reverse("services:services")
    assert "nickname has been updated" in messages_of(response)[-1]
    assert RallyVoxUser.objects.get(user=user).alias == "老王"
    (call,) = http.request_history
    assert call.json()["name"] == "【Corp ALPHA】Pilot/老王"
    # 超过 32 个字的只留前 32 个
    client.post(reverse("aa_rallyvox:alias"), {"alias": "王" * 40})
    assert RallyVoxUser.objects.get(user=user).alias == "王" * 32
    # 留空保存即移除外号,昵称里不留分隔符
    client.post(reverse("aa_rallyvox:alias"), {"alias": ""})
    assert RallyVoxUser.objects.get(user=user).alias == ""
    assert http.request_history[-1].json()["name"] == "【Corp ALPHA】Pilot" and len(http.request_history) == 3


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_alias_is_kept_when_the_sync_fails(client, make_user, http):
    user = linked(make_user, "Pilot")
    http.post(f"{API}/members/sync", status_code=503, json={})
    client.force_login(user)
    response = client.post(reverse("aa_rallyvox:alias"), {"alias": "老王"})
    assert response["Location"] == reverse("services:services")
    assert "saved, but RallyVox could not be updated" in messages_of(response)[-1]
    assert RallyVoxUser.objects.get(user=user).alias == "老王"


@override_settings(RALLYVOX_NICKNAME_FORMAT=ALIAS_FORMAT)
def test_admin_can_search_and_edit_alias(make_user, http):
    model_admin = admin.site._registry[RallyVoxUser]
    assert {"user__username", "alias", "member_id"} <= set(model_admin.search_fields)
    assert "alias" in model_admin.list_display and "alias" not in model_admin.readonly_fields
    user = linked(make_user, "Pilot")
    http.post(f"{API}/members/sync", json={"member": member("m-Pilot"), "created": False, "protected": False})
    service_user = RallyVoxUser.objects.get(user=user)
    service_user.alias = " 后台改的 "
    model_admin.save_model(None, service_user, None, True)
    assert RallyVoxUser.objects.get(user=user).alias == "后台改的"
    assert http.request_history[-1].json()["name"] == "【Corp ALPHA】Pilot/后台改的"
