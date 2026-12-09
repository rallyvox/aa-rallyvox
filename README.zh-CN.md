**[English](README.md)**

# RallyVox Alliance Auth 插件

把 [RallyVox](https://rallyvox.app) 语音接入 [Alliance Auth](https://gitlab.com/allianceauth/allianceauth) 4.x / 5.x 的服务插件。全程只走 HTTPS 调 RallyVox 的 REST 接口(不需要 ZeroC Ice,也不需要额外的守护进程),不影响站点上的其他服务,可以先给一个小队开通,再逐步扩大范围。

- **一键进语音**:成员在「Services」页点「Activate」直接进语音,不用设密码,不用装客户端。
- **马甲与权限组映射**:AA 的组与状态映射成 RallyVox 的马甲和横向权限组,一人命中多条规则时权限组全部叠加。
- **主号 + 小号**:同步账号下全部已认证角色(主号在前,最多 20 个),点名与拉黑对小号同样生效。
- **分批同步**:全团同步每 100 人一个请求,远低于接口限流。
- **秒踢与黑名单**:失去权限的成员按配置踢出、降为游客或拉黑;[allianceauth-blacklist](https://github.com/Solar-Helix-Independent-Transport/allianceauth-blacklist) 里的角色一律拉黑,定时同步也拉不回来。
- **总监报表**:语音活跃度、作战频道点名(PAP)与 CSV 导出、同设备多号提示。

## 当前状态:Beta

aa-rallyvox 处于 Beta 阶段,社区试用中。已经测试过的:

- Alliance Auth 4.11 与 5.7 上的单元测试(激活、分批同步、马甲与权限组映射、踢出 / 降级 / 拉黑、黑名单、报表、后台表单、20% 移出熔断与失效频道 / 权限组映射自动过滤);
- 两个 AA 版本分别对真实 RallyVox v0.7.0 与 v0.8.x 服务端的端到端联调:激活与登录、频道点名、分批同步、踢出、黑名单拉黑与预拉黑、受保护身份、128 字昵称与 `{alias}` 外号。

还没有完整测试的:在正式运行的 Alliance Auth 站点上安装(含 Docker 部署)、真实负载下的定时同步、各个 AA 主题下的页面显示。遇到问题请[提交 Issue](https://github.com/rallyvox/aa-rallyvox/issues),附上 Alliance Auth 版本和 `extensions` 日志里的报错,我们会优先修复。

**招募首个实站试用。** 单元测试与服务端联调已经齐备,还缺一个真实运行的 Alliance Auth 站点。如果你在维护 AA 站点并愿意试用,请[开 Issue](https://github.com/rallyvox/aa-rallyvox/issues) 联系:作者一对一协助配置,发现的问题优先修复。实站验证通过后再上架 PyPI。

## 环境要求

| | 版本 |
| --- | --- |
| Alliance Auth | 4.x 或 5.x(在 4.11.0 与 5.7.0 上测试) |
| Python | 3.10 及以上(Alliance Auth 5 本身要求 3.12 及以上) |
| RallyVox | 0.7.0 及以上 |
| allianceauth-blacklist(可选) | AA 4 用 0.1.x,AA 5 用 0.2.x |

RallyVox 一侧:基础同步 0.5.4 起即可用,128 字昵称与 `{alias}` 外号需要 0.6.1 及以上,完整的外部接管保护(锁定外部身份与昵称、孤儿账号自动接回)需要 0.7.0 及以上。

## 1. 在 RallyVox 创建外部接口令牌

用频道所有者或站长身份登录 RallyVox,打开 **社区设置 → 外部对接与推送 → 外部接口令牌**,创建令牌并勾选:

| 权限范围 | 用途 |
| --- | --- |
| `members:read` | 报表、点名、后台选项 |
| `members:write` | 建号、更新、踢出、拉黑成员,签发登录链接 |
| `audit:read` | 同设备多号页(可选) |

令牌只显示一次。在 RallyVox 里是频道所有者、总管理或全频道管理员(OW / VP / MA)的成员受保护:插件不会改他们的身份、也不会移出他们,他们用自己的账号密码登录 RallyVox。

## 2. 安装

Beta 期间安装包还没上架 PyPI,请直接从 GitHub 安装:

```bash
pip install git+https://github.com/rallyvox/aa-rallyvox.git
```

上架 PyPI 后也可以直接 `pip install aa-rallyvox`。

在 `myauth/settings/local.py` 里加上应用与配置:

```python
INSTALLED_APPS += ["aa_rallyvox"]

RALLYVOX_BASE_URL = "https://voice.example.com"
RALLYVOX_BOT_TOKEN = "rvx_bot_..."
```

然后执行迁移、收集静态文件并重启 Auth:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Docker 部署:把 `git+https://github.com/rallyvox/aa-rallyvox.git`(上架后改为 `aa-rallyvox`)加进 `conf/requirements.txt`,重新构建并重启,再在 Auth 容器里执行上面两条命令。

## 3. 配置

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `RALLYVOX_BASE_URL` | – | RallyVox 社区地址 |
| `RALLYVOX_BOT_TOKEN` | – | 第 1 步创建的令牌 |
| `RALLYVOX_NICKNAME_FORMAT` | `[{corp_ticker}] {main_name}` | 还可用 `{corp_name}`、`{alliance_ticker}`、`{alliance_name}`、`{alliance_or_corp_ticker}`、`{username}`、`{alias}`;RallyVox 会截到 128 个字符。典型写法 `【{corp_name}】{main_name}/{alias}`:生效的格式里用了 `{alias}` 后,已激活成员的 RallyVox 服务卡片上会多出 **Set alias** 按钮(选填,最长 32 个字),保存后语音昵称立即更新;没填外号的人,外号连同旁边的分隔符一起省略。**Admin → Services → Name formats** 里给服务 `rallyvox` 按状态配的格式优先 |
| `RALLYVOX_ROLE_MAP` | `[]` | 写在配置文件里的静态映射规则,见下文 |
| `RALLYVOX_KICK_ON_REVOKE` | `kick` | 成员失去权限时:`kick`(踢出)、`demote_guest`(留作游客并清空权限组)或 `ban`(踢出并拉黑) |
| `RALLYVOX_REMOVAL_GUARD` | `20` | 全团同步的移出熔断百分比(0–100 的整数)。一轮里要失去权限的人超过已关联成员的这个比例(且多于 5 人)时,多半是 ESI 故障或权限被误改:这一轮不降级、不踢出、不拉黑任何人,并记一条错误日志;其余成员照常同步。只按已关联 Alliance Auth 的成员计算。设 `0` 关闭 |

### 权限

| 权限 | 作用 |
| --- | --- |
| `aa_rallyvox.access_rallyvox` | 在 Services 页看到并使用 RallyVox。授给能用语音的状态或组 |
| `aa_rallyvox.view_reports` | 「RallyVox Reports」菜单:语音活跃度与频道点名 |
| `aa_rallyvox.view_audit` | 报表里的「同设备多号」标签 |

### 映射马甲与权限组

在 **Admin → RallyVox → Role mapping rules** 里建规则。权限组复选框和频道下拉都实时取自 RallyVox,改完下一次同步就生效,不用重启。成员属于规则里**任一** AA 组或状态即命中:

- **马甲**:`member`、`vip`、`ca`(顶级频道管理员)或 `ca2`(二级频道管理员)。命中多条时取最高:`ca` > `ca2` > `vip` > `member`;有服务权限但没有命中带马甲的规则时为 `member`。
- **权限组**:所有命中规则的权限组取并集。

同样的规则也可以写在 `local.py` 里,两边合并生效。AA 的组与状态按名称匹配,权限组与频道用 RallyVox 的 id(见 `GET /api/v1/meta`):

```python
RALLYVOX_ROLE_MAP = [
    {"aa_states": ["Member"], "role": "member"},
    {"aa_groups": ["Directors"], "role": "vip"},
    {"aa_groups": ["Super Pilots"], "groups": ["<权限组 id>"]},
    {"aa_groups": ["Fleet Commanders"], "role": "ca", "scope": "<顶级频道 id>"},
]
```

每次同步前,插件会对照当前频道核对 `ca` 与 `ca2` 规则:频道已删除,或 `ca` 规则指向了二级频道(`ca2` 规则指向了顶级频道)时,这条规则不给马甲、权限组照给,并记一条警告——成员取其余命中规则的马甲(都没有时为 `member`),整条同步不再被拒绝。规则里的权限组 id 同样核对:已在 RallyVox 删除的组跳过并记警告,其余组与马甲照常同步。请改正或删掉这条规则。

### 定时全团同步

成员的组或状态变化时会立即同步本人。另在 `local.py` 里加一条定时全团同步兜底:

```python
CELERYBEAT_SCHEDULE["aa_rallyvox_update_all_groups"] = {
    "task": "aa_rallyvox.update_all_groups",
    "schedule": crontab(minute="15"),
}
```

每轮 100 人一个请求。失去权限的成员在同一个请求里先降为游客;`kick` / `ban` 模式下每轮再最多移出 40 人,其余留到下一轮。同时失去权限的人超过 `RALLYVOX_REMOVAL_GUARD` 允许的比例时,这一轮对他们原样不动(见上方配置项)。单个成员的组或状态变化触发的即时处置不受熔断限制。

### 黑名单

装了 [allianceauth-blacklist](https://github.com/Solar-Helix-Independent-Transport/allianceauth-blacklist) 时,主号、任一小号、所在军团或联盟被拉黑的成员失去权限时一律**拉黑**而不是踢出,不受 `RALLYVOX_KICK_ON_REVOKE` 影响;被拉黑的角色同步不回来。

还没进过语音的黑名单角色,可以执行一次预拉黑(新增黑名单后再执行):

```bash
python manage.py rallyvox_preban_blacklist --dry-run
python manage.py rallyvox_preban_blacklist
```

只能预拉黑角色条目;军团、联盟条目在 AA 收回该成员权限时生效。

## 总监报表

「RallyVox Reports」菜单有三个标签:

- **语音活跃度**:近 7 天与累计语音小时数、是否活跃(7 天满 3 小时)、当前所在频道、关联的 AA 主号,可只看不活跃的人。
- **频道点名**:此刻在某个频道里的人(记 PAP),可导出 CSV。
- **同设备多号**:用过同一台设备的 RallyVox 成员,不显示设备指纹。令牌需要 `audit:read`。

## 逐步启用

本插件是独立的服务,不改动站点上的任何其他服务。建议的低风险步骤:

1. **装好并连通**,其他一切照旧。
2. **小范围试用**:设 `RALLYVOX_KICK_ON_REVOKE = "demote_guest"`,把 `access_rallyvox` 授给一个小队,用一周。
3. **扩大范围**:授给 Member 状态,给受限频道配权限组,用 RallyVox 点名打几次作战。
4. **正式执行**:公布日期,把处置方式改成 `kick`(或 `ban`)。

## 常见问题

| 现象 | 原因 |
| --- | --- |
| *RallyVox is unreachable* | `RALLYVOX_BASE_URL` 写错,或服务器访问不到 |
| *RallyVox error: …* 带 `err.botToken` / `err.botScope` | 令牌已吊销或缺权限范围。重新创建一枚(创建后不能改范围) |
| 成员看到 *owner or admin* 提示 | 他在 RallyVox 是受保护身份,直接登录 RallyVox |
| 成员看到 *other communities* 提示 | 他的 RallyVox 账号还加入了同一服务器上的其他社区,接口不能为其签发登录链接,用自己的账号密码登录 |
| 后台权限组复选框是空的 | 后台读不到 `/api/v1/meta`,错误原因显示在该字段下方 |
| 日志出现 *RallyVox removal guard: … would lose access in this run* | 同时失去权限的人太多。先查 ESI 与权限设置;确属有意调整,就调高或关闭 `RALLYVOX_REMOVAL_GUARD`,等下一轮全团同步 |
| 日志出现 *RallyVox role mapping ca → … no longer matches a channel* | 这条规则对应的频道已删除或层级不符,改正或删掉规则 |
| 日志出现 *RallyVox role mapping refers to access group …, which no longer exists* | 这个权限组已在 RallyVox 里删除,从规则里去掉它 |

错误写入 Alliance Auth 的 `extensions` 日志。

## 开发

```bash
pip install -e ".[test]"
pytest
```

测试直接使用 Alliance Auth 的项目设置、内存 SQLite、`fakeredis`,RallyVox 接口用 `requests-mock` 模拟。

## 许可证

GPL-2.0-or-later,见 [LICENSE](LICENSE)。
