"""Draft + submission business logic (FR-1, FR-4.1, FR-5, FR-10, FR-11, FR-12). No HTTP here."""

import asyncio
from uuid import UUID
import logging
import contextlib
from pathlib import Path
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.drafts.models import Draft, DraftItem, DraftTombstone
from app.domains.orders.orders.models import Order, OrderItem
from app.domains.orders.orders.views import order_view
from app.domains.orders.drafts.validation import (
    line_price,
    merge_settings,
    raise_if,
    validate_settings,
)
from app.infrastructure.document_processing.converter import (
    ConversionError,
    DocumentConverter,
)
from app.infrastructure.document_processing.inspector import (
    CONVERTIBLE,
    check_safety,
    count_pages,
    detect_type,
    estimate_pages,
)
from app.infrastructure.storage.local import LocalFileStorage
from app.shared.enums import (
    AuditAction,
    CodeStatus,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.shared.exceptions import AppError, FieldError
from app.shared.print_settings import PrintSettings
from app.shared.responses import iso, money
from app.shared.utils import (
    generate_pickup_code,
    generate_token,
    hash_pin,
    hash_token,
    new_uuid,
    parse_uuid,
    sanitize_filename,
    utcnow,
    verify_token,
)
import secrets


log = logging.getLogger(__name__)


class DraftService:
    def __init__(
        self,
        session: AsyncSession,
        config: SystemConfig,
        storage: LocalFileStorage,
        converter: DocumentConverter | None = None,
    ) -> None:
        self.session, self.config, self.storage, self.converter = (
            session,
            config,
            storage,
            converter,
        )

    # ------------------------------------------------------------------ helpers
    async def _items(self, draft: Draft) -> list[DraftItem]:
        res = await self.session.scalars(
            select(DraftItem)
            .where(DraftItem.draft_id == draft.id)
            .order_by(DraftItem.position)
        )
        return list(res)

    def _defaults(self) -> PrintSettings:
        return self.config.print_options.defaults

    @staticmethod
    def _select_items(items: list[DraftItem], targets: list[str]) -> list[DraftItem]:
        """Resolve explicit target IDs, preserving request order and removing duplicates."""
        by_id = {str(item.id): item for item in items}
        missing = [target for target in targets if target not in by_id]
        if missing:
            raise AppError(404, "NOT_FOUND", "File not found in this draft.")
        return [by_id[item_id] for item_id in dict.fromkeys(targets)]

    @staticmethod
    def _conflicting_overrides(items: list[DraftItem], settings: dict) -> list[str]:
        """Return overridden items whose settings would be changed by a bulk update."""
        return [
            str(item.id)
            for item in items
            if item.overridden and item.settings != settings
        ]

    def _item_dict(self, it: DraftItem) -> dict:
        s = PrintSettings.model_validate(it.settings)
        return {
            "item_id": str(it.id),
            "position": it.position,
            "original_filename": it.original_filename,
            "page_count": it.page_count,
            "page_count_source": it.page_count_source,
            "settings": it.settings,
            "overridden": it.overridden,
            "line_price": money(line_price(s, it.page_count, self.config.pricing)),
        }

    async def view(self, draft: Draft) -> dict:
        items = [self._item_dict(i) for i in await self._items(draft)]
        total = sum((Decimal(i["line_price"]) for i in items), Decimal("0.00"))
        return {
            "draft_id": str(draft.id),
            "default_settings": draft.default_settings,
            "items": items,
            "pricing": {
                "currency": self.config.pricing.currency,
                "total": money(total),
            },
            "expires_at": iso(draft.expires_at),
        }

    # ------------------------------------------------------------------ lifecycle
    async def create_draft(
        self,
        client_ip: str,
        provided_defaults: dict | None,
        owner_user_id: str | UUID | None = None,
    ) -> tuple[Draft, str]:
        cfg, now = self.config.drafts, utcnow()
        if isinstance(owner_user_id, str):
            owner_user_id = UUID(owner_user_id)
        active = await self.session.scalar(
            select(func.count())
            .select_from(Draft)
            .where(
                Draft.client_ip == client_ip,
                Draft.expires_at > now,
                Draft.absolute_expires_at > now,
            )
        )
        if (active or 0) >= cfg.max_drafts_per_ip:  # FR-11.14, AC-9.13
            raise AppError(
                429,
                "RATE_LIMITED",
                "Too many open drafts from this device.",
                headers={"Retry-After": "60"},
            )
        defaults = merge_settings(
            self._defaults(), provided_defaults or {}, "default_settings"
        )
        raise_if(
            validate_settings(
                defaults, self.config.print_options, None, "default_settings"
            )
        )
        token = generate_token()
        absolute = now + timedelta(hours=cfg.absolute_lifetime_hours)
        ttl = cfg.inactivity_ttl_minutes * 60
        draft = Draft(
            id=new_uuid(),
            token_hash=hash_token(token),
            default_settings=defaults.model_dump(mode="json"),
            client_ip=client_ip,
            owner_user_id=owner_user_id,
            ttl_seconds=ttl,
            created_at=now,
            last_activity_at=now,
            expires_at=min(now + timedelta(seconds=ttl), absolute),
            absolute_expires_at=absolute,
        )
        self.session.add(draft)
        await self.session.commit()
        return draft, token

    async def _token_failed(self, ip: str, draft_id: str) -> None:
        record_audit(
            self.session,
            AuditAction.DRAFT_TOKEN_FAILED,
            details={"draft_id": str(draft_id)},
            client_ip=ip,
        )
        await self.session.commit()

    async def authenticate(
        self, draft_id: str, token: str | None, client_ip: str, lock: bool = False
    ) -> Draft:
        """Draft Token check (FR-11.11, AC-9.10) + lazy expiry (FR-11.12) + sliding extension."""
        if not token:
            raise AppError(401, "UNAUTHENTICATED", "Draft token required.")
        try:
            did = parse_uuid(draft_id)
        except ValueError:
            await self._token_failed(client_ip, draft_id)
            raise AppError(404, "NOT_FOUND", "Draft not found.")
        draft = await self.session.get(Draft, did, with_for_update=lock)
        if draft is None:
            tomb = await self.session.get(DraftTombstone, did)
            if tomb is None:
                await self._token_failed(client_ip, draft_id)
                raise AppError(404, "NOT_FOUND", "Draft not found.")
            if not verify_token(token, tomb.token_hash):
                await self._token_failed(client_ip, draft_id)
                raise AppError(403, "FORBIDDEN", "Invalid draft token.")
            raise AppError(410, "ORDER_EXPIRED", "This draft is no longer available.")
        if not verify_token(token, draft.token_hash):
            await self._token_failed(client_ip, draft_id)
            raise AppError(403, "FORBIDDEN", "Invalid draft token.")
        now = utcnow()
        if draft.expires_at <= now or draft.absolute_expires_at <= now:
            await self.expire_draft(draft, "expired")
            await self.session.commit()
            raise AppError(410, "ORDER_EXPIRED", "This draft is no longer available.")
        draft.last_activity_at = now
        draft.expires_at = min(
            now + timedelta(seconds=draft.ttl_seconds), draft.absolute_expires_at
        )
        if not lock:
            await self.session.commit()
        return draft

    async def expire_draft(self, draft: Draft, reason: str) -> None:
        """Hard-delete staged files, rows; leave a tombstone. Caller commits. (FR-11.12, FR-10)"""
        items = await self._items(draft)
        for it in items:
            await self.storage.delete("staging", it.storage_id)
        await self.session.execute(
            delete(DraftItem).where(DraftItem.draft_id == draft.id)
        )
        await self.session.delete(draft)
        await self.session.merge(
            DraftTombstone(
                draft_id=draft.id,
                token_hash=draft.token_hash,
                reason=reason,
                created_at=utcnow(),
            )
        )
        record_audit(
            self.session,
            AuditAction.DRAFT_PURGED,
            details={
                "draft_id": str(draft.id),
                "reason": reason,
                "file_count": len(items),
            },
        )

    # ------------------------------------------------------------------ items
    async def add_file(
        self,
        draft: Draft,
        filename: str | None,
        data: bytes,
        provided: dict,
        declared_page_count: int | None,
    ) -> dict:
        cfg = self.config
        items = await self._items(draft)
        if len(items) >= cfg.upload_limits.max_files_per_order:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Too many files.",
                details=[
                    {
                        "field": "file",
                        "message": f"At most {cfg.upload_limits.max_files_per_order} files per order.",
                    }
                ],
            )
        if len(data) > cfg.upload_limits.max_file_size_mb * 1024 * 1024:
            raise AppError(413, "FILE_TOO_LARGE", "File exceeds the size limit.")
        if sum(i.size_bytes for i in items) + len(data) > cfg.drafts.max_staged_bytes:
            raise AppError(
                413, "FILE_TOO_LARGE", "This draft has reached its total upload limit."
            )
        ftype = detect_type(data)
        if ftype is None:
            raise AppError(
                415, "UNSUPPORTED_FILE_TYPE", "This file type is not allowed."
            )
        try:
            await asyncio.to_thread(check_safety, data, ftype)
        except ValueError as exc:
            raise AppError(415, "UNSUPPORTED_FILE_TYPE", str(exc))
        if ftype not in cfg.upload_limits.allowed_file_types:
            raise AppError(
                415, "UNSUPPORTED_FILE_TYPE", "This file type is not allowed."
            )
        pages, source = await self._resolve_pages(data, ftype, declared_page_count)
        settings = merge_settings(
            PrintSettings.model_validate(draft.default_settings), provided
        )
        raise_if(validate_settings(settings, cfg.print_options, pages))
        storage_id = secrets.token_hex(16)
        await self.storage.save_staged(storage_id, data)
        try:
            item = DraftItem(
                id=new_uuid(),
                draft_id=draft.id,
                position=(items[-1].position + 1) if items else 1,
                storage_id=storage_id,
                original_filename=sanitize_filename(filename),
                size_bytes=len(data),
                detected_type=ftype,
                page_count=pages,
                page_count_source=source,
                settings=settings.model_dump(mode="json"),
                overridden=bool(provided),
            )
            self.session.add(item)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            await self.storage.delete("staging", storage_id)
            raise
        view = await self.view(draft)
        return {
            "item": next(i for i in view["items"] if i["item_id"] == str(item.id)),
            "pricing": view["pricing"],
        }

    async def _resolve_pages(
        self, data: bytes, ftype: str, declared: int | None
    ) -> tuple[int, str]:
        """Page count, best source first: exact (PDF/images) -> local conversion -> customer-confirmed
        (staff verify, SRS 2.5). Document properties are only ever a suggestion."""
        try:
            pages = await asyncio.to_thread(count_pages, data, ftype)
        except ValueError as exc:
            raise AppError(415, "UNSUPPORTED_FILE_TYPE", str(exc))
        if pages is not None:
            return pages, "detected"
        if self.converter and self.converter.available and ftype in CONVERTIBLE:
            try:
                pdf = await self.converter.to_pdf(data, ftype)
                converted = await asyncio.to_thread(count_pages, pdf, "pdf")
                if converted:
                    return converted, "detected"
            except (ConversionError, ValueError) as exc:
                log.warning(
                    "Conversion of a %s upload failed (%s); asking the customer to confirm pages",
                    ftype,
                    exc,
                )
        if declared is not None:
            return declared, "customer_confirmed"
        detail = {
            "field": "page_count",
            "message": "The page count cannot be detected for this file; please enter it.",
        }
        guess = await asyncio.to_thread(estimate_pages, data, ftype)
        if guess:
            detail.update(
                suggested_page_count=guess,
                message=f"We estimate {guess} pages; please confirm or correct the page count.",
            )
        raise AppError(
            422, "VALIDATION_ERROR", "Page count required.", details=[detail]
        )

    @staticmethod
    def _preview_media_type(detected_type: str) -> str:
        """Return a content type based on the detected file signature, not its filename."""
        return {
            "pdf": "application/pdf",
            "jpg": "image/jpeg",
            "png": "image/png",
            "gif": "image/gif",
            "bmp": "image/bmp",
            "webp": "image/webp",
            "doc": "application/msword",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xls": "application/vnd.ms-excel",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "ppt": "application/vnd.ms-powerpoint",
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "odt": "application/vnd.oasis.opendocument.text",
            "ods": "application/vnd.oasis.opendocument.spreadsheet",
            "odp": "application/vnd.oasis.opendocument.presentation",
            "rtf": "application/rtf",
            "txt": "text/plain",
        }.get(detected_type, "application/octet-stream")

    async def preview_file(self, draft: Draft, item_id: str) -> tuple[Path, str, str]:
        """Resolve a staged file for inline delivery after the caller authenticates the draft."""
        item = await self._get_item(draft, item_id)
        path = self.storage.staging_path(item.storage_id)
        if not path.is_file():
            raise AppError(404, "NOT_FOUND", "File not found in this draft.")
        return (
            path,
            item.original_filename,
            self._preview_media_type(item.detected_type),
        )

    async def _get_item(self, draft: Draft, item_id: str) -> DraftItem:
        try:
            iid = parse_uuid(item_id)
        except ValueError:
            raise AppError(404, "NOT_FOUND", "File not found in this draft.")
        it = await self.session.get(DraftItem, iid)
        if it is None or it.draft_id != draft.id:
            raise AppError(404, "NOT_FOUND", "File not found in this draft.")
        return it

    async def remove_file(self, draft: Draft, item_id: str) -> dict:
        it = await self._get_item(draft, item_id)
        await self.storage.delete("staging", it.storage_id)  # FR-11.12
        await self.session.delete(it)
        await self.session.commit()
        return {
            "deleted_item_id": item_id,
            "pricing": (await self.view(draft))["pricing"],
        }

    async def reorder(self, draft: Draft, item_ids: list[str]) -> dict:
        items = await self._items(draft)
        if sorted(item_ids) != sorted(str(i.id) for i in items):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Invalid order.",
                details=[
                    {
                        "field": "item_ids",
                        "message": "Must list every file of the draft exactly once.",
                    }
                ],
            )
        by_id = {str(i.id): i for i in items}
        for pos, iid in enumerate(item_ids, start=1):
            by_id[iid].position = pos
        await self.session.commit()
        return {
            "items": [
                {"item_id": i, "position": p} for p, i in enumerate(item_ids, start=1)
            ]
        }

    async def set_defaults(self, draft: Draft, provided: dict) -> dict:
        new = merge_settings(self._defaults(), provided)
        items = await self._items(draft)
        errs: list[FieldError] = []
        for it in items:
            if not it.overridden:
                errs += validate_settings(
                    new,
                    self.config.print_options,
                    it.page_count,
                    f"items.{str(it.id)}.settings",
                )
        raise_if(errs or validate_settings(new, self.config.print_options, None))
        dumped = new.model_dump(mode="json")
        draft.default_settings = dumped
        for it in items:
            if not it.overridden:
                it.settings = dict(dumped)
        await self.session.commit()
        return await self.view(draft)

    async def set_item_settings(
        self, draft: Draft, item_id: str, provided: dict
    ) -> dict:
        it = await self._get_item(draft, item_id)
        new = merge_settings(self._defaults(), provided)
        raise_if(validate_settings(new, self.config.print_options, it.page_count))
        it.settings, it.overridden = new.model_dump(mode="json"), True
        await self.session.commit()
        view = await self.view(draft)
        return {
            "item": next(i for i in view["items"] if i["item_id"] == item_id),
            "pricing": view["pricing"],
        }

    async def apply_settings(
        self,
        draft: Draft,
        source_item_id: str,
        targets: Literal["all"] | list[str],
        confirm: bool,
    ) -> dict:
        src = await self._get_item(draft, source_item_id)
        items = await self._items(draft)
        if targets == "all":
            chosen = [i for i in items if i.id != src.id]
        else:
            chosen = [
                item for item in self._select_items(items, targets) if item.id != src.id
            ]
        clash = self._conflicting_overrides(chosen, src.settings)
        if clash and not confirm:  # FR-12.3
            raise AppError(
                409,
                "CONFIRMATION_REQUIRED",
                "Some files have their own settings.",
                details=[
                    {
                        "field": "target_item_ids",
                        "item_id": c,
                        "message": "Would overwrite individually set options.",
                    }
                    for c in clash
                ],
            )
        s = PrintSettings.model_validate(src.settings)
        errs: list[FieldError] = []
        for it in chosen:
            errs += validate_settings(
                s,
                self.config.print_options,
                it.page_count,
                f"items.{str(it.id)}.settings",
            )
        raise_if(errs)
        for it in chosen:
            it.settings, it.overridden = dict(src.settings), True
        await self.session.commit()
        view = await self.view(draft)
        return {
            "updated_item_ids": [str(i.id) for i in chosen],
            "items": view["items"],
            "pricing": view["pricing"],
        }

    async def apply_preset(
        self,
        draft: Draft,
        settings: dict,
        targets: list[str] | None,
        confirm: bool,
    ) -> dict:
        """H-09 | FR-12.4, AC-5.4: apply a saved preset's settings to one file or all files of a draft."""
        items = await self._items(draft)
        if not items:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Draft has no files.",
                details=[
                    {"field": "target_item_ids", "message": "Upload a file first."}
                ],
            )

        if targets is None:
            chosen = list(items)
        else:
            chosen = self._select_items(items, targets)

        dumped = PrintSettings.model_validate(settings).model_dump(mode="json")
        clash = self._conflicting_overrides(chosen, dumped)
        if clash and not confirm:
            raise AppError(
                409,
                "CONFIRMATION_REQUIRED",
                "Some files have their own settings.",
                details=[
                    {
                        "field": "target_item_ids",
                        "item_id": c,
                        "message": "Would overwrite individually set options.",
                    }
                    for c in clash
                ],
            )

        s = PrintSettings.model_validate(settings)
        errs: list[FieldError] = []
        for it in chosen:
            errs += validate_settings(
                s,
                self.config.print_options,
                it.page_count,
                f"items.{str(it.id)}.settings",
            )
        raise_if(errs)
        for it in chosen:
            it.settings, it.overridden = dict(dumped), True
        # Caller commits so audit (H-09) can share the same transaction.
        await self.session.flush()
        view = await self.view(draft)
        return {
            "updated_item_ids": [str(i.id) for i in chosen],
            "items": view["items"],
            "pricing": view["pricing"],
        }

    # ------------------------------------------------------------------ submit
    async def submit(
        self,
        draft: Draft,
        *,
        contact: dict | None,
        payment_method: PaymentMethod,
        recovery_pin: str | None,
        client_ip: str,
        owner_user_id: str | UUID | None = None,
    ) -> dict:
        """Atomic (FR-11.13, AC-9.11): revalidate, snapshot, promote files, create order, drop draft."""
        cfg = self.config
        if isinstance(owner_user_id, str):
            owner_user_id = UUID(owner_user_id)
        has_contact = bool(
            contact
            and (contact.get("full_name") or "").strip()
            and (contact.get("phone") or "").strip()
        )
        if owner_user_id is None and not has_contact:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Provide contact details or sign in to place an order.",
                details=[
                    {
                        "field": "contact",
                        "message": "Contact full name and phone are required for guest orders.",
                    }
                ],
            )

        items = await self._items(draft)
        if not items:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Empty order.",
                details=[
                    {
                        "field": "items",
                        "message": "Add at least one file before submitting.",
                    }
                ],
            )
        errs: list[FieldError] = []
        lines: list[tuple[DraftItem, Decimal]] = []
        for it in items:
            s = PrintSettings.model_validate(it.settings)
            errs += validate_settings(
                s, cfg.print_options, it.page_count, f"items.{str(it.id)}.settings"
            )
            if it.detected_type not in cfg.upload_limits.allowed_file_types:
                errs.append(
                    FieldError(
                        f"items.{str(it.id)}.file",
                        "This file type is no longer allowed.",
                    )
                )
        raise_if(errs)
        for it in items:
            lines.append(
                (
                    it,
                    line_price(
                        PrintSettings.model_validate(it.settings),
                        it.page_count,
                        cfg.pricing,
                    ),
                )
            )
        total = sum((p for _, p in lines), Decimal("0.00"))
        now = utcnow()
        code = generate_pickup_code()
        while await self.session.scalar(
            select(func.count()).select_from(Order).where(Order.pickup_code == code)
        ):
            code = generate_pickup_code()
        status_token = generate_token(16)
        contact = contact or {}
        order = Order(
            id=new_uuid(),
            pickup_code=code,
            code_status=CodeStatus.ACTIVE.value,
            status_token=status_token,
            status=OrderStatus.AWAITING_PAYMENT.value,
            payment_status=PaymentStatus.UNPAID.value,
            payment_method=payment_method.value,
            contact_name=contact.get("full_name"),
            contact_phone=contact.get("phone"),
            recovery_pin_hash=hash_pin(recovery_pin) if recovery_pin else None,
            owner_user_id=owner_user_id,
            currency=cfg.pricing.currency,
            total=total,
            created_at=now,
            updated_at=now,
            retention_expires_at=now + timedelta(hours=cfg.retention.retention_hours),
        )
        order_items = [
            OrderItem(
                id=it.id,
                order_id=order.id,
                position=it.position,
                storage_id=it.storage_id,
                original_filename=it.original_filename,
                size_bytes=it.size_bytes,
                detected_type=it.detected_type,
                page_count=it.page_count,
                page_count_source=it.page_count_source,
                settings=dict(it.settings),
                line_price=price,
                printed=False,
            )
            for it, price in lines
        ]
        moved: list[str] = []
        try:
            self.session.add(order)
            await self.session.flush()
            self.session.add_all(order_items)
            for it in items:
                await self.storage.promote(it.storage_id)
                moved.append(it.storage_id)
            await self.session.execute(
                delete(DraftItem).where(DraftItem.draft_id == draft.id)
            )
            await self.session.delete(draft)
            await self.session.merge(
                DraftTombstone(
                    draft_id=draft.id,
                    token_hash=draft.token_hash,
                    reason="submitted",
                    created_at=now,
                )
            )
            record_audit(
                self.session,
                AuditAction.ORDER_SUBMITTED,
                order_id=order.id,
                client_ip=client_ip,
                details={
                    "file_count": len(items),
                    "settings_snapshot": [i.settings for i in items],
                },
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            for sid in moved:
                with contextlib.suppress(Exception):
                    await self.storage.demote(sid)
            raise
        return {
            "order": order_view(order, order_items),
            "pickup_code": code,
            "status_token": status_token,
            "status_url": f"/status/{status_token}",
        }

    # ------------------------------------------------------------------ maintenance
    async def purge_expired(self) -> int:
        now = utcnow()
        drafts = (
            await self.session.scalars(
                select(Draft).where(
                    (Draft.expires_at <= now) | (Draft.absolute_expires_at <= now)
                )
            )
        ).all()
        for d in drafts:
            await self.expire_draft(d, "expired")
        await self.session.execute(
            delete(DraftTombstone).where(
                DraftTombstone.created_at < now - timedelta(days=7)
            )
        )
        await self.session.commit()
        return len(drafts)
