"""把 AA 账号换算成 RallyVox 同步请求:马甲 / 权限组映射、主小号身份、昵称、黑名单判断。不发任何网络请求。"""
from string import Formatter

from django.apps import apps
from django.db.models import Q

from allianceauth.services.hooks import NameFormatter

from . import app_settings
from .models import ROLE_LADDER, RoleMapRule

MAX_IDENTITIES = 20


def rules():
    """local.py 的 RALLYVOX_ROLE_MAP 与 Django Admin 里的规则合并;AA 组与状态一律按名称匹配。"""
    static = [{
        "aa_groups": set(rule.get("aa_groups", [])),
        "aa_states": set(rule.get("aa_states", [])),
        "role": rule.get("role", ""),
        "scope": rule.get("scope", ""),
        "groups": list(rule.get("groups", [])),
    } for rule in app_settings.role_map()]
    stored = [{
        "aa_groups": {group.name for group in rule.aa_groups.all()},
        "aa_states": {state.name for state in rule.aa_states.all()},
        "role": rule.role,
        "scope": rule.scope,
        "groups": list(rule.groups),
    } for rule in RoleMapRule.objects.prefetch_related("aa_groups", "aa_states")]
    return static + stored


def resolve(all_rules, group_names, state_name):
    """命中的规则里马甲取最高(ca > ca2 > vip > member,都没给马甲时为 member),scope 取给出该马甲的第一条规则;权限组取并集并保持先后顺序。"""
    hits = [rule for rule in all_rules if rule["aa_groups"] & set(group_names) or state_name in rule["aa_states"]]
    given = [rule for rule in hits if rule["role"]]
    best = min(given, key=lambda rule: ROLE_LADDER.index(rule["role"]), default=None)
    role = best["role"] if best else "member"
    groups = list(dict.fromkeys(group for rule in hits for group in rule["groups"]))
    return role, (best["scope"] if role in ("ca", "ca2") else None), groups


def identity(character, main):
    return {
        "provider": "eve",
        "id": str(character.character_id),
        "name": character.character_name,
        "corpId": str(character.corporation_id or ""),
        "corpName": character.corporation_name or "",
        "corpTicker": character.corporation_ticker or "",
        "allianceId": str(character.alliance_id or ""),
        "allianceName": character.alliance_name or "",
        "allianceTicker": character.alliance_ticker or "",
        "main": main,
    }


def identities(user):
    """主角色在前,其余已认证角色按名称排;最多 20 个(RallyVox 的上限)。"""
    main = user.profile.main_character
    alts = sorted((ownership.character for ownership in user.character_ownerships.select_related("character")
                   if ownership.character.character_id != main.character_id), key=lambda character: character.character_name)
    return [identity(main, True)] + [identity(character, False) for character in alts[:MAX_IDENTITIES - 1]]


def nickname(user):
    """昵称模板默认 [{corp_ticker}] {main_name};AA 后台「Name Formats」里给本服务配的按状态格式优先。"""
    from .auth_hooks import RallyVoxService
    formatter = NameFormatter(RallyVoxService(), user)
    data = formatter.get_format_data()
    data["main_name"] = data["character_name"]
    return Formatter().vformat(formatter.string_formatter, args=[], kwargs=data).strip()


def payload(user, all_rules):
    """有服务权限的账号的完整同步请求(BOT-API 3.3)。"""
    role, scope, groups = resolve(all_rules, user.groups.values_list("name", flat=True), user.profile.state.name)
    body = {
        "provider": "eve",
        "externalId": str(user.profile.main_character.character_id),
        "name": nickname(user),
        "role": role,
        "groups": groups,
        "identities": identities(user),
    }
    if scope:
        body["scope"] = scope
    return body


def guest_payload(service_user):
    """失权降为游客:收回马甲与全部权限组,不动昵称与身份(按激活时记下的主角色找人,账号此时可能已没有主角色)。"""
    return {"provider": "eve", "externalId": str(service_user.character_id), "role": "guest", "groups": []}


def blacklisted(user):
    """装了 allianceauth-blacklist 时:名下任一角色本人、所在军团或联盟被拉黑即算命中(与该插件的智能过滤器同一口径)。"""
    if not apps.is_installed("blacklist"):
        return False
    from blacklist.models import EveNote
    notes = EveNote.objects.filter(blacklisted=True)
    return user.character_ownerships.filter(
        Q(character__character_id__in=notes.filter(eve_catagory="character").values("eve_id"))
        | Q(character__corporation_id__in=notes.filter(eve_catagory="corporation").values("eve_id"))
        | Q(character__alliance_id__in=notes.filter(eve_catagory="alliance").values("eve_id"))
    ).exists()
