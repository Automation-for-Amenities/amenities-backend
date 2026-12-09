from enum import StrEnum


class OrderStatus(StrEnum):  # FR-4 (v1.3): no "uploaded" status
    AWAITING_PAYMENT = "awaiting_payment"
    PAID = "paid"
    PRINTING = "printing"
    READY_FOR_COLLECTION = "ready_for_collection"
    COLLECTED = "collected"
    EXPIRED = "expired"


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PAID = "paid"


class PaymentMethod(StrEnum):
    COUNTER = "counter"
    ONLINE = "online"


class CodeStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class ColourMode(StrEnum):
    BW = "bw"
    COLOUR = "colour"


class Sides(StrEnum):
    SINGLE = "single"
    DOUBLE_LONG_EDGE = "double_long_edge"
    DOUBLE_SHORT_EDGE = "double_short_edge"


class Orientation(StrEnum):
    AUTO = "auto"
    PORTRAIT = "portrait"
    LANDSCAPE = "landscape"


class ActorType(StrEnum):
    GUEST = "guest"
    ACCOUNT_HOLDER = "account_holder"
    OPERATOR = "operator"
    ADMINISTRATOR = "administrator"
    SYSTEM = "system"


class AuditAction(StrEnum):  # FR-10
    ORDER_SUBMITTED = "order_submitted"
    DRAFT_PURGED = "draft_purged"
    DRAFT_TOKEN_FAILED = "draft_token_failed"
    CODE_ACCESSED = "code_accessed"
    CODE_LOOKUP_FAILED = "code_lookup_failed"
    CODE_REGENERATED = "code_regenerated"  # H-03 | FR-7, AC-5.3
    CODE_REVOKED = "code_revoked"  # H-04 | FR-7, AC-5.3
    PAYMENT_RECORDED = "payment_recorded"
    STATUS_CHANGED = "status_changed"
    FILE_PRINTED = "file_printed"
    PRINT_SUBMITTED = "print_submitted"  # S-07 | FR-3, FR-12.9
    FILE_DOWNLOADED = "file_downloaded"
    ORDER_DELETED = "order_deleted"
    PRESET_CREATED = "preset_created"  # H-06 | FR-7, AC-5.4
    PRESET_UPDATED = "preset_updated"  # H-07
    PRESET_DELETED = "preset_deleted"  # H-08
    PRESET_APPLIED = "preset_applied"  # H-09 | FR-12.4, AC-5.4
    ADMIN_ACTION = "admin_action"
