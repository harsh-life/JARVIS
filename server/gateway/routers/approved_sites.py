"""The caller's own "ask once" answers (docs/DECISION_REGISTER.md HARD-AI-4).

* `GET /api/v1/approved-sites` lists the sites JARVIS may read without asking;
* `DELETE /api/v1/approved-sites?site=` goes back to asking every time, from the
  next request on, in running tasks too.

Nothing here adds a site: that happens only by approving a request for it.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from server.capabilities import approved_sites
from server.gateway.deps import get_audit_logger, get_db_session, get_principal
from server.gateway.errors import AppError
from server.security.audit import AuditLogger
from server.security.events import AuditAction
from shared.schemas.authorization import Principal
from shared.schemas.enums import AuditActor, AuditResult
from shared.schemas.errors import ErrorCode

router = APIRouter(tags=["approved-sites"])


class ApprovedSiteView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site: str
    created_at: datetime


class ApprovedSiteList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ApprovedSiteView]


@router.get("/approved-sites", response_model=ApprovedSiteList)
async def list_approved_sites(
    session: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
) -> ApprovedSiteList:
    rows = await approved_sites.list_for(session, user_id=principal.user_id)
    return ApprovedSiteList(items=[ApprovedSiteView(site=r.site, created_at=r.created_at) for r in rows])


@router.delete("/approved-sites", status_code=status.HTTP_204_NO_CONTENT)
async def remove_approved_site(
    site: str = Query(min_length=1, max_length=300),
    session: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
    audit: AuditLogger = Depends(get_audit_logger),
) -> Response:
    if not await approved_sites.remove(session, user_id=principal.user_id, site=site):
        raise AppError(ErrorCode.NOT_FOUND, "not found")
    await audit.record(
        actor=AuditActor.USER, action=AuditAction.CAPABILITY_REVOKED, resource="approved_site",
        result=AuditResult.SUCCESS, user_id=principal.user_id, device_id=principal.device_id,
        session_id=principal.session_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
