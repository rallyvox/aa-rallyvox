"""插件配置(写在 AA 的 local.py)。每次调用时现读,改了配置的测试用 override_settings 即可生效。"""
from django.conf import settings

KICK_MODES = ("kick", "demote_guest", "ban")


def base_url():
    return getattr(settings, "RALLYVOX_BASE_URL", "")


def bot_token():
    return getattr(settings, "RALLYVOX_BOT_TOKEN", "")


def nickname_format():
    return getattr(settings, "RALLYVOX_NICKNAME_FORMAT", "[{corp_ticker}] {main_name}")


def role_map():
    """local.py 里的静态映射规则;Django Admin 里的规则在 models.RoleMapRule,两者合并生效。"""
    return getattr(settings, "RALLYVOX_ROLE_MAP", [])


def kick_mode():
    mode = getattr(settings, "RALLYVOX_KICK_ON_REVOKE", "kick")
    if mode not in KICK_MODES:
        raise ValueError(f"RALLYVOX_KICK_ON_REVOKE must be one of {KICK_MODES}, got {mode!r}")
    return mode


def removal_guard():
    """移出熔断的百分比(0–100,默认 20;0 表示关闭),见 tasks.update_all_groups。"""
    guard = getattr(settings, "RALLYVOX_REMOVAL_GUARD", 20)
    if not isinstance(guard, int) or not 0 <= guard <= 100:
        raise ValueError(f"RALLYVOX_REMOVAL_GUARD must be an integer from 0 to 100, got {guard!r}")
    return guard
