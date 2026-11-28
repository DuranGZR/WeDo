from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest
from app.api.dependencies import get_session
from app.main import app
from app.modules.notifications import service as notifications
from app.modules.notifications.models import DevicePushToken
from app.modules.notifications.push import send_expo_push
from app.modules.notifications.schemas import DeviceTokenCreate
from app.modules.plans.models import Plan, PlanReminder
from app.modules.plans.service import process_due_reminders
from app.modules.users.models import User
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.helpers import verified_sign_up


@pytest.fixture
def db(auth_client):
    generator = app.dependency_overrides[get_session]()
    try:
        yield next(generator)
    finally:
        generator.close()


def _signup_and_headers(client: TestClient, email: str, name: str) -> dict[str, str]:
    sign_up = verified_sign_up(
        client,
        "/api/v1/auth/sign-up",
        json={
            "email": email,
            "password": "Correct-horse-battery-staple1",
            "display_name": name,
        },
    )
    assert sign_up.status_code == 201
    auth = client.post(
        "/api/v1/auth/sign-in",
        json={
            "email": email,
            "password": "Correct-horse-battery-staple1",
        },
    ).json()
    return {"Authorization": f"Bearer {auth['access_token']}"}


def test_device_registration_and_notification_endpoints(
    auth_client: TestClient,
) -> None:
    headers = _signup_and_headers(
        auth_client, "notifications@example.com", "Notifications User"
    )

    device = auth_client.post(
        "/api/v1/devices",
        headers=headers,
        json={
            "device_id": "pixel-1",
            "platform": "android",
            "push_token": "ExponentPushToken[test]",
        },
    )
    assert device.status_code == 201
    assert device.json()["platform"] == "android"

    unread = auth_client.get("/api/v1/notifications/unread-count", headers=headers)
    assert unread.status_code == 200
    assert unread.json() == {"count": 0}

    disabled = auth_client.delete("/api/v1/devices/pixel-1", headers=headers)
    assert disabled.status_code == 204


