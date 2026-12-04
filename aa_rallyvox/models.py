from django.contrib.auth.models import Group
from django.db import models
from django.utils.translation import gettext_lazy as _

from allianceauth.authentication.models import State
from allianceauth.services.abstract import AbstractServiceModel

# Bot 可授予的马甲,按高低排(合并多条规则时取最高的那个)
ROLE_LADDER = ("ca", "ca2", "vip", "member")
ROLE_CHOICES = (
    ("ca", _("Channel admin (ca, needs a top-level channel)")),
    ("ca2", _("Sub-channel admin (ca2, needs a second-level channel)")),
    ("vip", _("VIP")),
    ("member", _("Member")),
)


class RallyVoxUser(AbstractServiceModel):
    """AA 账号与 RallyVox 成员的关联(激活后才有)。"""

    member_id = models.CharField(max_length=64, unique=True)
    # 激活时的主角色 ID:失权时账号可能已没有主角色,降级 / 移出仍要按它找到成员
    character_id = models.BigIntegerField()
    activated_at = models.DateTimeField(auto_now_add=True)
    # 玩家自填的外号(昵称格式里的 {alias});空串表示没填
    alias = models.CharField(_("alias"), max_length=32, blank=True, default="")

    class Meta:
        verbose_name = _("RallyVox user")
        permissions = (
            ("access_rallyvox", _("Can access the RallyVox service")),
            ("view_reports", _("Can view RallyVox voice activity and channel roll call")),
            ("view_audit", _("Can view RallyVox shared-device alerts")),
        )

    def __str__(self):
        return f"{self.user} → {self.member_id}"


class RoleMapRule(models.Model):
    """AA 组 / 状态 → RallyVox 马甲与横向权限组。命中任一 AA 组或状态即生效;多条命中时马甲取最高,权限组取并集。"""

    name = models.CharField(_("name"), max_length=100)
    aa_groups = models.ManyToManyField(Group, blank=True, verbose_name=_("AA groups"))
    aa_states = models.ManyToManyField(State, blank=True, verbose_name=_("AA states"))
    role = models.CharField(_("RallyVox role"), max_length=10, choices=ROLE_CHOICES, blank=True,
                            help_text=_("Leave empty to only grant access groups."))
    scope = models.CharField(_("channel"), max_length=64, blank=True,
                             help_text=_("Required for ca / ca2: the RallyVox channel the role manages."))
    groups = models.JSONField(_("RallyVox access groups"), default=list, blank=True)

    class Meta:
        verbose_name = _("role mapping rule")
        ordering = ("id",)

    def __str__(self):
        return self.name
