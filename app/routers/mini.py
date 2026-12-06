from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..schemas import ConfirmationOut, SubmitOut, SubmitRequest
from ..services import confirmations as service

router = APIRouter(prefix='/api/mini/podcast', tags=['mini-confirmations'])


def _http_error(exc: service.ConfirmationError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={'code': exc.code, 'message': str(exc)},
    )


@router.get('/confirmations/{token}', response_model=ConfirmationOut)
def read_confirmation(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        confirmation, guest, episode = service.get_for_read(db, token)
        base_url = get_settings().public_base_url or str(request.base_url).rstrip('/')
        return service.get_detail(db, confirmation, guest, episode, base_url)
    except service.ConfirmationError as exc:
        raise _http_error(exc) from exc


@router.post('/confirmations/{token}', response_model=SubmitOut)
def submit_confirmation(
    token: str,
    body: SubmitRequest,
    db: Session = Depends(get_db),
):
    try:
        return service.submit_response(
            db,
            token,
            item_results=body.item_results.model_dump(),
            comment=body.comment,
        )
    except service.ConfirmationError as exc:
        raise _http_error(exc) from exc
