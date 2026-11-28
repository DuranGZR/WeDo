from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.localization import current_language, message
from app.modules.notifications.models import DevicePushToken, Notification
from app.modules.notifications.push import send_expo_push
from app.modules.notifications.repository import notification_repository
from app.modules.notifications.schemas import (
    DeviceTokenCreate,
    DeviceTokenResponse,
    NotificationResponse,
)
from app.modules.spaces.models import SpaceMember
from app.modules.users.models import User

SOUND_CHIME = "wedo_chime.wav"
SOUND_PLAN = "wedo_plan.wav"

CHANNEL_ACTIVITY = "wedo-activity"
CHANNEL_CHAT = "wedo-chat"
CHANNEL_PLANS = "wedo-plans"
CHANNEL_REMINDERS = "wedo-reminders"

LEGACY_MESSAGES = {
    "comment_created": (
        "message.newComment",
        "message.aNewCommentWasAddedToASavedItem",
    ),
    "invitation_accepted": (
        "message.invitationAccepted",
        "message.yourPartnerJoinedYourSharedSpace",
    ),
    "item_created": (
        "message.newItemSaved",
        "message.aNewItemWasAddedToYourSharedSpace",
    ),
    "item_reacted": (
        "message.newReaction",
        "message.someoneReactedToASavedItemInYourShared",
    ),
    "plan_reminder": ("message.planReminder", "message.youHaveAnUpcomingPlan"),
    "plan_proposed": ("message.newPlanProposed", "message.someoneProposedAPlan"),
    "plan_approved": ("message.planApprovedTitle", "message.partnerApprovedYourPlan"),
    "plan_rejected": ("message.planRejectedTitle", "message.partnerRejectedYourPlan"),
}


def actor_display_name(session: Session, actor_id: UUID | None) -> str:
    if actor_id is None:
        return "WeDo"
    user = session.get(User, actor_id)
    if user and user.is_active and user.display_name.strip():
        return user.display_name.strip()
    return "WeDo"


def short_preview(text: str | None, limit: int = 96) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def _push_metadata(notification: Notification) -> dict:
    ntype = notification.type
    data = notification.data or {}
    if ntype == "plan_reminder":
        sound = SOUND_PLAN
        channel_id = CHANNEL_REMINDERS
        priority = "high"
        interruption_level = "time-sensitive"
    elif ntype in {"plan_scheduled", "plan_updated", "plan_proposed"}:
        sound = SOUND_PLAN
        channel_id = CHANNEL_PLANS
        priority = "high"
        interruption_level = "active"
    elif ntype == "comment_created":
        sound = SOUND_CHIME
        channel_id = CHANNEL_CHAT
        priority = "high"
        interruption_level = "active"
    else:
        sound = SOUND_CHIME
        channel_id = CHANNEL_ACTIVITY
        priority = "default"
        interruption_level = "active"

    thread_id: str | None = None
    if isinstance(data.get("item_id"), str):
        thread_id = f"item:{data['item_id']}"
    elif isinstance(data.get("list_id"), str):
        thread_id = f"list:{data['list_id']}"
    elif notification.space_id is not None:
        thread_id = f"space:{notification.space_id}"

    return {
        "sound": sound,
        "channel_id": channel_id,
        "priority": priority,
        "interruption_level": interruption_level,
        "thread_id": thread_id,
    }


def notification_text(notification: Notification, field: str, language: str) -> str:
    key = getattr(notification, field + "_key")
    if key:
        return message(
            key, language=language, **(notification.message_params or {}).get(field, {})
        )
    # Legacy rows lack language-neutral parameters; preserve user text.
    if language == "tr":
        return getattr(notification, field)
    legacy_keys = LEGACY_MESSAGES.get(notification.type)
    if legacy_keys:
        return message(legacy_keys[0 if field == "title" else 1], language=language)
    return message(
        "notification.genericTitle" if field == "title" else "notification.genericBody",
        language=language,
    )


def create_notification(
    session: Session,
    *,
    user_id: UUID,
    notification_type: str,
    title: str,
    body: str,
    space_id: UUID | None = None,
    actor_id: UUID | None = None,
    data: dict | None = None,
) -> Notification:
    return notification_repository.create(
        session,
        Notification(
            user_id=user_id,
            space_id=space_id,
            actor_id=actor_id,
            type=notification_type,
            title=title,
            body=body,
            title_key=getattr(title, "key", None),
            body_key=getattr(body, "key", None),
            message_params={
                "title": getattr(title, "params", {}),
                "body": getattr(body, "params", {}),
            },
            data=data or {},
        ),
    )


