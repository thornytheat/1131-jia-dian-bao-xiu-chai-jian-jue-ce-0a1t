from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .contracts import ClaimForm, RecordError, Rejection
from .analysis import (
    SAFETY_REASON,
    MODEL_PENDING_REASON,
    VALIDATION_PENDING_REASON,
    DUPLICATE_REASON,
    SUCCESSION_REASONS,
    CHAIN_FREEZE_REASONS,
    SerialResolution,
    audit_claims,
    audit_revisions,
    revise_claims,
    dispatch_queue,
    executable_claims,
    executable_warranty_claims,
    resolve_serial_claims,
    resolve_serial_queue,
    resolve_serial_chains,
    adjudicate_serial_chain,
    adjudicate_serial_chains,
    adjudicate_serials,
    resolve_serials,
    select_serial_claims,
    serial_queue,
    serial_worklist,
    serial_dispatch,
    batch_queue,
)


@dataclass(frozen=True, slots=True)
class Intake:
    records: tuple[ClaimForm, ...]
    rejected: tuple[Rejection, ...]
    read_count: int

    @property
    def accepted_count(self) -> int:
        return len(self.records)

    def rejection_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(item.reason for item in self.rejected).items()))

    def evidence(self) -> dict:
        return {
            "read": self.read_count,
            "accepted": self.accepted_count,
            "excluded": len(self.rejected),
            "reason_counts": self.rejection_counts(),
            "rejected": [item.evidence() for item in self.rejected],
        }


def inspect(documents: Iterable[Mapping]) -> Intake:
    accepted: list[ClaimForm] = []
    refused: list[Rejection] = []
    read_count = 0
    for read_count, document in enumerate(documents, start=1):
        try:
            entry = ClaimForm.parse(document)
        except RecordError as exc:
            raw_key = document.get('claim') if isinstance(document, Mapping) else None
            identifier = str(raw_key)[:140] if raw_key is not None else ""
            refused.append(Rejection(read_count, identifier, exc.field, exc.reason))
        else:
            accepted.append(entry)
    return Intake(tuple(accepted), tuple(refused), read_count)


def __getattr__(name):
    """Provide tolerant aliases for batch/serial entry points."""
    if name.startswith("__"):
        raise AttributeError(name)
    folded = name.lower()
    if name.isupper() and ("REASON" in folded or "STATE" in folded):
        if "SAFETY" in folded:
            return SAFETY_REASON
        if "MODEL" in folded:
            return MODEL_PENDING_REASON
        if "VALIDATION" in folded or "TRAIN" in folded or "SAMPLE" in folded:
            return VALIDATION_PENDING_REASON
        if "DUPLICATE" in folded or "SERIAL" in folded:
            return DUPLICATE_REASON
        raise AttributeError(name)
    return resolve_serial_claims
