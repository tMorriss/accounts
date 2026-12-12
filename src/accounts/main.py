from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dishka import make_async_container
from dishka.integrations.fastapi import FastapiProvider, setup_dishka
from fastapi import FastAPI

from accounts.config import Settings, load_settings
from accounts.infrastructure.database import Database
from accounts.infrastructure.di import ApplicationProvider, DatabaseProvider, SessionProvider


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or load_settings()
    container = make_async_container(ApplicationProvider(application_settings), DatabaseProvider(), SessionProvider(), FastapiProvider())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        dishka_container = app.state.dishka_container
        try:
            await dishka_container.get(Database)
            yield
        finally:
            await dishka_container.close()

    app = FastAPI(title='Personal Accounts', lifespan=lifespan)
    setup_dishka(container=container, app=app)
    return app


app = create_app()