def notify_space_members(
    session: Session,
    *,
    space_id: UUID,
    actor_id: UUID,
    notification_type: str,
    title: str,
    body: str,
    data: dict | None = None,
    include_actor: bool = False,
) -> None:
    query = select(SpaceMember.user_id).where(
        SpaceMember.space_id == space_id,
        SpaceMember.removed_at.is_(None),
    )
    if not include_actor:
        query = query.where(SpaceMember.user_id != actor_id)
    member_ids = session.scalars(query)
    for user_id in member_ids:
        user = session.get(User, user_id)
        if user is None or not user.notify_partner_activity:
            continue
        create_notification(
            session,
            user_id=user_id,
            notification_type=notification_type,
            title=title,
            body=body,
            space_id=space_id,
            actor_id=actor_id,
            data=data,
        )


def list_notifications(session: Session, user_id: UUID) -> list[NotificationResponse]:
    return [
        NotificationResponse.model_validate(item, from_attributes=True).model_copy(
            update={
                "title": notification_text(item, "title", current_language()),
                "body": notification_text(item, "body", current_language()),
            }
        )
        for item in notification_repository.list_for_user(session, user_id)
    ]


def dispatch_pending_pushes(session: Session, limit: int = 100) -> int:
    pending = notification_repository.list_pending_pushes(session, limit)
    if not pending:
        return 0
    user_ids = {notification.user_id for notification in pending}
    tokens = session.scalars(
        select(DevicePushToken).where(
            DevicePushToken.user_id.in_(user_ids), DevicePushToken.is_active.is_(True)
        )
    ).all()
    tokens_by_user: dict[UUID, list[DevicePushToken]] = {}
    for token in tokens:
        tokens_by_user.setdefault(token.user_id, []).append(token)

    unread_by_user = {
        uid: notification_repository.unread_count(session, uid) for uid in user_ids
    }

    messages = []
    delivered_ids = []
    for notification in pending:
        user = session.get(User, notification.user_id)
        if user is None or not user.push_notifications_enabled:
            continue
        user_tokens = tokens_by_user.get(notification.user_id, [])
        if not user_tokens:
            continue

        meta = _push_metadata(notification)
        badge_count = unread_by_user.get(notification.user_id, 1)
        push_data = {
            **(notification.data or {}),
            "type": notification.type,
            "notification_id": str(notification.id),
        }
        if notification.space_id is not None and "space_id" not in push_data:
            push_data["space_id"] = str(notification.space_id)

        for token in user_tokens:
            payload: dict = {
                "to": token.push_token,
                "title": notification_text(notification, "title", token.language),
                "body": notification_text(notification, "body", token.language),
                "sound": meta["sound"],
                "channelId": meta["channel_id"],
                "priority": meta["priority"],
                "badge": badge_count,
                "data": push_data,
            }
            if token.platform == "ios":
                payload["interruptionLevel"] = meta["interruption_level"]
                if meta["thread_id"]:
                    payload["threadId"] = meta["thread_id"]
            messages.append(payload)
        delivered_ids.append(notification.id)

    invalid_tokens: list[str] = []
    if send_expo_push(messages, invalid_tokens=invalid_tokens):
        if invalid_tokens:
            session.execute(
                update(DevicePushToken)
                .where(DevicePushToken.push_token.in_(invalid_tokens))
                .values(is_active=False)
            )
        notification_repository.mark_push_sent(session, delivered_ids)
        session.commit()
        return len(delivered_ids)
    session.rollback()
    return 0


def unread_count(session: Session, user_id: UUID) -> int:
    return notification_repository.unread_count(session, user_id)


def mark_read(session: Session, user_id: UUID, notification_id: UUID) -> None:
    notification = notification_repository.get(session, notification_id)
    if notification is None or notification.user_id != user_id:
        raise HTTPException(
            status_code=404, detail=message("message.notificationNotFound")
        )
    notification.read_at = datetime.now(UTC)
    session.commit()


def mark_all_read(session: Session, user_id: UUID) -> None:
    for notification in notification_repository.list_for_user(session, user_id):
        if notification.read_at is None:
            notification.read_at = datetime.now(UTC)
    session.commit()


def register_device(
    session: Session, user_id: UUID, data: DeviceTokenCreate
) -> DeviceTokenResponse:
    # One installation's push token must never remain attached to another account.
    session.execute(
        delete(DevicePushToken).where(
            DevicePushToken.push_token == data.push_token,
            (DevicePushToken.user_id != user_id)
            | (DevicePushToken.device_id != data.device_id),
        )
    )
    device = notification_repository.get_device(session, user_id, data.device_id)
    if device is None:
        device = DevicePushToken(
            user_id=user_id,
            device_id=data.device_id,
            platform=data.platform,
            language=data.language,
            push_token=data.push_token,
        )
        session.add(device)
    else:
        device.platform = data.platform
        device.language = data.language
        device.push_token = data.push_token
        device.is_active = True
        device.last_seen_at = datetime.now(UTC)
    session.commit()
    return DeviceTokenResponse.model_validate(device, from_attributes=True)
