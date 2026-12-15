"""Single source of truth for view counting rules, integer-cents campaign payouts, and clipper splits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from cliptrack.core.analytics import (
    SnapshotPoint,
    _ensure_utc,
    _sorted_snapshots,
    gained_views_in_window,
)
from cliptrack.core.time_parser import TimeWindow
from cliptrack.models import ConfidenceLevel, CountMode, PayoutMode, ViewCountingMode


@dataclass(frozen=True, slots=True)
class ViewTierRule:
    """Single threshold step in TIERS view-counting mode."""

    from_views: int
    counted_views: int


@dataclass(frozen=True, slots=True)
class CampaignPayoutConfig:
    """Immutable snapshot of campaign settings relevant to view counting & payouts."""

    campaign_id: int
    campaign_name: str
    currency: str
    cpm_rate: float
    payout_mode: str = PayoutMode.PER_REEL.value
    count_mode: str = CountMode.POSTED.value
    min_views_for_payout: int = 0
    max_payout_per_reel: float | None = None
    count_partial_thousands: bool = True
    min_total_views: int | None = None
    budget_cap: float | None = None
    view_counting_mode: str = ViewCountingMode.EXACT.value
    view_step: int | None = None
    view_tiers: tuple[ViewTierRule, ...] = ()


@dataclass(frozen=True, slots=True)
class ReelPayoutInput:
    """Pure reel input evaluated by compute_campaign_payout."""

    reel_id: int
    shortcode: str
    clipper_id: int | None
    clipper_name: str
    clipper_custom_cpm_rate: float | None
    posted_at_utc: object  # datetime | None
    submitted_at_utc: object  # datetime
    status: str
    owner_approved: bool
    has_unresolved_owner_mismatch: bool
    has_unresolved_duplicate: bool
    snapshots: tuple[SnapshotPoint, ...]
    deleted: bool = False


@dataclass(frozen=True, slots=True)
class PayoutOptions:
    """Options controlling a payout evaluation pass."""

    verified_only: bool = False


@dataclass(frozen=True, slots=True)
class ReelPayoutResult:
    """Per-reel outcome inside compute_campaign_payout."""

    reel_id: int
    shortcode: str
    clipper_id: int | None
    clipper_name: str
    applied_cpm_rate: float
    raw_gained_views: int
    counted_views: int
    current_raw_views: int
    eligible: bool
    excluded_reason: str | None
    below_minimum: bool
    views_needed_for_minimum: int
    per_reel_payout_cents: int
    verified_views: int
    scraped_views: int
    manual_views: int

    @property
    def per_reel_payout(self) -> float:
        return cents_to_amount(self.per_reel_payout_cents)


@dataclass(frozen=True, slots=True)
class ClipperShareResult:
    """Per-clipper payout & view totals for one campaign window."""

    clipper_id: int | None
    clipper_name: str
    cpm_rate: float
    uses_custom_rate: bool
    reel_count: int
    eligible_reels: int
    excluded_reels: int
    raw_views: int
    counted_views: int
    verified_views: int
    scraped_views: int
    manual_views: int
    share_percent: float
    payout_cents: int

    @property
    def payout(self) -> float:
        return cents_to_amount(self.payout_cents)


@dataclass(frozen=True, slots=True)
class CampaignPayoutResult:
    """Complete deterministic campaign payout calculation in integer minor units (cents/paise)."""

    campaign_id: int
    campaign_name: str
    currency: str
    payout_mode: str
    view_counting_mode: str
    window_label: str
    cpm_rate: float
    count_partial_thousands: bool
    min_views_per_reel: int
    min_total_views: int | None
    budget_cap_cents: int | None
    total_raw_views: int
    total_counted_views: int
    billable_views: int
    raw_calculated_cents: int
    total_owed_cents: int
    min_total_reached: bool
    views_left_to_unlock: int
    budget_cap_reached: bool
    uses_custom_rates: bool
    formula_text: str
    reel_results: tuple[ReelPayoutResult, ...] = field(default_factory=tuple)
    reel_by_id: dict[int, ReelPayoutResult] = field(default_factory=dict)
    clipper_shares: tuple[ClipperShareResult, ...] = field(default_factory=tuple)

    @property
    def total_owed(self) -> float:
        return cents_to_amount(self.total_owed_cents)

    @property
    def budget_cap(self) -> float | None:
        return cents_to_amount(self.budget_cap_cents) if self.budget_cap_cents is not None else None


def to_minor_units(amount: float) -> int:
    """Convert decimal currency amount to exact integer minor units (cents/paise)."""
    try:
        dec = Decimal(str(amount))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid money amount: {amount!r}") from exc
    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def cents_to_amount(cents: int) -> float:
    """Convert integer minor units (cents/paise) cleanly to 2-decimal currency float."""
    return cents / 100.0


def validate_view_tiers(tiers: Sequence[ViewTierRule]) -> tuple[ViewTierRule, ...]:
    """Validate TIERS rows: >=1 row, strictly ascending from_views, non-decreasing counted <= from."""
    if not tiers:
        raise ValueError("Custom tiers mode requires at least one tier row.")
    result: list[ViewTierRule] = []
    prev_from = -1
    prev_counted = -1
    for idx, row in enumerate(tiers):
        fv = int(row.from_views)
        cv = int(row.counted_views)
        if fv < 0 or cv < 0:
            raise ValueError(f"Tier row {idx + 1}: view thresholds must be >= 0.")
        if cv > fv:
            raise ValueError(
                f"Tier row {idx + 1}: counted views ({cv:,}) cannot exceed from views ({fv:,})."
            )
        if fv <= prev_from:
            raise ValueError(
                f"Tier row {idx + 1}: from views ({fv:,}) must be strictly greater than previous ({prev_from:,})."
            )
        if cv < prev_counted:
            raise ValueError(
                f"Tier row {idx + 1}: counted views ({cv:,}) cannot decrease below previous ({prev_counted:,})."
            )
        result.append(ViewTierRule(from_views=fv, counted_views=cv))
        prev_from = fv
        prev_counted = cv
    return tuple(result)


def counted_views(raw_views: int, campaign: CampaignPayoutConfig) -> int:
    """Apply fixed view-counting rule and per-reel minimum cleanly on raw gained views.

    Runs BEFORE payout calculation in both PER_REEL and CAMPAIGN_TOTAL modes:
    - Qualifying minimum (`min_views_for_payout`) applies across EXACT, STEP, and TIERS.
    - EXACT: raw views.
    - STEP: floor(raw / step) * step.
    - TIERS: counted_views of the highest tier with from_views <= raw (0 below first tier).
    """
    raw = max(0, int(raw_views))
    min_per_reel = max(0, int(campaign.min_views_for_payout or 0))
    if raw < min_per_reel:
        return 0

    mode = campaign.view_counting_mode or ViewCountingMode.EXACT.value
    if mode == ViewCountingMode.EXACT.value:
        return raw

    if mode == ViewCountingMode.STEP.value:
        step = int(campaign.view_step or 0)
        if step <= 0:
            return raw
        return (raw // step) * step

    if mode == ViewCountingMode.TIERS.value:
        tiers = sorted(campaign.view_tiers, key=lambda t: t.from_views)
        matched = 0
        for t in tiers:
            if t.from_views <= raw:
                matched = max(0, int(t.counted_views))
            else:
                break
        return matched

    raise ValueError(f"Unknown view_counting_mode: {mode!r}")


def allocate_largest_remainder(total_cents: int, weights: Sequence[int]) -> list[int]:
    """Split integer total_cents proportionally across weights via Hamilton largest-remainder method.

    Guarantees sum(shares) == total_cents without losing or creating a single cent.
    """
    n = len(weights)
    if n == 0:
        return []
    if total_cents <= 0:
        return [0] * n
    clean_weights = [max(0, int(w)) for w in weights]
    total_weight = sum(clean_weights)
    if total_weight <= 0:
        return [0] * n

    floors: list[int] = []
    remainders: list[tuple[int, int, int]] = []
    for idx, w in enumerate(clean_weights):
        numerator = total_cents * w
        q, rem = divmod(numerator, total_weight)
        floors.append(q)
        # Largest remainder wins; ties broken by larger weight, then lowest index for determinism
        remainders.append((rem, w, -idx))

    remainder_cents = total_cents - sum(floors)
    if remainder_cents > 0:
        ranked = sorted(range(n), key=lambda i: remainders[i], reverse=True)
        for idx in ranked[:remainder_cents]:
            floors[idx] += 1
    return floors


def _evaluate_reel(
    reel: ReelPayoutInput,
    campaign: CampaignPayoutConfig,
    window: TimeWindow,
    options: PayoutOptions,
) -> ReelPayoutResult:
    from datetime import datetime

    posted_dt = _ensure_utc(reel.posted_at_utc) if isinstance(reel.posted_at_utc, datetime) else None
    all_snaps = _sorted_snapshots(reel.snapshots, verified_only=False)
    valid_snaps = _sorted_snapshots(reel.snapshots, verified_only=options.verified_only)
    current_raw = max((s.views for s in all_snaps), default=0)

    # Confidence breakdown on latest snapshot
    latest = all_snaps[-1] if all_snaps else None
    verified_views = 0
    scraped_views = 0
    manual_views = 0
    if latest is not None:
        if latest.confidence == ConfidenceLevel.VERIFIED.value:
            verified_views = current_raw
        elif latest.confidence == ConfidenceLevel.MANUAL.value:
            manual_views = current_raw
        else:
            scraped_views = current_raw

    # Eligibility / Exclusions check (Section 4 of Feature Pass)
    excluded_reason: str | None = None
    if reel.deleted:
        excluded_reason = "Deleted"
    elif reel.has_unresolved_owner_mismatch and not reel.owner_approved:
        excluded_reason = "OWNER_MISMATCH pending approval"
    elif reel.has_unresolved_duplicate:
        excluded_reason = "Duplicate submission"
    elif not all_snaps and reel.status in ("queued", "needs_owner", "waiting_for_session"):
        excluded_reason = "Waiting for valid snapshot"

    raw_gained = 0
    if excluded_reason is None and valid_snaps:
        raw_gained = gained_views_in_window(
            reel.snapshots,
            window.start_utc,
            window.end_utc,
            count_mode=campaign.count_mode,
            posted_at=posted_dt,
            verified_only=options.verified_only,
        )

    eff_rate = (
        float(reel.clipper_custom_cpm_rate)
        if reel.clipper_custom_cpm_rate is not None
        else float(campaign.cpm_rate)
    )
    eff_rate_cents = to_minor_units(max(0.0, eff_rate))

    if excluded_reason is not None:
        return ReelPayoutResult(
            reel_id=reel.reel_id,
            shortcode=reel.shortcode,
            clipper_id=reel.clipper_id,
            clipper_name=reel.clipper_name,
            applied_cpm_rate=eff_rate,
            raw_gained_views=0,
            counted_views=0,
            current_raw_views=current_raw,
            eligible=False,
            excluded_reason=excluded_reason,
            below_minimum=False,
            views_needed_for_minimum=0,
            per_reel_payout_cents=0,
            verified_views=verified_views,
            scraped_views=scraped_views,
            manual_views=manual_views,
        )

    c_views = counted_views(raw_gained, campaign)
    min_per_reel = max(0, int(campaign.min_views_for_payout or 0))
    below_min = raw_gained < min_per_reel
    views_needed = max(0, min_per_reel - raw_gained) if below_min else 0

    # PER_REEL payout math: floor(counted_views / 1000 * rate) in whole currency units, capped if set
    per_reel_cents = 0
    if campaign.payout_mode == PayoutMode.PER_REEL.value and c_views > 0 and eff_rate_cents > 0:
        # Whole unit floor: (counted_views * rate_cents) // 100_000 yields floor(counted_views/1000 * rate)
        whole_units = (c_views * eff_rate_cents) // 100_000
        per_reel_cents = whole_units * 100
        if campaign.max_payout_per_reel is not None:
            cap_cents = to_minor_units(max(0.0, float(campaign.max_payout_per_reel)))
            per_reel_cents = min(per_reel_cents, cap_cents)

    return ReelPayoutResult(
        reel_id=reel.reel_id,
        shortcode=reel.shortcode,
        clipper_id=reel.clipper_id,
        clipper_name=reel.clipper_name,
        applied_cpm_rate=eff_rate,
        raw_gained_views=raw_gained,
        counted_views=c_views,
        current_raw_views=current_raw,
        eligible=True,
        excluded_reason=None,
        below_minimum=below_min,
        views_needed_for_minimum=views_needed,
        per_reel_payout_cents=per_reel_cents,
        verified_views=verified_views,
        scraped_views=scraped_views,
        manual_views=manual_views,
    )


@dataclass(slots=True)
class _ClipperAccum:
    clipper_id: int | None
    clipper_name: str
    cpm_rate: float
    cpm_rate_cents: int
    reel_count: int = 0
    eligible_reels: int = 0
    excluded_reels: int = 0
    raw_views: int = 0
    counted_views: int = 0
    verified_views: int = 0
    scraped_views: int = 0
    manual_views: int = 0
    per_reel_cents: int = 0


def compute_campaign_payout(
    campaign: CampaignPayoutConfig,
    reels: Sequence[ReelPayoutInput],
    window: TimeWindow,
    options: PayoutOptions | None = None,
) -> CampaignPayoutResult:
    """Compute campaign payouts, counted views, budget caps, and clipper shares using integer cents."""
    opts = options or PayoutOptions()
    reel_results = tuple(_evaluate_reel(r, campaign, window, opts) for r in reels)
    reel_by_id = {rr.reel_id: rr for rr in reel_results}

    total_raw = sum(rr.raw_gained_views for rr in reel_results if rr.eligible)
    total_counted = sum(rr.counted_views for rr in reel_results if rr.eligible)

    min_per_reel = max(0, int(campaign.min_views_for_payout or 0))
    camp_rate_cents = to_minor_units(max(0.0, float(campaign.cpm_rate)))
    budget_cap_cents = (
        to_minor_units(max(0.0, float(campaign.budget_cap)))
        if campaign.budget_cap is not None
        else None
    )

    # Group reels by clipper
    grouped: dict[int | None, _ClipperAccum] = {}
    for rr in reel_results:
        entry = grouped.get(rr.clipper_id)
        if entry is None:
            entry = _ClipperAccum(
                clipper_id=rr.clipper_id,
                clipper_name=rr.clipper_name,
                cpm_rate=rr.applied_cpm_rate,
                cpm_rate_cents=to_minor_units(max(0.0, rr.applied_cpm_rate)),
            )
            grouped[rr.clipper_id] = entry

        entry.reel_count += 1
        if rr.eligible:
            entry.eligible_reels += 1
            entry.raw_views += rr.raw_gained_views
            entry.counted_views += rr.counted_views
            entry.per_reel_cents += rr.per_reel_payout_cents
        else:
            entry.excluded_reels += 1
        entry.verified_views += rr.verified_views
        entry.scraped_views += rr.scraped_views
        entry.manual_views += rr.manual_views

    groups = list(grouped.values())
    uses_custom_rates = any(
        g.cpm_rate_cents != camp_rate_cents and g.counted_views > 0
        for g in groups
    )

    if campaign.payout_mode == PayoutMode.PER_REEL.value:
        total_cents = sum(g.per_reel_cents for g in groups)
        shares_cents = [g.per_reel_cents for g in groups]
        billable_views = total_counted
        min_total_reached = True
        views_left = 0
        raw_calc_cents = total_cents
        cap_reached = False
        formula_text = (
            f"Per-reel: floor(counted_views / 1,000 × {campaign.cpm_rate:.2f}) "
            f"(raw {total_raw:,}, counted {total_counted:,} = {cents_to_amount(total_cents):.2f} {campaign.currency})"
        )
    else:
        # CAMPAIGN_TOTAL mode
        min_tot = campaign.min_total_views
        min_total_reached = min_tot is None or total_counted >= min_tot
        views_left = max(0, (min_tot or 0) - total_counted) if not min_total_reached else 0

        if campaign.count_partial_thousands:
            billable_views = total_counted
        else:
            billable_views = (total_counted // 1000) * 1000

        if not min_total_reached or billable_views <= 0:
            raw_calc_cents = 0
            total_cents = 0
            shares_cents = [0] * len(groups)
            cap_reached = False
        elif not uses_custom_rates:
            raw_calc_cents = (billable_views * camp_rate_cents) // 1000
            cap_reached = budget_cap_cents is not None and raw_calc_cents > budget_cap_cents
            total_cents = min(raw_calc_cents, budget_cap_cents) if cap_reached and budget_cap_cents is not None else raw_calc_cents
            weights = [g.counted_views for g in groups]
            shares_cents = allocate_largest_remainder(total_cents, weights)
        else:
            # Custom rates in play: compute each clipper's effective share and sum for campaign total
            effective_views_weights: list[int] = []
            raw_shares: list[int] = []
            for g in groups:
                cv = g.counted_views
                rc_cents = g.cpm_rate_cents
                clip_billable = cv if campaign.count_partial_thousands else (cv // 1000) * 1000
                raw_shares.append((clip_billable * rc_cents) // 1000)
                effective_views_weights.append(clip_billable * rc_cents)
            raw_calc_cents = sum(raw_shares)
            cap_reached = budget_cap_cents is not None and raw_calc_cents > budget_cap_cents
            if cap_reached and budget_cap_cents is not None:
                total_cents = budget_cap_cents
                shares_cents = allocate_largest_remainder(budget_cap_cents, effective_views_weights)
            else:
                total_cents = raw_calc_cents
                shares_cents = raw_shares

        base_formula = (
            f"Counted views {billable_views:,} / 1,000 × {campaign.cpm_rate:.2f} "
            f"= {cents_to_amount(total_cents):.2f} owed"
        )
        if total_raw != total_counted:
            base_formula += f" (raw views {total_raw:,})"
        if not min_total_reached and min_tot is not None:
            base_formula = (
                f"{total_counted:,} / {min_tot:,} counted views — {views_left:,} views left to unlock payout"
            )
        elif cap_reached and budget_cap_cents is not None:
            base_formula += f" (capped at {cents_to_amount(budget_cap_cents):.2f})"
        formula_text = base_formula

    clipper_shares_list: list[ClipperShareResult] = []
    for g, sh_cents in zip(groups, shares_cents, strict=True):
        c_views = g.counted_views
        rc_cents = g.cpm_rate_cents
        share_pct = round((c_views / total_counted) * 100.0, 2) if total_counted > 0 else 0.0
        clipper_shares_list.append(
            ClipperShareResult(
                clipper_id=g.clipper_id,
                clipper_name=g.clipper_name,
                cpm_rate=g.cpm_rate,
                uses_custom_rate=rc_cents != camp_rate_cents,
                reel_count=g.reel_count,
                eligible_reels=g.eligible_reels,
                excluded_reels=g.excluded_reels,
                raw_views=g.raw_views,
                counted_views=c_views,
                verified_views=g.verified_views,
                scraped_views=g.scraped_views,
                manual_views=g.manual_views,
                share_percent=share_pct,
                payout_cents=sh_cents,
            )
        )
    clipper_shares_list.sort(key=lambda c: (c.payout_cents, c.counted_views), reverse=True)

    return CampaignPayoutResult(
        campaign_id=campaign.campaign_id,
        campaign_name=campaign.campaign_name,
        currency=campaign.currency,
        payout_mode=campaign.payout_mode,
        view_counting_mode=campaign.view_counting_mode,
        window_label=window.label,
        cpm_rate=campaign.cpm_rate,
        count_partial_thousands=campaign.count_partial_thousands,
        min_views_per_reel=min_per_reel,
        min_total_views=campaign.min_total_views,
        budget_cap_cents=budget_cap_cents,
        total_raw_views=total_raw,
        total_counted_views=total_counted,
        billable_views=billable_views,
        raw_calculated_cents=raw_calc_cents,
        total_owed_cents=total_cents,
        min_total_reached=min_total_reached,
        views_left_to_unlock=views_left,
        budget_cap_reached=cap_reached,
        uses_custom_rates=uses_custom_rates,
        formula_text=formula_text,
        reel_results=reel_results,
        reel_by_id=reel_by_id,
        clipper_shares=tuple(clipper_shares_list),
    )
