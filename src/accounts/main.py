from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dishka import Provider, Scope, make_async_container, provide
from dishka.integrations.fastapi import FastapiProvider, setup_dishka
from fastapi import FastAPI

from accounts.config import Settings, load_settings
from accounts.infrastructure.database import DatabaseProvider, Pool


class ApplicationProvider(Provider):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings

    @provide(scope=Scope.APP)
    def get_settings(self) -> Settings:
        return self._settings


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or load_settings()
    container = make_async_container(ApplicationProvider(application_settings), DatabaseProvider(), FastapiProvider())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        dishka_container = app.state.dishka_container
        try:
            await dishka_container.get(Pool)
            yield
        finally:
            await dishka_container.close()

    app = FastAPI(title='Personal Accounts', lifespan=lifespan)
    setup_dishka(container=container, app=app)
    return app


app = create_app()
