"""RallyVox 外部管理接口 /api/v1/* 的 HTTP 客户端(契约见主仓 docs/BOT-API.md,v0.5.4)。
只负责收发与把错误统一成 RallyVoxError,不含任何 Alliance Auth 业务规则。"""
import json

import requests

from . import __version__, app_settings

TIMEOUT = 15
BATCH_SIZE = 100
# sync-batch 请求体上限 256 KB(requests 按 ASCII 转义编码 JSON,体积按同样方式估算);每人带满 20 个角色约 5 KB,100 人会超,所以再按 200 KB 切(与 SeAT 插件一致)
BATCH_BYTES = 200_000


class RallyVoxError(Exception):
    """status 为 HTTP 状态码(网络错误为 0),code 为服务端错误码(如 err.botRate)。"""

    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


def chunks(items, size=BATCH_SIZE, max_bytes=BATCH_BYTES):
    """按人数与 JSON 体积切批,保持原顺序。"""
    batch, used = [], 2
    for item in items:
        cost = len(json.dumps(item)) + 1
        if batch and (len(batch) >= size or used + cost > max_bytes):
            yield batch
            batch, used = [], 2
        batch.append(item)
        used += cost
    if batch:
        yield batch


class RallyVoxClient:
    def __init__(self, base_url=None, token=None):
        self.base_url = (base_url or app_settings.base_url()).rstrip("/") + "/api/v1"
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token or app_settings.bot_token()}",
            "User-Agent": f"aa-rallyvox/{__version__}",
        })

    def request(self, method, path, body=None, params=None):
        try:
            response = self.session.request(method, self.base_url + path, json=body, params=params, timeout=TIMEOUT)
        except requests.RequestException as error:
            raise RallyVoxError(0, "network", str(error)) from error
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            raise RallyVoxError(response.status_code, data.get("code", f"http.{response.status_code}"), data.get("error", response.reason))
        return data

    def meta(self):
        return self.request("GET", "/meta")

    def members(self, **query):
        """query 可带 provider + externalId、online、room(见 BOT-API 3.2)。"""
        return self.request("GET", "/members", params=query or None)["members"]

    def find_member(self, character_id):
        found = self.members(provider="eve", externalId=str(character_id))
        return found[0] if found else None

    def sync(self, payload):
        return self.request("POST", "/members/sync", payload)

    def sync_batch(self, payloads):
        """按 100 人 / 200 KB 切批调 sync-batch;返回与输入一一对应的 results(index 已换成全局下标)与合计 summary。"""
        results, summary, offset = [], {"total": 0, "created": 0, "updated": 0, "unchanged": 0, "failed": 0}, 0
        for batch in chunks(payloads):
            data = self.request("POST", "/members/sync-batch", {"members": batch})
            results += [{**item, "index": item["index"] + offset} for item in data["results"]]
            summary = {key: summary[key] + data["summary"][key] for key in summary}
            offset += len(batch)
        return results, summary

    def activate(self, member_id):
        return self.request("POST", "/members/activate", {"memberId": member_id})

    def delete_member(self, member_id, ban=False, reason=""):
        params = {"ban": "1", "reason": reason[:80]} if ban else None
        return self.request("DELETE", f"/members/{member_id}", params=params)

    def bans(self):
        return self.request("GET", "/bans")["bans"]

    def ban_character(self, character_id, name, reason):
        return self.request("POST", "/bans", {"provider": "eve", "externalId": str(character_id), "name": name[:128], "reason": reason[:80]})

    def alts(self):
        return self.request("GET", "/alts")["groups"]
