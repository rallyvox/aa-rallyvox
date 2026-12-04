import csv
import io
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _

from . import core
from .api import RallyVoxClient, RallyVoxError
from .models import RallyVoxUser
from .tasks import ACCESS_PERM, activate as activate_user, sync_user

ERRORS = {
    "err.botProtectedRole": _("You are an owner or admin in RallyVox. Sign in there with your username and password."),
    "err.botCrossGuild": _("Your RallyVox account also belongs to other communities. Sign in there with your username and password."),
    "err.banned": _("You are banned from this RallyVox community."),
    "err.memberLimit": _("The RallyVox community is full."),
    "err.eveBoundOther": _("One of your characters is already linked to another RallyVox account. Ask an admin for help."),
    "aa.linkedElsewhere": _("This RallyVox account is already linked to another Alliance Auth account. Ask an admin for help."),
    "network": _("RallyVox is unreachable right now. Try again later."),
}


def error_text(error):
    return ERRORS.get(error.code) or _("RallyVox error: %(message)s") % {"message": error.message}


def hours(seconds):
    return f"{seconds / 3600:.1f}"


@login_required
@permission_required(ACCESS_PERM)
def activate(request):
    """同步建号后直接跳到 RallyVox 的一次性确认页(15 分钟内有效、只能用一次)。"""
    try:
        return redirect(activate_user(request.user))
    except RallyVoxError as error:
        messages.error(request, error_text(error))
        return redirect("services:services")


@login_required
@permission_required(ACCESS_PERM)
def deactivate(request):
    from .auth_hooks import RallyVoxService
    if RallyVoxService().delete_user(request.user):
        messages.success(request, _("Deactivated RallyVox account."))
    else:
        messages.error(request, _("An error occurred while processing your RallyVox account."))
    return redirect("services:services")


@login_required
@permission_required(ACCESS_PERM)
def alias(request):
    """自填外号(昵称格式里的 {alias}):保存后当场同步,语音昵称立即更新;留空保存即移除外号。"""
    service_user = RallyVoxUser.objects.filter(user=request.user).first()
    if service_user is None:
        messages.warning(request, _("Activate your RallyVox account before setting an alias."))
        return redirect("services:services")
    if request.method != "POST":
        return render(request, "aa_rallyvox/alias.html", {"alias": service_user.alias, "nickname": core.nickname(request.user), "limit": core.ALIAS_LIMIT})
    service_user.alias = core.clean_alias(request.POST.get("alias", ""))
    service_user.save(update_fields=["alias"])
    try:
        sync_user(request.user)
    except RallyVoxError as error:
        # 外号已存下,下一次同步(改组、全团定时同步)会带上
        messages.error(request, _("Your alias was saved, but RallyVox could not be updated right now. It will be applied on the next sync. (%(error)s)") % {"error": error_text(error)})
    else:
        messages.success(request, _("Alias saved. Your RallyVox nickname has been updated."))
    return redirect("services:services")


def linked_mains():
    """RallyVox 成员 id → 关联的 AA 主角色名(报表里标出是谁)。"""
    return {item.member_id: item.user.profile.main_character.character_name if item.user.profile.main_character else item.user.username
            for item in RallyVoxUser.objects.select_related("user__profile__main_character")}


@login_required
@permission_required("aa_rallyvox.view_reports")
def activity(request):
    """语音活跃度:累计 / 近 7 天时长与活跃状态;?inactive=1 只看近 7 天未达标的。"""
    inactive = request.GET.get("inactive") == "1"
    try:
        api = RallyVoxClient()
        members = api.members()
        rooms = {room["id"]: room["name"] for room in api.meta()["rooms"]}
    except RallyVoxError as error:
        return render(request, "aa_rallyvox/activity.html", {"error": error_text(error), "tab": "activity"})
    mains = linked_mains()
    rows = [{**member, "room_name": rooms.get(member["room"], ""), "aa_main": mains.get(member["id"], ""),
             "total_hours": hours(member["voiceSeconds"]), "week_hours": hours(member["weekVoiceSeconds"])}
            for member in members if not (inactive and member["active"])]
    rows.sort(key=lambda row: (-row["weekVoiceSeconds"], row["name"].lower()))
    return render(request, "aa_rallyvox/activity.html", {"rows": rows, "inactive": inactive, "tab": "activity"})


def csv_cell(value):
    """防表格软件把 = + - @ 开头的单元格当公式执行。"""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@login_required
@permission_required("aa_rallyvox.view_reports")
def roster(request):
    """作战频道实时花名册(记语音 PAP);?format=csv 导出。"""
    room = request.GET.get("room", "")
    try:
        api = RallyVoxClient()
        rooms = api.meta()["rooms"]
        members = api.members(room=room) if room else []
    except RallyVoxError as error:
        return render(request, "aa_rallyvox/roster.html", {"error": error_text(error), "tab": "roster"})
    rows = []
    for member in members:
        main = next((item for item in member["identities"] if item["main"]), None)
        rows.append({"name": member["name"], "role": member["role"], "character": main["name"] if main else "",
                     "ticker": main["corpTicker"] if main else "", "character_id": main["id"] if main else ""})
    if request.GET.get("format") == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["name", "character", "character_id", "corp_ticker", "role"])
        writer.writerows([csv_cell(row[key]) for key in ("name", "character", "character_id", "ticker", "role")] for row in rows)
        # 带 BOM,Excel 直接打开不乱码
        response = HttpResponse("\ufeff" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
        # room 来自查询参数,只留安全字符,免得引号等字符破坏响应头
        safe = re.sub(r"[^a-zA-Z0-9_-]", "", room) or "room"
        response["Content-Disposition"] = f'attachment; filename="rallyvox-roster-{safe}.csv"'
        return response
    return render(request, "aa_rallyvox/roster.html", {"rooms": rooms, "room": room, "rows": rows, "tab": "roster"})


@login_required
@permission_required("aa_rallyvox.view_audit")
def alts(request):
    """同设备多号分组(反 007 提示);令牌没有 audit:read 时只显示开通说明。"""
    try:
        groups = RallyVoxClient().alts()
    except RallyVoxError as error:
        if error.code == "err.botScope":
            return render(request, "aa_rallyvox/alts.html", {"missing_scope": True, "tab": "alts"})
        return render(request, "aa_rallyvox/alts.html", {"error": error_text(error), "tab": "alts"})
    mains = linked_mains()
    groups = [[{**member, "aa_main": mains.get(member["id"], "")} for member in group] for group in groups]
    return render(request, "aa_rallyvox/alts.html", {"groups": groups, "tab": "alts"})
