"""Sites a user answered "ask once" for (docs/DECISION_REGISTER.md HARD-AI-4).

One row is one user's standing answer for reads (`net.request.get`) of one site,
in every task of theirs, until they remove it. It is not a capability grant: the
grant, the operator's allowed destinations and the egress checks all still
apply. It only settles whether the person is asked again after a task has seen
private data. A row is written only from an approval the engine has verified;
no endpoint creates one.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from server.storage.models import ApprovedSite


async def is_approved(session: AsyncSession, *, user_id: uuid.UUID, site: str) -> bool:
    found = await session.execute(
        select(ApprovedSite.site).where(ApprovedSite.user_id == user_id, ApprovedSite.site == site)
    )
    return found.scalar_one_or_none() is not None


async def approve(session: AsyncSession, *, user_id: uuid.UUID, site: str) -> None:
    if await is_approved(session, user_id=user_id, site=site):
        return
    try:
        async with session.begin_nested():
            session.add(ApprovedSite(user_id=user_id, site=site, created_at=datetime.now(timezone.utc)))
    except IntegrityError:
        pass  # the user's other task saved the same answer first


async def list_for(session: AsyncSession, *, user_id: uuid.UUID) -> Sequence[ApprovedSite]:
    rows = await session.execute(
        select(ApprovedSite).where(ApprovedSite.user_id == user_id).order_by(ApprovedSite.site)
    )
    return rows.scalars().all()


async def remove(session: AsyncSession, *, user_id: uuid.UUID, site: str) -> bool:
    result = await session.execute(
        delete(ApprovedSite).where(ApprovedSite.user_id == user_id, ApprovedSite.site == site)
    )
    return bool(result.rowcount)


__all__ = ["approve", "is_approved", "list_for", "remove"]
