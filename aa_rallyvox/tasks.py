"""激活、单人同步、失权处置与全团分批同步。网络失败(连不上、限流、5xx)由 Celery 重试,其余错误记日志。"""
from celery import shared_task
from django.contrib.auth.models import User

from allianceauth.services.hooks import get_extension_logger
from allianceauth.services.tasks import QueueOnce

from . import app_settings, core
from .api import RallyVoxClient, RallyVoxError
from .models import RallyVoxUser

logger = get_extension_logger(__name__)

ACCESS_PERM = "aa_rallyvox.access_rallyvox"
# 每轮全团同步最多逐个移出 40 人(DELETE 每人一次请求,令牌限 60 次 / 分钟),其余已随批降为游客,下一轮继续
KICKS_PER_RUN = 40


def has_access(user):
    return user.has_perm(ACCESS_PERM) and user.profile.main_character is not None


def retryable(error):
    return error.status == 0 or error.status == 429 or error.status >= 500


def link(user, member_id):
    """记下 AA 账号 ↔ RallyVox 成员;该成员已关联到别的 AA 账号时拒绝(多为角色转手)。"""
    if RallyVoxUser.objects.filter(member_id=member_id).exclude(user=user).exists():
        raise RallyVoxError(409, "aa.linkedElsewhere", "This RallyVox member is already linked to another Alliance Auth account.")
    RallyVoxUser.objects.update_or_create(user=user, defaults={"member_id": member_id, "character_id": user.profile.main_character.character_id})


def activate(user):
    """玩家点「激活」:带主小号同步建号 / 刷新,再换一次性登录链接(15 分钟有效)。"""
    api = RallyVoxClient()
    member = api.sync(core.payload(user, core.rules()))["member"]
    link(user, member["id"])
    return api.activate(member["id"])["url"]


def sync_user(user):
    """单人同步;已失去服务权限的按失权处置。"""
    service_user = RallyVoxUser.objects.get(user=user)
    if not has_access(user):
        return revoke(service_user)
    member = RallyVoxClient().sync(core.payload(user, core.rules()))["member"]
    if member["id"] != service_user.member_id:
        # 关掉小号同步后换了主角色,服务端会另建成员:改关联,旧成员按失权处置
        old = RallyVoxUser(user=user, member_id=service_user.member_id, character_id=service_user.character_id)
        link(user, member["id"])
        remove(old, already_demoted=False)


def remove(service_user, already_demoted):
    """按 RALLYVOX_KICK_ON_REVOKE 处置一名 RallyVox 成员;命中 AA 黑名单一律拉黑。受保护身份(OW / VP / MA)与已不存在的成员跳过。"""
    api = RallyVoxClient()
    mode = app_settings.kick_mode()
    blacklisted = core.blacklisted(service_user.user)
    try:
        if blacklisted or mode == "ban":
            api.delete_member(service_user.member_id, ban=True, reason="Alliance Auth blacklist" if blacklisted else "Alliance Auth: access revoked")
        elif mode == "kick":
            api.delete_member(service_user.member_id)
        elif not already_demoted:
            api.sync(core.guest_payload(service_user))
    except RallyVoxError as error:
        if error.code not in ("err.botProtectedRole", "err.memberMissing"):
            raise
        logger.warning("RallyVox member %s of %s skipped: %s", service_user.member_id, service_user.user, error.code)


def revoke(service_user, already_demoted=False):
    remove(service_user, already_demoted)
    service_user.delete()


@shared_task(bind=True, name="aa_rallyvox.update_user", base=QueueOnce)
def update_user(self, user_pk):
    user = User.objects.get(pk=user_pk)
    if not RallyVoxUser.objects.filter(user=user).exists():
        return
    try:
        sync_user(user)
    except RallyVoxError as error:
        if retryable(error):
            raise self.retry(countdown=60 * 5)
        logger.error("RallyVox sync failed for %s: %s", user, error)


@shared_task(name="aa_rallyvox.update_all_groups")
def update_all_groups():
    """全团同步:有权限的带完整资料、失权的降为游客,按 100 人 / 批走 sync-batch;kick / ban 模式再逐个移出失权者。"""
    linked = list(RallyVoxUser.objects.select_related("user__profile__main_character", "user__profile__state"))
    if not linked:
        return None
    active = [service_user for service_user in linked if has_access(service_user.user)]
    lost = [service_user for service_user in linked if service_user not in active]
    all_rules = core.rules()
    results, summary = RallyVoxClient().sync_batch([core.payload(item.user, all_rules) for item in active] + [core.guest_payload(item) for item in lost])
    for result in results:
        if not result["ok"]:
            logger.warning("RallyVox batch sync failed for %s: %s %s", (active + lost)[result["index"]].user, result["code"], result["error"])
    for service_user in lost[:KICKS_PER_RUN]:
        try:
            revoke(service_user, already_demoted=True)
        except RallyVoxError as error:
            if error.code != "err.botRate":
                raise
            logger.warning("RallyVox rate limit reached, %d revoked members left for the next run", len(lost) - lost.index(service_user))
            break
    return summary
