from __future__ import annotations


def _create_account(client):
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-leads"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-leads-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()
    return account


def test_leads_list_supports_intent_filter(client) -> None:
    account = _create_account(client)
    client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "客户甲",
            "message_content": "多少钱",
            "intent_level": "high",
        },
    )
    client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "客户乙",
            "message_content": "想了解一下",
            "intent_level": "medium",
        },
    )

    response = client.get("/api/v1/leads?intent_level=high")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["lead_nickname"] == "客户甲"


def test_leads_latest_only_returns_new_high_intent_rows(client) -> None:
    account = _create_account(client)
    first = client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "客户甲",
            "message_content": "多少钱",
            "intent_level": "high",
        },
    ).json()
    client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "客户乙",
            "message_content": "想了解一下",
            "intent_level": "medium",
        },
    )
    second = client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "客户丙",
            "message_content": "怎么卖",
            "intent_level": "high",
        },
    ).json()

    response = client.get(f"/api/v1/leads/latest?after_id={first['id']}")

    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload] == [second["id"]]
