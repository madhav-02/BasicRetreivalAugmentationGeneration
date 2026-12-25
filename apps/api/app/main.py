from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy.ext.asyncio import create_async_engine

from app.jobs import job_app
from app.logins import confirmed_user
from app.logs import configure_logging
from app.request_log import RequestLogMiddleware
from app.routes import ask, auth, auth_google, conversations, documents, health, traces
from app.security import LocalOnlyMiddleware
from app.settings import get_settings

configure_logging("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_async_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 3},
    )
    app.state.engine = engine
    # Opened so uploads can queue indexing jobs for the worker.
    async with job_app.open_async():
        yield
    await engine.dispose()


app = FastAPI(title="RAG API", lifespan=lifespan)
app.add_middleware(LocalOnlyMiddleware)
# Added last, so it runs first and also sees the requests that are refused.
app.add_middleware(RequestLogMiddleware)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(auth_google.router)
# Everything else needs a login and a confirmed email, checked before the request is looked at.
for router in (documents.router, ask.router, conversations.router, traces.router):
    app.include_router(router, dependencies=[Depends(confirmed_user)])
