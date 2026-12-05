"""Order state machine, FR-4.2. Payment is an independent order-level state (FR-4.3)."""
from app.shared.enums import OrderStatus as S

ALLOWED: dict[S, set[S]] = {
    S.AWAITING_PAYMENT: {S.PAID, S.PRINTING, S.EXPIRED},
    S.PAID: {S.PRINTING, S.EXPIRED},
    S.PRINTING: {S.READY_FOR_COLLECTION, S.EXPIRED},
    S.READY_FOR_COLLECTION: {S.COLLECTED, S.EXPIRED},
    S.COLLECTED: {S.EXPIRED},
    S.EXPIRED: set(),
}
# Targets staff may request directly. PAID happens only by recording a payment, EXPIRED only by the
# retention job.
STAFF_TARGETS = {S.PRINTING, S.READY_FOR_COLLECTION, S.COLLECTED}
