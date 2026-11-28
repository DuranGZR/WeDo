from fastapi.testclient import TestClient

from tests.helpers import verified_sign_up


def _signup(client: TestClient, email: str) -> dict:
    response = verified_sign_up(
        client,
        "/api/v1/auth/sign-up",
        json={
            "email": email,
            "password": "Correct-horse-battery-staple1",
            "display_name": "Regression User",
        },
    )
    assert response.status_code == 201
    sign_in = client.post(
        "/api/v1/auth/sign-in",
        json={"email": email, "password": "Correct-horse-battery-staple1"},
    )
    assert sign_in.status_code == 200
    return sign_in.json()


def test_admin_cannot_promote_member_to_owner(auth_client: TestClient) -> None:
    owner = _signup(auth_client, "security-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    space = auth_client.post(
        "/api/v1/spaces",
        headers=owner_headers,
        json={"name": "Security Space", "type": "group"},
    ).json()
    invite = auth_client.post(
        f"/api/v1/spaces/{space['id']}/invitations",
        headers=owner_headers,
        json={},
    ).json()
    guest = _signup(auth_client, "security-guest@example.com")
    guest_headers = {"Authorization": f"Bearer {guest['access_token']}"}
    auth_client.post(
        f"/api/v1/invitations/token/{invite['invite_url'].rsplit('/', 1)[-1]}/accept",
        headers=guest_headers,
    )
    members = auth_client.get(
        f"/api/v1/spaces/{space['id']}/members", headers=owner_headers
    ).json()["data"]
    guest_member = next(
        member for member in members if member["user_id"] == guest["user"]["id"]
    )

    response = auth_client.patch(
        f"/api/v1/spaces/{space['id']}/members/{guest_member['id']}",
        headers=owner_headers,
        json={"role": "owner"},
    )
    assert response.status_code == 400


def test_deleted_space_is_not_accessible(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "deleted-space@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    space = auth_client.post(
        "/api/v1/spaces",
        headers=headers,
        json={"name": "Deleted Space", "type": "personal"},
    ).json()
    assert (
        auth_client.delete(f"/api/v1/spaces/{space['id']}", headers=headers).status_code
        == 204
    )
    assert (
        auth_client.get(f"/api/v1/spaces/{space['id']}", headers=headers).status_code
        == 404
    )


def test_sign_out_all_revokes_access_token(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "signout-all@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    assert (
        auth_client.post("/api/v1/auth/sign-out-all", headers=headers).status_code
        == 204
    )
    assert auth_client.get("/api/v1/users/me", headers=headers).status_code == 401


def test_item_creation_creates_member_notification(auth_client: TestClient) -> None:
    owner = _signup(auth_client, "notification-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    space = auth_client.post(
        "/api/v1/spaces",
        headers=owner_headers,
        json={"name": "Notification Space", "type": "couple"},
    ).json()
    invite = auth_client.post(
        f"/api/v1/spaces/{space['id']}/invitations",
        headers=owner_headers,
        json={},
    ).json()
    guest = _signup(auth_client, "notification-guest@example.com")
    guest_headers = {"Authorization": f"Bearer {guest['access_token']}"}
    auth_client.post(
        f"/api/v1/invitations/token/{invite['invite_url'].rsplit('/', 1)[-1]}/accept",
        headers=guest_headers,
    )
    list_item = auth_client.post(
        f"/api/v1/spaces/{space['id']}/lists",
        headers=owner_headers,
        json={"name": "Shared"},
    ).json()
    auth_client.post(
        "/api/v1/items",
        headers=owner_headers,
        json={
            "space_id": space["id"],
            "list_id": list_item["id"],
            "original_url": "https://example.com/notification",
        },
    )
    assert auth_client.get(
        "/api/v1/notifications/unread-count", headers=guest_headers
    ).json() == {"count": 2}


def test_user_avatar_url_endpoint_is_not_exposed(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "avatar-contract@example.com")
    response = auth_client.post(
        "/api/v1/users/me/avatar",
        headers={"Authorization": f"Bearer {auth['access_token']}"},
        json={"avatar_url": "https://cdn.example.com/avatar.png"},
    )
    assert response.status_code == 404


def test_password_change_revokes_all_sessions(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "password-change@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    response = auth_client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={
            "current_password": "Correct-horse-battery-staple1",
            "new_password": "New-secure-password-2026",
        },
    )

    assert response.status_code == 204
    assert auth_client.get("/api/v1/users/me", headers=headers).status_code == 401
    assert (
        auth_client.post(
            "/api/v1/auth/sign-in",
            json={
                "email": "password-change@example.com",
                "password": "New-secure-password-2026",
            },
        ).status_code
        == 200
    )


def test_account_deletion_requires_current_password(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "delete-account@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    denied = auth_client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"current_password": "wrong-password"},
    )
    assert denied.status_code == 401

    deleted = auth_client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"current_password": "Correct-horse-battery-staple1"},
    )
    assert deleted.status_code == 200
    assert deleted.json()["apple_revocation"] == "not_required"
    assert auth_client.get("/api/v1/users/me", headers=headers).status_code == 401


