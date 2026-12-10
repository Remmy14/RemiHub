"""Private shared Christmas Planner API."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg2 import IntegrityError

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.models import christmas_models as m
from backend.services import christmas_service as service


def require_christmas_access(principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    # require_module_access permits anonymous calls during transition mode; this
    # private router deliberately requires a real, enrolled principal in all modes.
    if principal.role != "admin" and "christmas" not in principal.modules:
        raise HTTPException(403, "Access to module 'christmas' is not authorized")
    return principal


router = APIRouter(prefix="/christmas", tags=["Christmas"],
                   dependencies=[Depends(require_christmas_access)])


def _call(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(409, "Christmas resource conflicts with existing data or references") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _data(value):
    return {"success": True, "data": value}


def _patch(payload):
    return payload.model_dump(exclude_unset=True)


@router.get("/years")
def list_years():
    return _data(_call(service.years))


@router.post("/years", status_code=201)
def create_year(payload: m.YearCreate):
    return _data(_call(service.create_year, payload.year, payload.copy_from_year))


@router.get("/years/{year}/dashboard")
def dashboard(year: int):
    return _data(_call(service.dashboard, year))


@router.get("/years/{year}/children-comparison")
def children_comparison(year: int):
    return _data(_call(service.children_comparison, year))


@router.get("/years/{year}/shopping-list")
def shopping_list(year: int, status: m.GiftStatus | None = None, retailer: str | None = Query(None, max_length=200),
                  recipient_id: UUID | None = None):
    return _data(_call(service.shopping_list, year, status, retailer, recipient_id))


@router.get("/years/{year}/recipients")
def list_recipients(year: int):
    return _data(_call(service.dashboard, year)["recipients"])


@router.post("/years/{year}/recipients", status_code=201)
def create_recipient(year: int, payload: m.RecipientCreate):
    return _data(_call(service.create_recipient, year, payload.model_dump()))


@router.get("/years/{year}/recipients/{recipient_id}")
def get_recipient(year: int, recipient_id: UUID):
    data = _call(service.dashboard, year)
    for item in data["recipients"]:
        if item["id"] == recipient_id:
            return _data(item)
    raise HTTPException(404, "Christmas resource not found")


@router.patch("/years/{year}/recipients/{recipient_id}")
def update_recipient(year: int, recipient_id: UUID, payload: m.RecipientPatch):
    return _data(_call(service.update_recipient, year, recipient_id, _patch(payload)))


@router.delete("/years/{year}/recipients/{recipient_id}", status_code=204)
def delete_recipient(year: int, recipient_id: UUID):
    _call(service.delete_recipient, year, recipient_id)


@router.get("/years/{year}/recipients/{recipient_id}/sections")
def list_sections(year: int, recipient_id: UUID):
    return _data(_call(service.sections, year, recipient_id))


@router.post("/years/{year}/recipients/{recipient_id}/sections", status_code=201)
def create_section(year: int, recipient_id: UUID, payload: m.SectionCreate):
    return _data(_call(service.create_section, year, recipient_id, payload.model_dump()))


@router.patch("/years/{year}/recipients/{recipient_id}/sections/{section_id}")
def update_section(year: int, recipient_id: UUID, section_id: UUID, payload: m.SectionPatch):
    return _data(_call(service.update_section, year, recipient_id, section_id, _patch(payload)))


@router.delete("/years/{year}/recipients/{recipient_id}/sections/{section_id}", status_code=204)
def delete_section(year: int, recipient_id: UUID, section_id: UUID):
    _call(service.delete_section, year, recipient_id, section_id)


@router.get("/years/{year}/gifts")
def list_gifts(year: int, recipient_id: UUID | None = None, section_id: UUID | None = None,
               status: m.GiftStatus | None = None):
    return _data(_call(service.gifts, year, recipient_id, section_id, status))


@router.get("/years/{year}/gifts/{gift_id}")
def get_gift(year: int, gift_id: UUID):
    return _data(_call(service.gift, year, gift_id))


@router.post("/years/{year}/recipients/{recipient_id}/gifts", status_code=201)
def create_gift(year: int, recipient_id: UUID, payload: m.GiftCreate):
    return _data(_call(service.create_gift, year, recipient_id, payload.model_dump()))


@router.patch("/years/{year}/gifts/{gift_id}")
def update_gift(year: int, gift_id: UUID, payload: m.GiftPatch):
    return _data(_call(service.update_gift, year, gift_id, _patch(payload)))


@router.delete("/years/{year}/gifts/{gift_id}", status_code=204)
def delete_gift(year: int, gift_id: UUID):
    _call(service.delete_gift, year, gift_id)
