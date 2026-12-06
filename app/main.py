from __future__ import annotations

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from .database import get_db
from .routers import admin, media, mini


def create_app() -> FastAPI:
    app = FastAPI(
        title='Podcast Guest Confirmation API',
        version='1.0.0',
        description='Guest confirmation token issuing, expiry and state machine write-back for the podcast module.',
    )
    app.include_router(mini.router)
    app.include_router(admin.router)
    app.include_router(media.router)

    @app.get('/healthz', tags=['ops'])
    def healthz(db: Session = Depends(get_db)) -> dict:
        db.execute(text('select 1'))
        return {'status': 'ok', 'database': 'ok'}

    return app


app = create_app()

