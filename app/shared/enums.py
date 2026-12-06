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
    PAYMENT_RECORDED = "payment_recorded"
    STATUS_CHANGED = "status_changed"
    FILE_PRINTED = "file_printed"
    FILE_DOWNLOADED = "file_downloaded"
    ORDER_DELETED = "order_deleted"
    ADMIN_ACTION = "admin_action"
