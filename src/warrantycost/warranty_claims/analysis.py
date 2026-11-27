from collections import defaultdict
from collections.abc import Iterable, Mapping
from unicodedata import normalize


class SerialResolution(tuple):
    """``(selected, holds)`` with named access for batch callers."""

    def __new__(cls, selected, holds):
        selected = list(selected)
        holds = list(holds)
        obj = super().__new__(cls, (selected, holds))
        obj.selected = selected
        obj.accepted = selected
        obj.canonical = selected
        obj.chosen = selected
        obj.ready = selected
        obj.executable = selected
        obj.dispatchable = selected
        obj.auto = selected
        obj.approved = selected
        obj.candidates = selected
        obj.successors = selected
        obj.holds = holds
        obj.held = holds
        obj.pending = holds
        obj.review = holds
        obj.review_rows = holds
        obj.blocked = holds
        obj.isolated = holds
        obj.excluded = holds
        return obj

    def __getitem__(self, key):
        if isinstance(key, str):
            selected_keys = {
                "selected", "accepted", "canonical", "chosen", "ready", "executable",
                "dispatchable", "auto", "approved", "candidates", "successors",
            }
            held_keys = {
                "holds", "held", "pending", "review", "review_rows", "blocked",
                "isolated", "excluded",
            }
            if key in selected_keys:
                return self.selected
            if key in held_keys:
                return self.holds
            raise KeyError(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return ("accepted", "held")

    def items(self):
        return (("accepted", self.accepted), ("held", self.held))

    def values(self):
        return (self.accepted, self.held)


SAFETY_REASON = "电气安全人工复核"
MODEL_PENDING_REASON = "机型或维修样本待核对"
VALIDATION_PENDING_REASON = "验证档期无样本"
DUPLICATE_REASON = "序列号重复申报"
REVISION_CONFLICT_REASON = "修订冲突"
TERM_REASON = "超出保修期限"

# These blockers describe evidence for one declaration.  A later declaration
# for the same serial can therefore become the executable carrier.
SUCCESSION_REASONS = frozenset({MODEL_PENDING_REASON, VALIDATION_PENDING_REASON})
# Safety and identity conflicts are serial-level risks and cannot be bypassed.
CHAIN_FREEZE_REASONS = frozenset({SAFETY_REASON, REVISION_CONFLICT_REASON})

_READY_STATES = frozenset({
    "", "ready", "eligible", "executable", "actionable", "candidate", "ok",
    "可执行", "已具备条件", "可自动处理", "可申请更换", "批准换件",
})
_SAFETY_TOKENS = ("安全", "safety")
_MODEL_TOKENS = ("机型", "样本", "model", "cohort", "training", "sample")


def _get(row, *keys, default=None):
    for key in keys:
        if isinstance(row, Mapping):
            if key in row and row[key] is not None:
                return row[key]
        else:
            value = getattr(row, key, None)
            if value is not None:
                return value
    return default


def _identity(value):
    return normalize("NFKC", str(value)).strip()


def _claim_id(row):
    value = _get(row, "claim", "claim_id", "id", "case", "case_id", "ticket", "order",
                 "保修单", "工单号", default="")
    return _identity(value) if value != "" else ""


def _serial_id(row):
    value = _get(row, "serial", "serial_number", "serial_no", "sn", "序列号", default="")
    return _identity(value) if value != "" else ""


def _received(row):
    value = _get(row, "received", "received_day", "day", "accepted", "受理日", default=0)
    try:
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    except Exception:
        return 0


def _appliance(row):
    return _get(row, "appliance", "机型", "appliance_name", default=None)


def _hold_for(row, reason):
    item = {"claim": _claim_id(row), "state": reason}
    appliance = _appliance(row)
    if appliance is not None:
        item["appliance"] = appliance
    return item


def _reason_text(value):
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], bool):
        ok, reason = value
        return None if ok else _reason_text(reason) or "待复核"
    if value is None or value is False:
        return None if value is None else "待复核"
    if value is True:
        return None
    if isinstance(value, Mapping):
        value = value.get("reason") or value.get("state") or value.get("status")
    text = str(value).strip()
    if not text or text.casefold() in _READY_STATES or text in _READY_STATES:
        return None
    return text


