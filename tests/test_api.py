import json

import pytest
import requests

from aa_rallyvox.api import RallyVoxClient, RallyVoxError, chunks

from .conftest import API


def test_chunks_split_by_count_then_by_size():
    small = [{"externalId": str(i)} for i in range(250)]
    assert [len(batch) for batch in chunks(small)] == [100, 100, 50]
    # 每人约 5 KB(带满 20 个角色),100 人会超 256 KB,按 200 KB 再切
    big = [{"externalId": str(i), "pad": "x" * 5000} for i in range(100)]
    sizes = [len(batch) for batch in chunks(big)]
    assert sum(sizes) == 100 and len(sizes) == 3
    assert all(len(json.dumps({"members": batch})) < 200_000 for batch in chunks(big))


def test_sync_batch_sends_100_per_request_and_merges_results(http):
    def respond(request, context):
        items = request.json()["members"]
        return {"results": [{"index": i, "ok": True, "created": False, "protected": False, "member": {"id": item["externalId"]}} for i, item in enumerate(items)],
                "summary": {"total": len(items), "created": 0, "updated": 0, "unchanged": len(items), "failed": 0}}

    http.post(f"{API}/members/sync-batch", json=respond)
    payloads = [{"provider": "eve", "externalId": str(i), "role": "member"} for i in range(250)]
    results, summary = RallyVoxClient().sync_batch(payloads)
    assert [len(call.json()["members"]) for call in http.request_history] == [100, 100, 50]
    assert [item["index"] for item in results] == list(range(250))
    assert results[249]["member"]["id"] == "249"
    assert summary == {"total": 250, "created": 0, "updated": 0, "unchanged": 250, "failed": 0}
    assert http.request_history[0].headers["Authorization"] == "Bearer rvx_bot_test"


def test_errors_are_normalised(http):
    http.get(f"{API}/alts", status_code=403, json={"error": "no scope", "code": "err.botScope"})
    with pytest.raises(RallyVoxError) as caught:
        RallyVoxClient().alts()
    assert (caught.value.status, caught.value.code) == (403, "err.botScope")

    http.get(f"{API}/meta", exc=requests.ConnectionError("refused"))
    with pytest.raises(RallyVoxError) as caught:
        RallyVoxClient().meta()
    assert (caught.value.status, caught.value.code) == (0, "network")

    http.get(f"{API}/bans", status_code=502, text="Bad Gateway")
    with pytest.raises(RallyVoxError) as caught:
        RallyVoxClient().bans()
    assert (caught.value.status, caught.value.code) == (502, "http.502")


def test_delete_and_ban_requests(http):
    http.delete(f"{API}/members/m1", json={"ok": True})
    http.post(f"{API}/bans", status_code=201, json={"ban": {}, "created": True})
    api = RallyVoxClient()
    api.delete_member("m1")
    api.delete_member("m1", ban=True, reason="r" * 100)
    api.ban_character(9001, "A very long character name over 24", "spy")
    api.ban_character(9002, "长" * 140, "spy")
    plain, banned, pre, long = http.request_history
    assert plain.qs == {}
    assert banned.qs["ban"] == ["1"] and len(banned.qs["reason"][0]) == 80
    assert pre.json() == {"provider": "eve", "externalId": "9001", "name": "A very long character name over 24", "reason": "spy"}
    # 名称与 RallyVox 的昵称上限一致:超过 128 个字才截断
    assert long.json()["name"] == "长" * 128
