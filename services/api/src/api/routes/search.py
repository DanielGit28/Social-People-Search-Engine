"""Typeahead and full search (personalized by X-Viewer-Id; anonymous works, unpersonalized)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from api.deps import OptionalViewer
from api.search_service import SearchService

router = APIRouter(prefix="/v1", tags=["search"])


def service(request: Request) -> SearchService:
    c = request.app.state.clients
    return SearchService(c.redis, c.opensearch, request.app.state.settings)


Service = Annotated[SearchService, Depends(service)]


def _shape(result: dict[str, Any], debug: bool, request: Request) -> dict[str, Any]:
    if debug:
        result["trace_id"] = getattr(request.state, "trace_id", None)
        return result
    result.pop("timings", None)
    for item in result["items"]:
        item.pop("score_breakdown", None)
    return result


@router.get("/typeahead")
async def typeahead(
    request: Request,
    svc: Service,
    viewer: OptionalViewer,
    q: Annotated[str, Query(min_length=2, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
    debug: Annotated[int, Query(ge=0, le=1)] = 0,
) -> dict[str, Any]:
    """As-you-type people lookup: prefix, typo-tolerant, accent-insensitive, personalized."""
    return _shape(await svc.typeahead(viewer, q, limit), bool(debug), request)


@router.get("/search")
async def search(
    request: Request,
    svc: Service,
    viewer: OptionalViewer,
    q: Annotated[str, Query(max_length=200)] = "",
    company_id: int | None = None,
    school_id: int | None = None,
    city_id: int | None = None,
    mode: Annotated[str, Query(pattern="^(keyword|hybrid)$")] = "keyword",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    debug: Annotated[int, Query(ge=0, le=1)] = 0,
) -> dict[str, Any]:
    """Full search with filters and cursor pagination. `mode=hybrid` is the S1 stretch goal
    and currently behaves like `keyword`."""
    filters = {"company_id": company_id, "school_id": school_id, "city_id": city_id}
    result = await svc.search(viewer, q, filters, cursor, limit)
    result["mode"] = "keyword"
    return _shape(result, bool(debug), request)