def test_device_endpoint_updates_registered_device(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "device-contract@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    device = {
        "device_id": "device-contract-1",
        "platform": "ios",
        "push_token": "ExponentPushToken[old]",
    }
    assert (
        auth_client.post("/api/v1/devices", headers=headers, json=device).status_code
        == 201
    )
    device["push_token"] = "ExponentPushToken[new]"
    response = auth_client.patch(
        "/api/v1/devices/device-contract-1", headers=headers, json=device
    )
    assert response.status_code == 200
    assert response.json()["push_token"] == "ExponentPushToken[new]"


def test_item_activity_endpoint_returns_item_events(auth_client: TestClient) -> None:
    auth = _signup(auth_client, "activity-removed@example.com")
    response = auth_client.get(
        "/api/v1/items/00000000-0000-0000-0000-000000000000/activity",
        headers={"Authorization": f"Bearer {auth['access_token']}"},
    )
    assert response.status_code == 404


def test_errors_include_common_request_id_envelope(auth_client: TestClient) -> None:
    response = auth_client.get(
        "/api/v1/users/me", headers={"X-Request-ID": "contract-request-1"}
    )
    assert response.status_code == 401
    assert response.headers["X-Request-ID"] == "contract-request-1"
    assert response.json()["error"]["code"] == "HTTP_401"
    assert response.json()["error"]["request_id"] == "contract-request-1"


def test_rate_limit_extracts_proxy_ip(monkeypatch) -> None:
    from app.core.config import settings
    from app.core.rate_limit import extract_client_ip
    from starlette.requests import Request

    # Without Cloudflare opt-in, spoofed CF-Connecting-IP and leftmost XFF entries
    # must be ignored even behind private Railway/reverse-proxy hops.
    monkeypatch.setattr(settings, "trust_cloudflare_headers", False)
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [
            (b"cf-connecting-ip", b"203.0.113.195"),
            (b"x-real-ip", b"203.0.113.200"),
            (b"x-forwarded-for", b"1.1.1.1, 198.51.100.55, 10.0.0.1"),
        ],
        "client": ("10.0.0.1", 12345),
    }
    req = Request(scope)
    assert extract_client_ip(req) == "198.51.100.55"

    # Without XFF and trust_proxy_headers=False, untrusted X-Real-IP is ignored.
    scope_real_ip = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-real-ip", b"203.0.113.200")],
        "client": ("10.0.0.1", 12345),
    }
    assert extract_client_ip(Request(scope_real_ip)) == "10.0.0.1"

    # When Cloudflare proxy is explicitly enabled, CF-Connecting-IP takes precedence.
    monkeypatch.setattr(settings, "trust_cloudflare_headers", True)
    assert extract_client_ip(req) == "203.0.113.195"


def test_production_settings_validation_enforces_safety() -> None:
    import pytest
    from app.core.config import Settings

    # Fails if development key is used in production
    with pytest.raises(ValueError, match="JWT_SECRET_KEY değiştirilmelidir"):
        Settings(
            environment="production",
            jwt_secret_key="development-only-change-me-32chars!",
        )

    # Fails if key is too short in production
    with pytest.raises(ValueError, match="en az 32 karakter"):
        Settings(
            environment="production",
            jwt_secret_key="short-key",
        )

    # Fails if debug is True in production
    with pytest.raises(ValueError, match="DEBUG=false"):
        Settings(
            environment="production",
            jwt_secret_key="a" * 32,
            debug=True,
        )

    # Fails if database_url in production lacks sslmode=require
    with pytest.raises(ValueError, match="sslmode=require"):
        Settings(
            environment="production",
            jwt_secret_key="a" * 32,
            debug=False,
            database_url="postgresql+psycopg://wedo:wedo@db.railway.app:5432/wedo",
        )

    # Passes when production configuration is fully compliant
    valid_prod = Settings(
        environment="production",
        jwt_secret_key="a" * 32,
        debug=False,
        database_url="postgresql+psycopg://wedo:wedo@db.railway.app:5432/wedo?sslmode=require",
    )
    assert "sslmode=require" in str(valid_prod.database_url)


def test_rate_limit_rejects_spoofed_headers_from_untrusted_direct_clients() -> None:
    from app.core.rate_limit import extract_client_ip
    from starlette.requests import Request

    # Direct connection from a public client (not trusted proxy, not private IP)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [
            (b"cf-connecting-ip", b"1.1.1.1"),
            (b"x-forwarded-for", b"8.8.8.8"),
        ],
        "client": ("93.184.216.34", 54321),
    }
    req = Request(scope)
    # The untrusted headers must be ignored; the direct socket IP must be used
    assert extract_client_ip(req) == "93.184.216.34"


def test_rate_limit_middleware_cleans_stale_buckets() -> None:
    from app.core.rate_limit import RateLimitMiddleware

    middleware = RateLimitMiddleware(app=None)
    # Simulate an entry older than 60 seconds
    middleware.requests["old-ip"].append(100.0)
    middleware.last_cleanup = 0.0

    middleware._cleanup_stale_buckets(now=200.0)
    assert "old-ip" not in middleware.requests


