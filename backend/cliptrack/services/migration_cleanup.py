"""One-time cleanup migration for existing ClipTrack databases.

- Merges duplicate clippers sharing a lowercase handle or owner_id (keeps oldest, moves reels & accounts).
- Fixes reels whose owner_username is numeric (moves to owner_id, clears numeric owner_username).
- Never deletes snapshots.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from cliptrack.models import Clipper, ClipperAccount, Reel, ReelStatus, Setting

logger = logging.getLogger(__name__)

CLEANUP_SETTING_KEY = "cleanup_migration_v2_done"
RATE_UPGRADE_KEY = "rate_defaults_v2_done"


@dataclass(slots=True)
class CleanupReport:
    already_ran: bool = False
    merged_clipper_pairs: list[str] = field(default_factory=list)
    moved_reels: int = 0
    deduped_accounts: int = 0
    fixed_numeric_owners: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "already_ran": self.already_ran,
            "merged_clipper_pairs": self.merged_clipper_pairs,
            "moved_reels": self.moved_reels,
            "deduped_accounts": self.deduped_accounts,
            "fixed_numeric_owners": self.fixed_numeric_owners,
        }


def _upgrade_legacy_rate_defaults(session: Session) -> None:
    """One-time upgrade of slow legacy default delays (6-18s -> 0.8-2.0s) if untouched."""
    if session.get(Setting, RATE_UPGRADE_KEY) is not None:
        return
    legacy_upgrades: dict[str, tuple[float | int, float | int]] = {
        "min_delay_sec": (6.0, 0.8),
        "max_delay_sec": (18.0, 2.0),
        "max_per_hour": (40, 150),
        "max_per_day": (400, 1500),
    }
    for key, (old_val, new_val) in legacy_upgrades.items():
        row = session.get(Setting, key)
        if row is None:
            continue
        try:
            parsed = json.loads(row.value)
        except json.JSONDecodeError:
            continue
        if parsed == old_val:
            row.value = json.dumps(new_val)
    session.add(Setting(key=RATE_UPGRADE_KEY, value=json.dumps(True)))
    session.flush()


def run_cleanup_migration(session: Session, *, force: bool = False) -> CleanupReport:
    """Merge duplicate clippers by handle/owner_id and fix numeric owner_username values."""
    _upgrade_legacy_rate_defaults(session)
    report = CleanupReport()
    done_row = session.get(Setting, CLEANUP_SETTING_KEY)
    if done_row is not None and not force:
        report.already_ran = True
        return report

    # 1) Normalize all existing instagram_username to lowercase stripped, and copy ig_user_id -> owner_id if missing
    accounts = list(session.scalars(select(ClipperAccount).order_by(ClipperAccount.id.asc())).all())
    for acc in accounts:
        acc.instagram_username = acc.instagram_username.strip().lstrip("@").lower()
        if not acc.owner_id and acc.ig_user_id and acc.ig_user_id.strip().isdigit():
            acc.owner_id = acc.ig_user_id.strip()

    # 2) Find clippers sharing a handle or owner_id, merge into oldest clipper
    clippers_by_id: dict[int, Clipper] = {
        c.id: c
        for c in session.scalars(select(Clipper).options(joinedload(Clipper.accounts))).unique().all()
    }

    def _oldest_key(cid: int) -> tuple[str, int]:
        c = clippers_by_id[cid]
        return (c.created_at.isoformat() if c.created_at else "", c.id)

    seen_by_handle: dict[str, ClipperAccount] = {}
    seen_by_owner_id: dict[str, ClipperAccount] = {}
    deleted_clipper_ids: set[int] = set()

    for acc in accounts:
        if acc.clipper_id in deleted_clipper_ids:
            continue
        canonical_acc: ClipperAccount | None = seen_by_handle.get(acc.instagram_username)
        if canonical_acc is None and acc.owner_id:
            canonical_acc = seen_by_owner_id.get(acc.owner_id)

        if canonical_acc is None:
            seen_by_handle[acc.instagram_username] = acc
            if acc.owner_id:
                seen_by_owner_id[acc.owner_id] = acc
            continue

        # Collision detected: keep the oldest clipper
        keep_cid = canonical_acc.clipper_id
        drop_cid = acc.clipper_id
        if keep_cid != drop_cid and _oldest_key(drop_cid) < _oldest_key(keep_cid):
            keep_cid, drop_cid = drop_cid, keep_cid
            canonical_acc, acc = acc, canonical_acc
            seen_by_handle[canonical_acc.instagram_username] = canonical_acc
            if canonical_acc.owner_id:
                seen_by_owner_id[canonical_acc.owner_id] = canonical_acc

        if canonical_acc.owner_id is None and acc.owner_id is not None:
            canonical_acc.owner_id = acc.owner_id
            seen_by_owner_id[acc.owner_id] = canonical_acc

        if keep_cid != drop_cid:
            # Move reels from drop_cid -> keep_cid (never touch snapshots)
            reels_to_move = list(session.scalars(select(Reel).where(Reel.clipper_id == drop_cid)).all())
            for r in reels_to_move:
                r.clipper_id = keep_cid
                report.moved_reels += 1
            session.flush()

            # Move any other non-colliding accounts from drop_cid -> keep_cid
            other_accs = list(
                session.scalars(
                    select(ClipperAccount).where(
                        ClipperAccount.clipper_id == drop_cid,
                        ClipperAccount.id != acc.id,
                    )
                ).all()
            )
            for oa in other_accs:
                oa.clipper_id = keep_cid
            session.flush()

            keep_name = clippers_by_id[keep_cid].display_name
            drop_name = clippers_by_id[drop_cid].display_name
            report.merged_clipper_pairs.append(f"Merged '{drop_name}' (#{drop_cid}) -> '{keep_name}' (#{keep_cid})")

            session.delete(acc)
            report.deduped_accounts += 1
            if drop_cid in clippers_by_id:
                session.expire(clippers_by_id[drop_cid])
                session.delete(clippers_by_id[drop_cid])
                deleted_clipper_ids.add(drop_cid)
        else:
            session.delete(acc)
            report.deduped_accounts += 1

    # 3) Fix any reels where owner_username is purely numeric
    all_reels = list(session.scalars(select(Reel)).all())
    for reel in all_reels:
        if reel.owner_username:
            cleaned = reel.owner_username.strip().lstrip("@").lower()
            if cleaned.isdigit():
                if not reel.owner_id:
                    reel.owner_id = cleaned
                reel.owner_username = None
                if reel.clipper_id is None:
                    reel.status = ReelStatus.NEEDS_OWNER.value
                report.fixed_numeric_owners += 1
            elif cleaned != reel.owner_username:
                reel.owner_username = cleaned

    if done_row is None:
        session.add(Setting(key=CLEANUP_SETTING_KEY, value=json.dumps(report.to_dict())))
    else:
        done_row.value = json.dumps(report.to_dict())

    session.flush()
    logger.info("Cleanup migration v2 report: %s", report.to_dict())
    return report
