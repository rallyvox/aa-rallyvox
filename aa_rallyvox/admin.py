from django import forms
from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from . import core, tasks
from .api import RallyVoxClient, RallyVoxError
from .models import RallyVoxUser, RoleMapRule


class RoleMapRuleForm(forms.ModelForm):
    """权限组与管辖频道从 RallyVox 的 /meta 现取成多选 / 下拉,改映射不用改 local.py、不用重启。"""

    groups = forms.MultipleChoiceField(label=_("RallyVox access groups"), required=False, widget=forms.CheckboxSelectMultiple)
    scope = forms.ChoiceField(label=_("Channel"), required=False, help_text=_("Required for ca (top-level channel) and ca2 (second-level channel)."))

    class Meta:
        model = RoleMapRule
        fields = ("name", "aa_groups", "aa_states", "role", "scope", "groups")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            meta = RallyVoxClient().meta()
        except RallyVoxError as error:
            meta = {"groups": [], "rooms": []}
            self.fields["groups"].help_text = _("Could not load groups from RallyVox: %(error)s") % {"error": error.message}
        self.rooms = {room["id"]: room for room in meta["rooms"]}
        # 已保存但服务端已删掉的组 / 频道仍列出来(标「已不存在」),免得保存时被悄悄丢掉
        saved_groups = self.instance.groups if self.instance.pk else []
        known = {group["id"]: group["name"] for group in meta["groups"]}
        self.fields["groups"].choices = list(known.items()) + [(gid, _("%(id)s (missing)") % {"id": gid}) for gid in saved_groups if gid not in known]
        rooms = [(room["id"], f"{room['num']} · {'— ' if room['parent'] else ''}{room['name']}") for room in meta["rooms"]]
        saved_scope = self.instance.scope
        missing = [(saved_scope, _("%(id)s (missing)") % {"id": saved_scope})] if saved_scope and saved_scope not in self.rooms else []
        self.fields["scope"].choices = [("", "—")] + rooms + missing

    def clean(self):
        data = super().clean()
        role, scope = data.get("role"), data.get("scope")
        if role not in ("ca", "ca2"):
            data["scope"] = ""
        elif not scope:
            self.add_error("scope", _("Choose the channel this role manages."))
        elif scope in self.rooms and (role == "ca") != (self.rooms[scope]["parent"] is None):
            self.add_error("scope", _("ca needs a top-level channel; ca2 needs a second-level channel."))
        return data


@admin.register(RoleMapRule)
class RoleMapRuleAdmin(admin.ModelAdmin):
    form = RoleMapRuleForm
    list_display = ("name", "role", "scope", "group_count")
    filter_horizontal = ("aa_groups", "aa_states")

    @admin.display(description=_("Access groups"))
    def group_count(self, rule):
        return len(rule.groups)


@admin.register(RallyVoxUser)
class RallyVoxUserAdmin(admin.ModelAdmin):
    list_display = ("user", "alias", "member_id", "character_id", "activated_at")
    search_fields = ("user__username", "alias", "member_id", "character_id")
    readonly_fields = ("user", "member_id", "character_id", "activated_at")

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        """管理员在这里改了某人的外号:排一次单人同步,语音昵称随即更新。"""
        obj.alias = core.clean_alias(obj.alias)
        super().save_model(request, obj, form, change)
        tasks.update_user.delay(obj.user.pk)