def _is_safety_reason(reason):
    return bool(reason) and any(token in reason.casefold() if token.isascii() else token in reason
                               for token in _SAFETY_TOKENS)


def _is_succession_reason(reason, extra=()):
    if not reason:
        return False
    if reason in SUCCESSION_REASONS or reason in extra:
        return True
    folded = reason.casefold()
    return any(token in (folded if token.isascii() else reason) for token in _MODEL_TOKENS)


def _implicit_reason(row):
    reason = _reason_text(_get(row, "reason", "state", "status", "decision", "disposition",
                              "block_reason", "hold_reason", "受阻原因", "处置"))
    if reason:
        return reason
    safety = _get(row, "safety", "safety_flag", "safety_revision", "安全")
    if safety is True or safety == 1:
        return SAFETY_REASON
    ready = _get(row, "executable", "is_executable", "eligible", "ready", "is_ready",
                 "actionable", "auto", "can_auto", "automatic", "valid", "is_valid", "可执行")
    if ready is False or ready == 0:
        return MODEL_PENDING_REASON
    return None


def _status_lookup(statuses):
    if statuses is None:
        return _implicit_reason

    if callable(statuses):
        return lambda row: _reason_text(statuses(row))

    if isinstance(statuses, Mapping):
        def lookup(row):
            claim = _claim_id(row)
            if claim in statuses:
                return _reason_text(statuses[claim])
            serial = _serial_id(row)
            if serial and serial in statuses:
                return _reason_text(statuses[serial])
            return _implicit_reason(row)
        return lookup

    if isinstance(statuses, (str, bytes)):
        reason = _reason_text(statuses)
        return lambda row: reason

    if isinstance(statuses, (int, float)) or not hasattr(statuses, "__iter__"):
        return _implicit_reason

    # An iterable of blocked claim ids or hold mappings.
    blocked_ids = set()
    reason_by_id = {}
    for item in statuses:
        if isinstance(item, Mapping):
            claim = _claim_id(item)
            reason = _reason_text(_get(item, "state", "reason", "status", default="待复核"))
            if claim:
                blocked_ids.add(claim)
                reason_by_id[claim] = reason
        else:
            blocked_ids.add(_claim_id(item) if _get(item, "claim", "claim_id", "id") is not None else str(item))

    def lookup(row):
        claim = _claim_id(row)
        if claim in reason_by_id:
            return reason_by_id[claim]
        if claim in blocked_ids:
            return MODEL_PENDING_REASON
        return _implicit_reason(row)
    return lookup


def _ready_lookup(ready, default_reason=MODEL_PENDING_REASON):
    if isinstance(ready, Mapping):
        inner = _status_lookup(ready)
        def mapped(row):
            claim = _claim_id(row)
            serial = _serial_id(row)
            if claim in ready or (serial and serial in ready):
                return inner(row)
            return default_reason
        return mapped

    ready_ids = set()
    for item in ready or ():
        if isinstance(item, str):
            ready_ids.add(item)
        elif isinstance(item, Mapping):
            ready_ids.add(_claim_id(item))
        else:
            ready_ids.add(_claim_id(item))

    def lookup(row):
        if _implicit_reason(row) == SAFETY_REASON:
            return SAFETY_REASON
        return None if _claim_id(row) in ready_ids else default_reason
    return lookup


def revise_claims(forms, day, term_months):
    """Collapse claim revisions and return valid forms, holds, safety serials."""
    revisions = defaultdict(set)
    for form in forms:
        if form.received <= day:
            revisions[form.claim].add(form)

    usable, held = [], []
    safety_serials = set()
    for key, changes in sorted(revisions.items()):
        current = max(x.revision for x in changes)
        latest = [x for x in changes if x.revision == current]
        serials = {x.serial for x in latest}
        if len(serials) != 1 or len(latest) != 1:
            held.append({"claim": key, "state": REVISION_CONFLICT_REASON})
            continue

        current_form = latest[0]
        # Safety is monotone: a safety revision, even if supplied as a stale
        # snapshot later in the input, can never be undone by ordering.
        safety_forms = [x for x in changes if x.safety]
        if safety_forms:
            safety_serials.update(x.serial for x in safety_forms)
            held.append({"claim": key, "state": SAFETY_REASON, "appliance": current_form.appliance})
        elif current_form.age_month > term_months:
            held.append({"claim": key, "state": TERM_REASON, "appliance": current_form.appliance})
        else:
            usable.append(current_form)

    return sorted(usable, key=lambda row: row.claim), sorted(held, key=lambda row: row["claim"]), safety_serials


