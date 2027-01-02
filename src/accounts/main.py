from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from logging import Formatter, StreamHandler, getLogger
from pathlib import Path

from dishka import make_async_container
from dishka.integrations.fastapi import FastapiProvider, setup_dishka
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from accounts.config import Settings, load_settings
from accounts.infrastructure.database import Database
from accounts.infrastructure.di import (
    ApplicationProvider,
    ChallengeProvider,
    CleanupProvider,
    CredentialProvider,
    DatabaseProvider,
    SessionProvider,
    WebAuthnProvider,
)
from accounts.web.dependencies import PageLoginRequired, redirect_to_login
from accounts.web.routes.authentication import router as authentication_router
from accounts.web.routes.credentials import router as credentials_router
from accounts.web.routes.pages import router as pages_router
from accounts.web.routes.registration import router as registration_router
from accounts.web.routes.sessions import router as sessions_router


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or load_settings()
    container = make_async_container(
        ApplicationProvider(application_settings),
        DatabaseProvider(),
        CleanupProvider(),
        SessionProvider(),
        ChallengeProvider(),
        CredentialProvider(),
        WebAuthnProvider(),
        FastapiProvider(),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        dishka_container = app.state.dishka_container
        logger = getLogger('accounts')
        handler = StreamHandler()
        handler.setFormatter(Formatter('%(levelname)s: %(name)s:%(lineno)d: %(message)s'))
        logger.addHandler(handler)
        try:
            await dishka_container.get(Database)
            yield
        finally:
            logger.removeHandler(handler)
            await dishka_container.close()

    app = FastAPI(title='Personal Accounts', lifespan=lifespan)
    app.add_exception_handler(PageLoginRequired, redirect_to_login)
    app.include_router(pages_router)
    app.include_router(authentication_router)
    app.include_router(registration_router)
    app.include_router(credentials_router)
    app.include_router(sessions_router)
    app.mount('/static', StaticFiles(directory=Path(__file__).with_name('static')), name='static')
    setup_dishka(container=container, app=app)
    return app


app = create_app()