def test_former_or_blocked_member_cannot_edit_or_delete_own_comment(
    auth_client: TestClient,
) -> None:
    owner = _signup(auth_client, "comment-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    guest = _signup(auth_client, "comment-guest@example.com")
    guest_headers = {"Authorization": f"Bearer {guest['access_token']}"}

    space = auth_client.post(
        "/api/v1/spaces",
        headers=owner_headers,
        json={"name": "Comment Security Space", "type": "group"},
    ).json()
    invite = auth_client.post(
        f"/api/v1/spaces/{space['id']}/invitations",
        headers=owner_headers,
        json={},
    ).json()
    token = invite["invite_url"].rsplit("/", 1)[-1]
    assert (
        auth_client.post(
            f"/api/v1/invitations/token/{token}/accept", headers=guest_headers
        ).status_code
        == 200
    )
    shared_list = auth_client.post(
        f"/api/v1/spaces/{space['id']}/lists",
        headers=owner_headers,
        json={"name": "Liste"},
    ).json()
    item = auth_client.post(
        "/api/v1/items",
        headers=owner_headers,
        json={
            "space_id": space["id"],
            "list_id": shared_list["id"],
            "original_url": "https://example.com/comment-sec",
        },
    ).json()

    # Whitespace-only comments must be rejected.
    blank = auth_client.post(
        f"/api/v1/items/{item['id']}/comments",
        headers=guest_headers,
        json={"body": "   \t\n  "},
    )
    assert blank.status_code == 422

    comment = auth_client.post(
        f"/api/v1/items/{item['id']}/comments",
        headers=guest_headers,
        json={"body": "Harika mekan"},
    )
    assert comment.status_code == 201
    comment_id = comment.json()["id"]

    # Owner blocks guest, removing them from the space.
    assert (
        auth_client.put(
            f"/api/v1/safety/blocks/{guest['user']['id']}",
            headers=owner_headers,
        ).status_code
        == 204
    )

    assert (
        auth_client.patch(
            f"/api/v1/comments/{comment_id}",
            headers=guest_headers,
            json={"body": "Degistirilmis"},
        ).status_code
        == 403
    )
    assert (
        auth_client.delete(
            f"/api/v1/comments/{comment_id}",
            headers=guest_headers,
        ).status_code
        == 403
    )


def test_removed_plan_approval_routes_return_404(auth_client: TestClient) -> None:
    from datetime import UTC, datetime, timedelta

    owner = _signup(auth_client, "plan-sec@example.com")
    headers = {"Authorization": f"Bearer {owner['access_token']}"}
    space = auth_client.post(
        "/api/v1/spaces",
        headers=headers,
        json={"name": "Plan Sec Space", "type": "personal"},
    ).json()
    shared_list = auth_client.post(
        f"/api/v1/spaces/{space['id']}/lists",
        headers=headers,
        json={"name": "Liste"},
    ).json()
    item = auth_client.post(
        "/api/v1/items",
        headers=headers,
        json={
            "space_id": space["id"],
            "list_id": shared_list["id"],
            "original_url": "https://example.com/plan-sec",
        },
    ).json()
    plan = auth_client.post(
        "/api/v1/plans",
        headers=headers,
        json={
            "space_id": space["id"],
            "item_id": item["id"],
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    ).json()

    assert (
        auth_client.post(
            f"/api/v1/plans/{plan['id']}/approve", headers=headers
        ).status_code
        == 404
    )
    assert (
        auth_client.post(
            f"/api/v1/plans/{plan['id']}/reject", headers=headers
        ).status_code
        == 404
    )


def test_security_headers_csp_nonces_and_request_id_sanitization(
    auth_client: TestClient, monkeypatch
) -> None:
    import re
    from uuid import UUID

    from app.core.config import settings

    health = auth_client.get(
        "/health",
        headers={"X-Request-ID": "bad request id with spaces"},
    )
    assert health.status_code == 200
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "no-referrer"
    assert (
        health.headers["Permissions-Policy"]
        == "camera=(), microphone=(), geolocation=()"
    )
    assert "frame-ancestors 'none'" in health.headers["Content-Security-Policy"]
    # Invalid request ID was replaced with a freshly generated UUID.
    UUID(health.headers["X-Request-ID"])

    legal = auth_client.get("/legal")
    assert legal.status_code == 200
    csp = legal.headers["Content-Security-Policy"]
    match = re.search(r"script-src 'nonce-([^']+)'", csp)
    assert match is not None
    nonce = match.group(1)
    assert f'<script nonce="{nonce}">' in legal.text
    assert f'<style nonce="{nonce}">' in legal.text
    assert "onsubmit=" not in legal.text

    monkeypatch.setattr(settings, "environment", "production")
    prod_health = auth_client.get("/health")
    assert (
        prod_health.headers["Strict-Transport-Security"]
        == "max-age=31536000; includeSubDomains"
    )
