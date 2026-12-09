**[简体中文](README.zh-CN.md)**

# RallyVox for Alliance Auth

An [Alliance Auth](https://gitlab.com/allianceauth/allianceauth) 4.x / 5.x service that plugs [RallyVox](https://rallyvox.app) voice into your auth. It talks to the RallyVox REST API over HTTPS only (no ZeroC Ice, no extra daemon) and does not touch your other services, so you can start with one squad and widen access step by step.

- **One-click voice access** – members click *Activate* on the Services page and land in voice. No password, no client to install.
- **Roles and access groups** – map AA groups and states to RallyVox roles and access groups. A member keeps every access group they match.
- **Main and alts** – every authenticated character (main first, 20 at most) is synced, so roll calls and bans work on alts too.
- **Batched sync** – the full roster is synced 100 members per request, far below the API rate limit.
- **Instant removal and blacklist** – members who lose access are kicked, demoted or banned; characters on [allianceauth-blacklist](https://github.com/Solar-Helix-Independent-Transport/allianceauth-blacklist) are banned and cannot be synced back.
- **Director reports** – voice activity, channel roll call (PAP) with CSV export, and shared-device alerts.

## Status: beta

aa-rallyvox is in beta and open to community testing. What has been tested:

- unit tests on Alliance Auth 4.11 and 5.7 (activation, batched sync, role and group mapping, kick / demote / ban, blacklist, reports, admin form, the 20 % removal guard and the automatic filtering of stale channel and access group mappings);
- end-to-end runs on both Alliance Auth versions against real RallyVox v0.7.0 and v0.8.x servers: activation and sign-in, roll call, batched sync, kick, blacklist ban and pre-ban, protected roles, 128-character nicknames and the `{alias}` alias.

Not fully tested yet: installing on a production Alliance Auth site (including Docker), the scheduled sync under real load, and the pages in every AA theme. If something does not work, please [open an issue](https://github.com/rallyvox/aa-rallyvox/issues) with your Alliance Auth version and the error from the `extensions` log. Reported problems are fixed first.

**Looking for a first live site.** Unit tests and end-to-end runs against RallyVox are in place; what is still missing is a real Alliance Auth site. If you run one and would like to try the plugin, [open an issue](https://github.com/rallyvox/aa-rallyvox/issues): the author helps you configure it one-on-one, and the problems you find are fixed first. The package goes to PyPI once it has been validated on a live site.

## Requirements

| | Version |
| --- | --- |
| Alliance Auth | 4.x or 5.x (tested on 4.11.0 and 5.7.0) |
| Python | 3.10 or newer (Alliance Auth 5 itself needs 3.12+) |
| RallyVox | 0.7.0 or newer |
| allianceauth-blacklist (optional) | 0.1.x on AA 4, 0.2.x on AA 5 |

On the RallyVox side, basic sync works from 0.5.4, 128-character nicknames and `{alias}` need 0.6.1 or newer, and the full external-management safeguards (locked external identities and nicknames, automatic re-linking of orphaned accounts) need 0.7.0 or newer.

## 1. Create a bot token in RallyVox

Sign in to RallyVox as the channel owner or the site admin, open **Community settings → Integrations → API tokens** and create a token with these scopes:

| Scope | Used for |
| --- | --- |
| `members:read` | reports, roll call, admin choices |
| `members:write` | creating, updating, kicking and banning members; sign-in links |
| `audit:read` | shared-device page (optional) |

The token is shown once. Members who are owner, head admin or admin (OW / VP / MA) in RallyVox are protected: the plugin never changes their role or removes them, and they sign in to RallyVox with their own password.

## 2. Install

During the beta the package is not on PyPI yet, so install it from GitHub:

```bash
pip install git+https://github.com/rallyvox/aa-rallyvox.git
```

Once it is published on PyPI, `pip install aa-rallyvox` works as well.

Add the app and settings to `myauth/settings/local.py`:

```python
INSTALLED_APPS += ["aa_rallyvox"]

RALLYVOX_BASE_URL = "https://voice.example.com"
RALLYVOX_BOT_TOKEN = "rvx_bot_..."
```

Then run migrations, collect static files and restart Auth:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Docker installs: add `git+https://github.com/rallyvox/aa-rallyvox.git` (later `aa-rallyvox`) to `conf/requirements.txt`, rebuild and restart the stack, then run the two commands in the Auth container.

## 3. Configure

| Setting | Default | Meaning |
| --- | --- | --- |
| `RALLYVOX_BASE_URL` | – | Address of your RallyVox community |
| `RALLYVOX_BOT_TOKEN` | – | The bot token from step 1 |
| `RALLYVOX_NICKNAME_FORMAT` | `[{corp_ticker}] {main_name}` | Also available: `{corp_name}`, `{alliance_ticker}`, `{alliance_name}`, `{alliance_or_corp_ticker}`, `{username}`, `{alias}`. RallyVox cuts names to 128 characters. A typical format is `【{corp_name}】{main_name}/{alias}`: once the format in effect uses `{alias}`, activated members get a **Set alias** button on their RallyVox service card (up to 32 characters, optional); saving it updates the voice nickname right away. When a member has no alias, the alias and the separator next to it are dropped. A per-state format under **Admin → Services → Name formats** (service `rallyvox`) takes precedence |
| `RALLYVOX_ROLE_MAP` | `[]` | Static mapping rules, see below |
| `RALLYVOX_KICK_ON_REVOKE` | `kick` | What happens when a member loses access: `kick`, `demote_guest` (stays as guest, all access groups removed) or `ban` |
| `RALLYVOX_REMOVAL_GUARD` | `20` | Removal guard for the full sync, in percent (integer 0–100). If more than this share of linked members (and more than 5 people) would lose access in one run, which usually means an ESI outage or a permission change by mistake, nobody is demoted, kicked or banned in that run and an error is logged; everyone else is still synced. Only members linked to Alliance Auth count. `0` turns it off |

### Permissions

| Permission | Grants |
| --- | --- |
| `aa_rallyvox.access_rallyvox` | The RallyVox service on the Services page. Give it to the states or groups that may use voice |
| `aa_rallyvox.view_reports` | **RallyVox Reports** menu: voice activity and channel roll call |
| `aa_rallyvox.view_audit` | Shared-device tab in the reports |

### Mapping roles and access groups

Create rules under **Admin → RallyVox → Role mapping rules**. The access group checkboxes and the channel list are loaded live from RallyVox, and changes take effect on the next sync without a restart. A rule applies when the member is in **any** of its AA groups or states:

- **Role** – `member`, `vip`, `ca` (admin of a top-level channel) or `ca2` (admin of a second-level channel). When several rules match, the highest wins: `ca` > `ca2` > `vip` > `member`. Members with access but no role rule are `member`.
- **Access groups** – merged from every matching rule.

The same rules can live in `local.py`; both sources are combined. AA groups and states are matched by name, access groups and channels by RallyVox id (`GET /api/v1/meta`):

```python
RALLYVOX_ROLE_MAP = [
    {"aa_states": ["Member"], "role": "member"},
    {"aa_groups": ["Directors"], "role": "vip"},
    {"aa_groups": ["Super Pilots"], "groups": ["<access group id>"]},
    {"aa_groups": ["Fleet Commanders"], "role": "ca", "scope": "<top-level channel id>"},
]
```

Before each sync the plugin checks `ca` and `ca2` rules against the current channels. If the channel was deleted, or a `ca` rule points at a second-level channel (or a `ca2` rule at a top-level one), that rule gives no role, its access groups still apply, and a warning is logged: the member gets their next role (or `member`) instead of the whole sync being rejected. Access group ids in the rules are checked the same way: a group deleted in RallyVox is left out (with a warning) and the other groups and roles still sync. Fix or remove the rule.

### Schedule the full sync

Group and state changes sync the affected member right away. Add a periodic full sync to `local.py` as a safety net:

```python
CELERYBEAT_SCHEDULE["aa_rallyvox_update_all_groups"] = {
    "task": "aa_rallyvox.update_all_groups",
    "schedule": crontab(minute="15"),
}
```

Each run sends 100 members per request. Members who lost access are demoted in the same request; in `kick` and `ban` mode up to 40 of them are then removed per run, the rest on the next run. When more of them than `RALLYVOX_REMOVAL_GUARD` allows lost access at once, the run leaves them all as they are (see the setting above). Removals triggered by a single member's group or state change are not subject to the guard.

### Blacklist

With [allianceauth-blacklist](https://github.com/Solar-Helix-Independent-Transport/allianceauth-blacklist) installed, a member whose main or any alt, corporation or alliance is blacklisted is **banned** instead of kicked when they lose access, whatever `RALLYVOX_KICK_ON_REVOKE` says. Banned characters cannot be synced back.

To also stop blacklisted characters that never joined voice, pre-ban them once (and after adding new entries):

```bash
python manage.py rallyvox_preban_blacklist --dry-run
python manage.py rallyvox_preban_blacklist
```

Only character entries can be pre-banned; corporation and alliance entries take effect when AA revokes the member.

## Director reports

The **RallyVox Reports** menu has three tabs:

- **Voice activity** – voice hours for the last 7 days and in total, active flag (3 hours in 7 days), current channel and the linked AA main, with an *only inactive* filter.
- **Channel roll call** – who is in a channel right now, for fleet participation (PAP), with CSV export.
- **Shared devices** – RallyVox members who used the same device. Device fingerprints are never shown. Needs a token with `audit:read`.

## Rolling out step by step

This plugin is a separate service and does not change any other service. A low-risk rollout:

1. **Install and connect.** Nothing else changes yet.
2. **Pilot group.** Set `RALLYVOX_KICK_ON_REVOKE = "demote_guest"` and give `access_rallyvox` to one squad for a week.
3. **Widen.** Give it to the Member state, add access groups for restricted channels, run a few fleets with roll call on RallyVox.
4. **Enforce.** Announce the date and change the mode to `kick` (or `ban`).

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| *RallyVox is unreachable* | `RALLYVOX_BASE_URL` is wrong, or the server cannot reach it |
| *RallyVox error: …* with `err.botToken` / `err.botScope` | The token was revoked or lacks a scope. Create a new one; scopes cannot be edited |
| A member sees the *owner or admin* message | Their RallyVox account is protected. They sign in to RallyVox directly |
| A member sees the *other communities* message | Their RallyVox account also belongs to other communities on the same server, so the API may not issue a sign-in link. They sign in with their own password |
| Access group checkboxes are empty in the admin | The admin could not load `/api/v1/meta`; the error is shown under the field |
| The log says *RallyVox removal guard: … would lose access in this run* | Too many members lost access at once. Check ESI and your permissions; if the change is intended, raise or turn off `RALLYVOX_REMOVAL_GUARD` and let the next full sync run |
| The log says *RallyVox role mapping ca → … no longer matches a channel* | The channel of that rule was deleted or is at the wrong level. Fix or remove the rule |
| The log says *RallyVox role mapping refers to access group …, which no longer exists* | That access group was deleted in RallyVox. Remove it from the rule |

Errors are written to the `extensions` log of Alliance Auth.

## Development

```bash
pip install -e ".[test]"
pytest
```

The tests run on Alliance Auth's own project settings with an in-memory SQLite database, `fakeredis` and `requests-mock` for the RallyVox API.

## License

GPL-2.0-or-later. See [LICENSE](LICENSE).