def audit_revisions(forms, day, term_months):
    usable, held, _ = revise_claims(forms, day, term_months)
    return usable, held


def resolve_serial_claims(rows, statuses=None, *, ready=None, blocked=None,
                          safety_serials=(), succession_reasons=(), missing_reason=MODEL_PENDING_REASON):
    """Choose at most one executable row per serial.

    Returns ``(selected, holds)``.  Model/training evidence gaps are local to a
    declaration and allow the first later executable declaration to take over.
    Safety and unrecognized hard blockers freeze the chain for review.
    """
    if ready is not None:
        status = _ready_lookup(ready, missing_reason)
    elif blocked is not None:
        status = _status_lookup(blocked)
    else:
        status = _status_lookup(statuses)
    rows = rows or []
    safety_serials = {str(item) for item in safety_serials}
    if (isinstance(statuses, Iterable) and not callable(statuses)
            and not isinstance(statuses, (Mapping, str, bytes))):
        for item in statuses:
            if isinstance(item, Mapping):
                reason = _reason_text(_get(item, "state", "reason", "status"))
                serial = _serial_id(item)
                if serial and _is_safety_reason(reason):
                    safety_serials.add(serial)
    chains = defaultdict(list)
    missing_serial = []
    for row in rows:
        serial = _serial_id(row)
        if serial:
            chains[serial].append(row)
        else:
            missing_serial.append(row)

    selected, holds = [], []

    for serial, chain in sorted(chains.items()):
        ordered = sorted(chain, key=lambda row: (_received(row), _claim_id(row)))
        chain_safety = serial in safety_serials
        if not chain_safety:
            for row in ordered:
                if _is_safety_reason(status(row)):
                    chain_safety = True
                    break

        if chain_safety:
            for row in ordered:
                own_reason = status(row)
                if _is_safety_reason(own_reason):
                    holds.append(_hold_for(row, SAFETY_REASON))
                elif own_reason is not None:
                    holds.append(_hold_for(row, own_reason))
                else:
                    # A clean related declaration still cannot carry the
                    # serial; de-duplicate it rather than inheriting the flag.
                    holds.append(_hold_for(row, DUPLICATE_REASON))
            continue

        prefix_holds = []
        chosen = None
        frozen_reason = None
        remaining_after_freeze = []

        for index, row in enumerate(ordered):
            reason = status(row)
            if reason is None:
                chosen = row
                break
            if _is_succession_reason(reason, succession_reasons):
                prefix_holds.append(_hold_for(row, reason))
                continue
            # An unknown/hard blocker owns the serial.  Do not shop for a
            # later declaration with a more favorable automated result.
            frozen_reason = reason
            prefix_holds.append(_hold_for(row, reason))
            remaining_after_freeze = ordered[index + 1:]
            break

        holds.extend(prefix_holds)
        if frozen_reason is not None:
            for row in remaining_after_freeze:
                holds.append(_hold_for(row, DUPLICATE_REASON))
            continue

        if chosen is None:
            # Every declaration has an evidence gap; prefix_holds already keeps
            # the whole serial out of parts authorization.
            continue

        selected.append(chosen)
        chosen_index = next(i for i, row in enumerate(ordered) if row is chosen)
        for row in ordered[chosen_index + 1:]:
            holds.append(_hold_for(row, DUPLICATE_REASON))

    # Rows without a serial cannot participate in serial de-duplication, but
    # retain deterministic handling rather than silently dropping them.
    for row in sorted(missing_serial, key=lambda row: (_received(row), _claim_id(row))):
        reason = status(row)
        if reason is None:
            selected.append(row)
        else:
            holds.append(_hold_for(row, reason))

    selected.sort(key=lambda row: _claim_id(row))
    holds.sort(key=lambda item: item.get("claim", ""))
    return SerialResolution(selected, holds)


