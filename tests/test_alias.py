"""128 字昵称与自填外号:{alias} 占位符、空外号时的分隔符清理、RallyVoxUser.alias 的迁移与读写。"""
import pytest
from django.core.management import call_command
from django.test import override_settings

from allianceauth.eveonline.models import EveCharacter
from allianceauth.services.models import NameFormatConfig

from aa_rallyvox import core
from aa_rallyvox.models import RallyVoxUser

pytestmark = pytest.mark.django_db

# 模板、有外号「老王」时的昵称、没有外号时的昵称(主角色 Alex,军团 Corp ALPHA / ALPHA)
FORMATS = [
    ("【{corp_name}】{main_name}/{alias}", "【Corp ALPHA】Alex/老王", "【Corp ALPHA】Alex"),
    ("[{corp_ticker}] {main_name} - {alias}", "[ALPHA] Alex - 老王", "[ALPHA] Alex"),
    ("{main_name} ({alias})", "Alex (老王)", "Alex"),
    ("【{alias}】{main_name}", "【老王】Alex", "Alex"),
    ("{alias}/{main_name}", "老王/Alex", "Alex"),
    ("{main_name} | {alias} | {corp_ticker}", "Alex | 老王 | ALPHA", "Alex | ALPHA"),
    ("{corp_ticker} {alias} {main_name}", "ALPHA 老王 Alex", "ALPHA Alex"),
    ("{main_name}·{alias}", "Alex·老王", "Alex"),
    # 模板里没有 {alias}:外号不影响昵称
    ("[{corp_ticker}] {main_name}", "[ALPHA] Alex", "[ALPHA] Alex"),
]


def link(user, alias=""):
    return RallyVoxUser.objects.create(user=user, member_id=f"m-{user.pk}", character_id=user.profile.main_character.character_id, alias=alias)


@pytest.mark.parametrize("template, with_alias, without", FORMATS)
def test_alias_from_local_settings_leaves_no_dangling_separator(make_user, template, with_alias, without):
    user = make_user("Alex")
    with override_settings(RALLYVOX_NICKNAME_FORMAT=template):
        # 还没激活(没有关联记录)与激活后没填外号,结果一样
        assert core.nickname(user) == without
        service_user = link(user)
        assert core.nickname(user) == without
        service_user.alias = "老王"
        service_user.save()
        assert core.nickname(user) == with_alias


@pytest.mark.parametrize("template, with_alias, without", FORMATS)
def test_alias_from_state_name_format_config(make_user, template, with_alias, without):
    """AA 后台 Admin → Services → Name formats 里按状态给 rallyvox 配的格式同样支持 {alias}(这里的占位符是 AA 自己的 character_name)。"""
    user = make_user("Alex")
    config = NameFormatConfig.objects.create(service_name="rallyvox", format=template.replace("{main_name}", "{character_name}"))
    config.states.add(user.profile.state)
    assert core.nickname(user) == without
    link(user, "老王")
    assert core.nickname(user) == with_alias
    assert core.uses_alias(user) is ("{alias}" in template)


def test_state_format_wins_over_local_settings(make_user):
    user = make_user("Alex")
    link(user, "老王")
    with override_settings(RALLYVOX_NICKNAME_FORMAT="{main_name}/{alias}"):
        assert core.uses_alias(user) and core.nickname(user) == "Alex/老王"
        config = NameFormatConfig.objects.create(service_name="rallyvox", format="<{corp_ticker}> {character_name}")
        config.states.add(user.profile.state)
        assert not core.uses_alias(user) and core.nickname(user) == "<ALPHA> Alex"
    assert not core.uses_alias(make_user("Plain"))


def test_separators_inside_names_are_kept(make_user):
    # 角色名里自带的 / 与 - 不能被当成外号的分隔符吃掉
    user = make_user("A/B - C")
    with override_settings(RALLYVOX_NICKNAME_FORMAT="{main_name}/{alias}"):
        assert core.nickname(user) == "A/B - C"
        link(user, "老王")
        assert core.nickname(user) == "A/B - C/老王"


@override_settings(RALLYVOX_NICKNAME_FORMAT="【{corp_name}】{main_name}/{alias}")
def test_nickname_keeps_128_characters_and_cuts_the_rest(make_user):
    user = make_user("Alex")
    link(user, "王" * 32)
    # 用 update() 改军团名:不触发 AA「主角色资料变更 → 同步昵称」的信号(这里只测昵称怎么拼)
    main = EveCharacter.objects.filter(pk=user.profile.main_character.pk)
    # 【 + 89 + 】 + Alex + / + 32 = 128
    main.update(corporation_name="星" * 89)
    name = core.nickname(type(user).objects.get(pk=user.pk))
    assert name == "【" + "星" * 89 + "】Alex/" + "王" * 32 and len(name) == 128
    main.update(corporation_name="星" * 200)
    cut = core.nickname(type(user).objects.get(pk=user.pk))
    assert cut == "【" + "星" * 127
    # 同步请求里带的就是这个 128 字昵称
    assert core.payload(type(user).objects.get(pk=user.pk), [])["name"] == cut


def test_clean_alias():
    assert core.clean_alias("  老王\r\n\t ") == "老王"
    assert core.clean_alias("a\x00\x07\n b") == "a b"
    assert core.clean_alias(" \n\t ") == ""
    assert core.clean_alias("王" * 40) == "王" * 32


def test_alias_field_and_migration(make_user):
    field = RallyVoxUser._meta.get_field("alias")
    assert (field.max_length, field.blank, field.default) == (32, True, "")
    user = make_user("Alex")
    RallyVoxUser.objects.create(user=user, member_id="m-1", character_id=1)
    assert RallyVoxUser.objects.get(user=user).alias == ""
    RallyVoxUser.objects.filter(user=user).update(alias="老王")
    assert RallyVoxUser.objects.get(user=user).alias == "老王"
    RallyVoxUser.objects.filter(user=user).update(alias="")
    assert RallyVoxUser.objects.get(user=user).alias == ""
    # 模型与迁移文件一致(有漏掉的迁移会以非零状态退出)
    call_command("makemigrations", "aa_rallyvox", check=True, dry_run=True, skip_checks=True, verbosity=0)
