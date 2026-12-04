from django.template.loader import render_to_string
from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.menu.hooks import MenuItemHook
from allianceauth.notifications import notify
from allianceauth.services.hooks import ServicesHook, get_extension_logger

from . import app_settings, core, tasks
from .api import RallyVoxError
from .models import RallyVoxUser
from .urls import urlpatterns

logger = get_extension_logger(__name__)


class RallyVoxService(ServicesHook):
    def __init__(self):
        ServicesHook.__init__(self)
        self.name = "rallyvox"
        self.urlpatterns = urlpatterns
        self.access_perm = tasks.ACCESS_PERM
        self.service_ctrl_template = "aa_rallyvox/service_ctrl.html"
        self.name_format = app_settings.nickname_format()

    @property
    def title(self):
        return "RallyVox"

    @staticmethod
    def has_account(user):
        return RallyVoxUser.objects.filter(user=user).exists()

    def service_active_for_user(self, user):
        return user.has_perm(self.access_perm)

    def delete_user(self, user, notify_user=False):
        """退团、失去 State 或权限、账号停用 / 删除时由 AA 调用:按 RALLYVOX_KICK_ON_REVOKE 处置(命中 AA 黑名单一律拉黑)。
        当场执行而不排队:账号被删除时关联记录随之级联删除,排队就找不到 RallyVox 成员了。"""
        service_user = RallyVoxUser.objects.filter(user=user).first()
        if service_user is None:
            return False
        try:
            tasks.revoke(service_user)
        except RallyVoxError:
            logger.exception("Failed to revoke RallyVox access for %s", user)
            return False
        if notify_user:
            notify(user, "RallyVox Account Disabled", level="danger")
        return True

    def validate_user(self, user):
        if self.has_account(user) and not self.service_active_for_user(user):
            self.delete_user(user, notify_user=True)

    def update_groups(self, user):
        if self.has_account(user):
            tasks.update_user.delay(user.pk)

    def sync_nickname(self, user):
        self.update_groups(user)

    def update_all_groups(self):
        tasks.update_all_groups.delay()

    def render_services_ctrl(self, request):
        urls = self.Urls()
        urls.auth_activate = "aa_rallyvox:activate"
        urls.auth_deactivate = "aa_rallyvox:deactivate"
        active = self.has_account(request.user)
        # 昵称格式里用了 {alias} 的已激活账号,卡片上多一个「Set alias」按钮
        alias_enabled = active and core.uses_alias(request.user)
        if alias_enabled:
            urls.auth_alias = "aa_rallyvox:alias"
        return render_to_string(self.service_ctrl_template, {
            "service_name": self.title,
            "urls": urls,
            "service_url": app_settings.base_url(),
            # 已激活时显示当前生效的语音昵称
            "username": core.nickname(request.user) if active else "",
            "alias_enabled": alias_enabled,
        }, request=request)


class ReportsMenuItem(MenuItemHook):
    """语音报表入口:只给有 view_reports 权限的人显示(报表页里的「同设备多号」标签另需 view_audit)。"""

    def __init__(self):
        MenuItemHook.__init__(self, text=_("RallyVox Reports"), classes="fa-solid fa-headset", url_name="aa_rallyvox:activity",
                              navactive=["aa_rallyvox:activity", "aa_rallyvox:roster", "aa_rallyvox:alts"])

    def render(self, request):
        if request.user.has_perm("aa_rallyvox.view_reports"):
            return MenuItemHook.render(self, request)
        return ""


@hooks.register("services_hook")
def register_service():
    return RallyVoxService()


@hooks.register("menu_item_hook")
def register_menu():
    return ReportsMenuItem()