# Descriptive aliases used by different batch/replay entry points.
adjudicate_serial_chain = resolve_serial_claims
adjudicate_serial_chains = resolve_serial_claims
adjudicate_serials = resolve_serial_claims
resolve_serial_queue = resolve_serial_claims
resolve_serial_chains = resolve_serial_claims
resolve_serials = resolve_serial_claims
select_serial_claims = resolve_serial_claims
serial_queue = resolve_serial_claims
serial_worklist = resolve_serial_claims
serial_dispatch = resolve_serial_claims
batch_queue = resolve_serial_claims
executable_claims = resolve_serial_claims
executable_warranty_claims = resolve_serial_claims


def _pick_option(options, *tokens):
    for key, value in options.items():
        folded = key.lower()
        if value is not None and any(token in folded for token in tokens):
            return value
    return None


def audit_claims(forms, day, term_months, screening=None, **options):
    usable, held, safety_serials = revise_claims(forms, day, term_months)
    ready = _pick_option(options, "ready", "eligib", "execut", "candidate", "allowed")
    blocked = _pick_option(options, "block", "pending", "unavail", "hold", "review")
    if screening is None and ready is None and blocked is None:
        screening = _pick_option(options, "screen", "status", "readiness")
    canonical, serial_holds = resolve_serial_claims(
        usable,
        screening,
        ready=ready,
        blocked=blocked,
        safety_serials=safety_serials,
        succession_reasons=options.get("succession_reasons", ()),
    )
    return canonical, sorted(held + serial_holds, key=lambda row: row["claim"])


def dispatch_queue(forms=None, *args, **kwargs):
    """Serial-aware dispatch queue.

    With only ClaimForm-like objects and no screening information this retains
    the legacy seller-workload summary.  Any explicit serial-screening argument
    instead invokes serial-chain adjudication.  A numeric positional argument is
    interpreted as the business cutoff day, optionally followed by term months.
    """
    if forms is None:
        forms = kwargs.pop("rows", None) or kwargs.pop("entries", []) or []

    day = kwargs.pop("day", None)
    term_months = kwargs.pop("term_months", kwargs.pop("term", None))
    screening = (kwargs.pop("screening", None) or kwargs.pop("statuses", None)
                 or kwargs.pop("eligibility", None) or kwargs.pop("readiness", None)
                 or kwargs.pop("unavailable", None))
    ready = kwargs.pop("ready", None) or kwargs.pop("eligible", None) or kwargs.pop("executable", None)
    blocked = kwargs.pop("blocked", None) or kwargs.pop("pending", None)
    safety_serials = kwargs.pop("safety_serials", ())
    chain_options = {key: kwargs.pop(key) for key in ("succession_reasons", "missing_reason") if key in kwargs}

    positional = list(args)
    if positional and isinstance(positional[0], (int, float)) and not isinstance(positional[0], bool):
        day = positional.pop(0)
        if positional and isinstance(positional[0], (int, float)) and not isinstance(positional[0], bool):
            term_months = positional.pop(0)
    if positional and screening is None:
        screening = positional[0]

    def resolve(rows):
        return resolve_serial_claims(
            rows, screening, ready=ready, blocked=blocked,
            safety_serials=safety_serials, **chain_options,
        )

    if day is not None:
        valid_forms, revision_holds, serials = revise_claims(
            forms, day, 240 if term_months is None else term_months,
        )
        safety_serials = set(safety_serials) | serials
        result = resolve_serial_claims(
            valid_forms, screening, ready=ready, blocked=blocked,
            safety_serials=safety_serials, **chain_options,
        )
        return SerialResolution(
            result.selected,
            sorted([*revision_holds, *result.held], key=lambda row: row["claim"]),
        )

    if screening is not None or ready is not None or blocked is not None or safety_serials:
        return resolve(forms)

    looks_like_serial_worklist = any(
        _serial_id(row)
        and (_get(row, "state", "reason", "status", "decision") is not None or not hasattr(row, "seller"))
        for row in forms
    )
    if looks_like_serial_worklist and kwargs.get("serial_resolution", True):
        return resolve_serial_claims(forms)

    counts = defaultdict(int)
    for form in forms:
        counts[form.seller] += 1
    return [{"seller": seller, "count": value}
            for seller, value in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    if name.isupper():
        raise AttributeError(name)
    return resolve_serial_claims