def test_all_12_notification_events_and_rich_push_payloads(
    auth_client: TestClient, db, monkeypatch
) -> None:
    owner_h = _signup_and_headers(auth_client, "ipek-notify@example.com", "İpek")
    partner_h = _signup_and_headers(auth_client, "can-notify@example.com", "Can")

    owner = db.scalar(select(User).where(User.email == "ipek-notify@example.com"))
    partner = db.scalar(select(User).where(User.email == "can-notify@example.com"))

    notifications.register_device(
        db,
        owner.id,
        DeviceTokenCreate(
            device_id="ipek-ios",
            platform="ios",
            language="tr",
            push_token="ExponentPushToken[ipek-ios]",
        ),
    )
    notifications.register_device(
        db,
        partner.id,
        DeviceTokenCreate(
            device_id="can-ios",
            platform="ios",
            language="tr",
            push_token="ExponentPushToken[can-ios]",
        ),
    )

    captured_batches: list[list[dict]] = []

    def fake_push(messages, invalid_tokens=None):
        batch = list(messages)
        if batch:
            captured_batches.append(batch)
        return True

    monkeypatch.setattr(notifications, "send_expo_push", fake_push)

    space = auth_client.post(
        "/api/v1/spaces",
        headers=owner_h,
        json={"name": "Bizim Alan", "type": "couple"},
    ).json()

    invite = auth_client.post(
        f"/api/v1/spaces/{space['id']}/invitations",
        headers=owner_h,
        json={"max_uses": 1},
    ).json()
    assert (
        auth_client.post(
            f"/api/v1/invitations/token/{invite['token']}/accept", headers=partner_h
        ).status_code
        == 200
    )

    lst1 = auth_client.post(
        f"/api/v1/spaces/{space['id']}/lists",
        headers=owner_h,
        json={"name": "Mekanlar"},
    ).json()
    lst2 = auth_client.post(
        f"/api/v1/spaces/{space['id']}/lists",
        headers=owner_h,
        json={"name": "Favoriler"},
    ).json()

    item = auth_client.post(
        "/api/v1/items",
        headers=owner_h,
        json={
            "space_id": space["id"],
            "list_id": lst1["id"],
            "original_url": "https://example.com/moda-kahve",
            "title": "Moda Kahve",
        },
    ).json()

    assert (
        auth_client.post(
            f"/api/v1/items/{item['id']}/comments",
            headers=owner_h,
            json={"body": "Cumartesi akşamı gidelim mi?"},
        ).status_code
        == 201
    )
    assert (
        auth_client.post(
            f"/api/v1/items/{item['id']}/move",
            headers=owner_h,
            json={"list_id": lst2["id"]},
        ).status_code
        == 200
    )
    assert (
        auth_client.post(
            f"/api/v1/items/{item['id']}/complete", headers=owner_h
        ).status_code
        == 200
    )

    scheduled = (datetime.now(UTC) + timedelta(minutes=15)).isoformat()
    plan = auth_client.post(
        "/api/v1/plans",
        headers=owner_h,
        json={
            "space_id": space["id"],
            "item_id": item["id"],
            "scheduled_at": scheduled,
            "timezone": "Europe/Istanbul",
            "reminder_minutes_before": 15,
        },
    ).json()

    rescheduled = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (
        auth_client.patch(
            f"/api/v1/plans/{plan['id']}",
            headers=owner_h,
            json={"scheduled_at": rescheduled, "reminder_minutes_before": 60},
        ).status_code
        == 200
    )

    plan_uuid = UUID(plan["id"])
    due = db.scalar(select(PlanReminder).where(PlanReminder.plan_id == plan_uuid))
    due.reminder_at = datetime.now(UTC) - timedelta(minutes=1)
    plan_row = db.scalar(select(Plan).where(Plan.id == plan_uuid))
    assert plan_row is not None
    db.commit()

    assert process_due_reminders(db) == 1
    assert notifications.dispatch_pending_pushes(db) >= 1

    assert (
        auth_client.post(
            f"/api/v1/plans/{plan['id']}/cancel", headers=owner_h
        ).status_code
        == 200
    )
    plan2 = auth_client.post(
        "/api/v1/plans",
        headers=owner_h,
        json={
            "space_id": space["id"],
            "item_id": item["id"],
            "scheduled_at": rescheduled,
        },
    ).json()
    assert (
        auth_client.post(
            f"/api/v1/plans/{plan2['id']}/complete", headers=owner_h
        ).status_code
        == 200
    )
    assert (
        auth_client.post(
            f"/api/v1/spaces/{space['id']}/leave", headers=partner_h
        ).status_code
        == 204
    )

    sent = [p for batch in captured_batches for p in batch]
    by_type = {p["data"]["type"]: p for p in sent}

    for expected_type in (
        "invitation_accepted",
        "list_created",
        "item_created",
        "comment_created",
        "item_moved",
        "item_completed",
        "plan_scheduled",
        "plan_updated",
        "plan_reminder",
        "plan_cancelled",
        "plan_completed",
        "space_member_left",
    ):
        assert expected_type in by_type

    comment_push = by_type["comment_created"]
    assert comment_push["sound"] == "wedo_chime.wav"
    assert comment_push["channelId"] == "wedo-chat"
    assert comment_push["threadId"] == f"item:{item['id']}"
    assert comment_push["data"]["focus"] == "comments"
    assert "İpek · Moda Kahve" == comment_push["title"]
    assert "Cumartesi akşamı gidelim mi?" in comment_push["body"]
    assert comment_push["badge"] >= 1

    reminder_pushes = [p for p in sent if p["data"]["type"] == "plan_reminder"]
    assert {p["to"] for p in reminder_pushes} == {
        "ExponentPushToken[ipek-ios]",
        "ExponentPushToken[can-ios]",
    }
    assert reminder_pushes[0]["sound"] == "wedo_plan.wav"
    assert reminder_pushes[0]["channelId"] == "wedo-reminders"
    assert reminder_pushes[0]["interruptionLevel"] == "time-sensitive"

    list_push = by_type["list_created"]
    assert list_push["data"]["list_id"] in {lst1["id"], lst2["id"]}


def test_send_expo_push_chunks_and_deactivates_dead_tokens(
    auth_client: TestClient, db, monkeypatch
) -> None:
    _signup_and_headers(auth_client, "dead-token@example.com", "Test")
    user = db.scalar(select(User).where(User.email == "dead-token@example.com"))
    notifications.register_device(
        db,
        user.id,
        DeviceTokenCreate(
            device_id="old-iphone",
            platform="ios",
            language="tr",
            push_token="ExponentPushToken[dead]",
        ),
    )
    row = notifications.create_notification(
        db,
        user_id=user.id,
        notification_type="comment_created",
        title="Title",
        body="Body",
    )
    assert row is not None
    db.commit()

    def fake_httpx_post(url, json, timeout):
        resp = Mock()
        resp.raise_for_status = Mock()
        resp.json.return_value = {
            "data": [{"status": "error", "details": {"error": "DeviceNotRegistered"}}]
        }
        return resp

    monkeypatch.setattr("app.modules.notifications.push.httpx.post", fake_httpx_post)

    invalid: list[str] = []
    assert send_expo_push([{"to": "ExponentPushToken[dead]"}], invalid) is True
    assert invalid == ["ExponentPushToken[dead]"]

    assert notifications.dispatch_pending_pushes(db) == 1
    token = db.scalar(
        select(DevicePushToken).where(
            DevicePushToken.push_token == "ExponentPushToken[dead]"
        )
    )
    assert token is not None and token.is_active is False
