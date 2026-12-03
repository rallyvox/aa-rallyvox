"""测试夹具:Celery 同步执行、所有 HTTP 走 requests-mock(未登记的请求直接报错)、造 AA 账号与角色的工厂。"""
import itertools

import pytest
from celery import current_app
from django.contrib.auth.models import Group, Permission, User

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCharacter

API = "https://voice.example.com/api/v1"
_ids = itertools.count(90000001)


@pytest.fixture(autouse=True)
def eager_celery():
    current_app.conf.task_always_eager = True
    current_app.conf.task_eager_propagates = True
    current_app.conf.ONCE = {"backend": "allianceauth.services.tasks.DjangoBackend", "settings": {}}


@pytest.fixture(autouse=True)
def http(requests_mock):
    """所有外部请求都必须在用例里登记,漏登记的会以 NoMockAddress 失败。"""
    return requests_mock


@pytest.fixture
def access_group(db):
    group = Group.objects.create(name="Voice")
    group.permissions.add(Permission.objects.get(codename="access_rallyvox"))
    return group


def character(name, corp_id=1001, corp_ticker="ALPHA", alliance_id=5001, alliance_ticker="AAA"):
    return EveCharacter.objects.create(character_id=next(_ids), character_name=name, corporation_id=corp_id, corporation_name=f"Corp {corp_ticker}",
                                       corporation_ticker=corp_ticker, alliance_id=alliance_id, alliance_name="Alpha Alliance" if alliance_id else "",
                                       alliance_ticker=alliance_ticker)


@pytest.fixture
def make_user(db, access_group):
    """make_user("Xerxes", alts=["Alt One"], groups=["Supers"], access=True) → 带主角色与小号的 AA 账号。"""

    def make(main_name, alts=(), groups=(), access=True, **main_fields):
        user = User.objects.create_user(main_name.replace(" ", "_"))
        main = character(main_name, **main_fields)
        for item in [main] + [character(alt) for alt in alts]:
            CharacterOwnership.objects.create(user=user, character=item, owner_hash=f"hash-{item.character_id}")
        user.profile.main_character = main
        user.profile.save()
        for name in groups:
            user.groups.add(Group.objects.get_or_create(name=name)[0])
        if access:
            user.groups.add(access_group)
        return User.objects.get(pk=user.pk)

    return make


def member(member_id, name="[ALPHA] Xerxes", role="member", **extra):
    """BOT-API 3.2 格式的成员。"""
    return {"id": member_id, "name": name, "role": role, "scope": None, "muted": False, "online": False, "room": None, "joinedAt": 1763900000000,
            "groups": [], "voiceSeconds": 0, "weekVoiceSeconds": 0, "active": False, "level": 0, "identities": [], **extra}
