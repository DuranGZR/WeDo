from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.localization import message
from app.modules.activities.service import record_activity
from app.modules.items.enums import ItemStatus, MetadataStatus
from app.modules.items.models import Item
from app.modules.items.previews import preview_path, signed_preview_url
from app.modules.items.repository import item_repository
from app.modules.items.schemas import ItemCreate, ItemMove, ItemResponse, ItemUpdate
from app.modules.items.validators import url_hash
from app.modules.lists.repository import list_repository
from app.modules.notifications.service import (
    actor_display_name,
    dispatch_pending_pushes,
    notify_space_members,
)
from app.modules.safety.policy import check_content
from app.modules.users.models import User


def response_for_item(session: Session, item: Item, viewer_id: UUID) -> ItemResponse:
    creator = session.get(User, item.created_by)
    response = ItemResponse.model_validate(item, from_attributes=True)
    return response.model_copy(
        update={
            "preview_image_url": (
                signed_preview_url(item.id, viewer_id)
                if item.preview_image_url == preview_path(item.id)
                else item.preview_image_url
            ),
            "created_by_name": (
                (
                    creator.display_name
                    if creator.is_active
                    else message("message.deletedUser")
                )
                if creator
                else message("message.unknownUser")
            ),
        }
    )


def create_item(session: Session, user_id: UUID, data: ItemCreate) -> ItemResponse:
    check_content(data.title, data.shared_text, urls=(str(data.original_url or ""),))
    target_list = list_repository.get_by_id(session, data.list_id)
    if target_list is None or target_list.space_id != data.space_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=message("message.listNotFound"),
        )
    if data.client_item_id and item_repository.get_by_client_id(
        session, user_id, data.client_item_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=message("message.thisSharedContentHasAlreadyBeenSaved"),
        )
    original_url = str(data.original_url) if data.original_url else None
    normalized_hash = url_hash(original_url) if original_url else None
    if normalized_hash and item_repository.get_duplicate_url(
        session, data.list_id, normalized_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=message("message.thisLinkIsAlreadyInTheList"),
        )
    item = item_repository.create(
        session,
        Item(
            space_id=data.space_id,
            list_id=data.list_id,
            created_by=user_id,
            client_item_id=data.client_item_id,
            type=data.item_type,
            title=data.title,
            original_url=original_url,
            normalized_url_hash=normalized_hash,
            source_domain=urlsplit(original_url).netloc if original_url else None,
            source_app=data.source_app,
            source_external_id=data.source_external_id,
            shared_text=data.shared_text,
            metadata_status=MetadataStatus.PENDING
            if original_url
            else MetadataStatus.NOT_AVAILABLE,
        ),
    )
    record_activity(
        session,
        space_id=item.space_id,
        actor_id=user_id,
        activity_type="item_created",
        entity_type="item",
        entity_id=item.id,
        payload={"item_id": str(item.id)},
    )
    actor_name = actor_display_name(session, user_id)
    notify_space_members(
        session,
        space_id=item.space_id,
        actor_id=user_id,
        notification_type="item_created",
        title=message(
            "notify.itemCreatedTitle", actor=actor_name, list=target_list.name
        ),
        body=message("notify.itemCreatedBody", title=item.title),
        data={
            "item_id": str(item.id),
            "list_id": str(item.list_id),
            "space_id": str(item.space_id),
        },
    )
    session.commit()
    dispatch_pending_pushes(session)
    return response_for_item(session, item, user_id)


def get_item(session: Session, item_id: UUID) -> Item:
    item = item_repository.get_by_id(session, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=message("message.itemNotFound"))
    return item


def list_items(session: Session, list_id: UUID, viewer_id: UUID) -> list[ItemResponse]:
    return [
        response_for_item(session, item, viewer_id)
        for item in item_repository.list_for_list(session, list_id)
    ]


def update_item(
    session: Session, item_id: UUID, data: ItemUpdate, viewer_id: UUID
) -> ItemResponse:
    check_content(data.title, data.description)
    item = get_item(session, item_id)
    if data.title is not None:
        item.title = data.title.strip()
    if data.description is not None:
        item.description = data.description.strip() or None
    record_activity(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        activity_type="item_updated",
        entity_type="item",
        entity_id=item.id,
        payload={"item_id": str(item.id)},
    )
    session.commit()
    return response_for_item(session, item, viewer_id)


def move_item(
    session: Session, item_id: UUID, data: ItemMove, viewer_id: UUID
) -> ItemResponse:
    item = get_item(session, item_id)
    target_list = list_repository.get_by_id(session, data.list_id)
    if target_list is None or target_list.space_id != item.space_id:
        raise HTTPException(
            status_code=404, detail=message("message.destinationListNotFound")
        )
    item.list_id = data.list_id
    record_activity(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        activity_type="item_moved",
        entity_type="item",
        entity_id=item.id,
        payload={"item_id": str(item.id), "list_id": str(data.list_id)},
    )
    notify_space_members(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        notification_type="item_moved",
        title=message(
            "notify.itemMovedTitle", actor=actor_display_name(session, viewer_id)
        ),
        body=message("notify.itemMovedBody", title=item.title, list=target_list.name),
        data={
            "item_id": str(item.id),
            "list_id": str(item.list_id),
            "space_id": str(item.space_id),
        },
    )
    session.commit()
    dispatch_pending_pushes(session)
    return response_for_item(session, item, viewer_id)


def delete_item(session: Session, item_id: UUID, viewer_id: UUID | None = None) -> None:
    item = get_item(session, item_id)
    item.deleted_at = datetime.now(UTC)
    if viewer_id is not None:
        record_activity(
            session,
            space_id=item.space_id,
            actor_id=viewer_id,
            activity_type="item_deleted",
            entity_type="item",
            entity_id=item.id,
            payload={"item_id": str(item.id)},
        )
    session.commit()


def complete_item(session: Session, item_id: UUID, viewer_id: UUID) -> ItemResponse:
    item = get_item(session, item_id)
    item.status = ItemStatus.COMPLETED
    item.completed_at = datetime.now(UTC)
    record_activity(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        activity_type="item_completed",
        entity_type="item",
        entity_id=item.id,
        payload={"item_id": str(item.id)},
    )
    notify_space_members(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        notification_type="item_completed",
        title=message(
            "notify.itemCompletedTitle", actor=actor_display_name(session, viewer_id)
        ),
        body=message("notify.itemCompletedBody", title=item.title),
        data={
            "item_id": str(item.id),
            "list_id": str(item.list_id),
            "space_id": str(item.space_id),
        },
    )
    session.commit()
    dispatch_pending_pushes(session)
    return response_for_item(session, item, viewer_id)


def restore_item(session: Session, item_id: UUID, viewer_id: UUID) -> ItemResponse:
    item = get_item(session, item_id)
    item.status = ItemStatus.NEW
    item.completed_at = None
    record_activity(
        session,
        space_id=item.space_id,
        actor_id=viewer_id,
        activity_type="item_restored",
        entity_type="item",
        entity_id=item.id,
        payload={"item_id": str(item.id)},
    )
    session.commit()
    return response_for_item(session, item, viewer_id)
