"""Account-holder Print Presets (H-05..H-09 | FR-7, FR-12.4, AC-5.4)."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.drafts.validation import raise_if, validate_settings
from app.domains.orders.orders.models import PrintPreset
from app.shared.enums import ActorType, AuditAction
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.print_settings import PrintSettings
from app.shared.responses import iso
from app.shared.utils import new_uuid, parse_uuid, utcnow


def _preset_view(p: PrintPreset) -> dict:
    return {
        "preset_id": str(p.id),
        "name": p.name,
        "settings": p.settings,
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
    }


class PresetService:
    def __init__(self, session: AsyncSession, config: SystemConfig) -> None:
        self.session = session
        self.config = config

    def _owner_uuid(self, owner_user_id: str | UUID) -> UUID:
        return owner_user_id if isinstance(owner_user_id, UUID) else parse_uuid(owner_user_id)

    async def list_presets(self, owner_user_id: str | UUID) -> list[dict]:
        """H-05: list all presets for the account holder, newest first."""
        oid = self._owner_uuid(owner_user_id)
        rows = list(await self.session.scalars(
            select(PrintPreset)
            .where(PrintPreset.owner_user_id == oid)
            .order_by(PrintPreset.created_at.desc())
        ))
        return [_preset_view(p) for p in rows]

    async def _get_owned(self, owner_user_id: str | UUID, preset_id: str | UUID) -> PrintPreset:
        oid = self._owner_uuid(owner_user_id)
        try:
            pid = parse_uuid(preset_id)
        except ValueError:
            raise AppError(404, "NOT_FOUND", "Preset not found.")
        preset = await self.session.get(PrintPreset, pid)
        if preset is None or preset.owner_user_id != oid:
            raise AppError(404, "NOT_FOUND", "Preset not found.")
        return preset

    def _validate_name_settings(self, name: str, settings: dict) -> PrintSettings:
        name = (name or "").strip()
        if not name:
            raise validation_error([FieldError("name", "Name is required.")])
        if len(name) > 80:
            raise validation_error([FieldError("name", "Name must be at most 80 characters.")])
        try:
            ps = PrintSettings.model_validate(settings)
        except Exception:
            raise validation_error([FieldError("settings", "Invalid print settings.")])
        raise_if(validate_settings(ps, self.config.print_options, None, "settings"))
        return ps

    async def create_preset(
        self, owner_user_id: str | UUID, name: str, settings: dict, *, client_ip: str | None = None,
    ) -> dict:
        """H-06: save a named Print Settings preset."""
        oid = self._owner_uuid(owner_user_id)
        ps = self._validate_name_settings(name, settings)
        name = name.strip()

        existing = await self.session.scalar(
            select(PrintPreset).where(
                PrintPreset.owner_user_id == oid, PrintPreset.name == name,
            )
        )
        if existing is not None:
            raise AppError(409, "NAME_TAKEN", "A preset with this name already exists.",
                           details=[{"field": "name", "message": "Choose a different name."}])

        now = utcnow()
        preset = PrintPreset(
            id=new_uuid(),
            owner_user_id=oid,
            name=name,
            settings=ps.model_dump(mode="json"),
            created_at=now,
            updated_at=now,
        )
        self.session.add(preset)
        record_audit(
            self.session, AuditAction.PRESET_CREATED,
            actor_type=ActorType.ACCOUNT_HOLDER, actor_user_id=oid,
            client_ip=client_ip, details={"preset_id": str(preset.id), "name": name},
        )
        await self.session.commit()
        return {"preset": _preset_view(preset)}

    async def update_preset(
        self, owner_user_id: str | UUID, preset_id: str | UUID, name: str, settings: dict,
        *, client_ip: str | None = None,
    ) -> dict:
        """H-07: rename or change preset settings."""
        preset = await self._get_owned(owner_user_id, preset_id)
        oid = self._owner_uuid(owner_user_id)
        ps = self._validate_name_settings(name, settings)
        name = name.strip()

        clash = await self.session.scalar(
            select(PrintPreset).where(
                PrintPreset.owner_user_id == oid,
                PrintPreset.name == name,
                PrintPreset.id != preset.id,
            )
        )
        if clash is not None:
            raise AppError(409, "NAME_TAKEN", "A preset with this name already exists.",
                           details=[{"field": "name", "message": "Choose a different name."}])

        preset.name = name
        preset.settings = ps.model_dump(mode="json")
        preset.updated_at = utcnow()
        record_audit(
            self.session, AuditAction.PRESET_UPDATED,
            actor_type=ActorType.ACCOUNT_HOLDER, actor_user_id=oid,
            client_ip=client_ip, details={"preset_id": str(preset.id), "name": name},
        )
        await self.session.commit()
        return {"preset": _preset_view(preset)}

    async def delete_preset(
        self, owner_user_id: str | UUID, preset_id: str | UUID, *, client_ip: str | None = None,
    ) -> dict:
        """H-08: remove a saved preset."""
        preset = await self._get_owned(owner_user_id, preset_id)
        oid = self._owner_uuid(owner_user_id)
        pid = str(preset.id)
        await self.session.delete(preset)
        record_audit(
            self.session, AuditAction.PRESET_DELETED,
            actor_type=ActorType.ACCOUNT_HOLDER, actor_user_id=oid,
            client_ip=client_ip, details={"preset_id": pid, "name": preset.name},
        )
        await self.session.commit()
        return {"deleted_preset_id": pid}

    async def get_owned_settings(self, owner_user_id: str | UUID, preset_id: str | UUID) -> dict:
        """Return the settings dict of an owned preset (for H-09 apply)."""
        preset = await self._get_owned(owner_user_id, preset_id)
        return dict(preset.settings)
