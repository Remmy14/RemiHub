
import os
from pathlib import Path
from dotenv import load_dotenv

_qa_preflight_env_file = os.environ.get("REMIHUB_ENV_FILE")
_qa_default_env_file = Path(__file__).resolve().parents[1] / "config" / "remihub.env"
if _qa_preflight_env_file == os.devnull:
    # An explicit /dev/null disables dotenv loading in the service environment.
    pass
elif _qa_preflight_env_file:
    if not Path(_qa_preflight_env_file).is_file():
        raise RuntimeError("Configured environment file is unavailable")
    load_dotenv(_qa_preflight_env_file, override=False)
elif _qa_default_env_file.is_file():
    load_dotenv(_qa_default_env_file, override=False)

from backend.core.qa_isolation import preflight_qa_database

preflight_qa_database()

# Python Imports
import asyncio
from contextlib import asynccontextmanager
from dotenv import load_dotenv
import logging
import os
from pathlib import Path
import threading

# 3rd Party Imports
from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles

# Local Imports
from backend.services.race import race_service
from backend.services import adventures_media, drink_tracker_media, fitness_challenges_media, landing_page_settings_service
from backend.config import resolve_environment_file_path
from backend.core.auth import (
    AuthMode,
    get_auth_mode,
    get_current_principal,
    require_module_access,
)
from backend.database.database import config as database_config, get_db_conn, put_db_conn
from backend.core.qa_isolation import QARouteBoundary, validate_qa_runtime
from backend.routers import (
        agent_proxy,
        app_update,
        auth,
        landing_page_settings,
        codex_quota_alert_settings,
        auto_logins,
        autographs,
        fieldwatch,
        fitness,
        fitness_challenges,
        finance,
        health,
        notifications,
        portal_preferences,
        plex,
        pool,
        race,
        rh_storage,
        speedtest,
        weather,
        weightlifting,
        kids_investing,
        mead,
        spotify,
        vehicles,
        blue_jackets,
        adventures,
        christmas,
        drink_tracker,
        humidor,
    )
from backend.tasks import (
        swimming_pool_monitor,
        plex_dl_monitor,
        notification_worker,
        fitness_notification_worker,
        field_status_watcher,
        # jury_watch,
        speed_test_worker,
        weather_monitor,
        finance_worker,
        kids_investing_worker,
        mead_task_worker,
        blue_jackets_worker,
    )

TEST_MODE = False
logger = logging.getLogger("remihub.main")

# Add the main directory to the path for some reason
BASE_DIR = Path(__file__).resolve().parent.parent  # /opt/remihub
STATIC_DIR = BASE_DIR / 'backend' / 'static'
WEB_DIST_DIR = BASE_DIR / 'frontend-web' / 'dist'
WEB_ASSETS_DIR = WEB_DIST_DIR / 'assets'
WEB_MODULE_ICONS_DIR = WEB_DIST_DIR / 'module-icons'

# Load environment variables
_ENV_PATH = resolve_environment_file_path()

load_dotenv(dotenv_path=_ENV_PATH, override=False)

# Define the lifespan of the app
@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_qa_runtime(database_config)
    auth_mode = get_auth_mode()
    logger.info("RemiHub API authentication mode: %s", auth_mode.value)
    if auth_mode is AuthMode.TRANSITION:
        logger.warning(
            "API authentication is in transition mode; requests without credentials are still permitted"
        )

    # Start background tasks
    adventures_cleanup_task = None
    drink_tracker_cleanup_task = None
    challenges_cleanup_task = None
    background_tasks_enabled = os.environ.get("REMIHUB_ENABLE_BACKGROUND_TASKS", "true").strip().lower() not in {"0", "false", "no", "off"}
    if not TEST_MODE and background_tasks_enabled:
        adventures_cleanup_task = asyncio.create_task(adventures_media.cleanup_loop())
        drink_tracker_cleanup_task = asyncio.create_task(drink_tracker_media.cleanup_loop())
        challenges_cleanup_task = asyncio.create_task(fitness_challenges_media.cleanup_loop())
        # 1 - Kick off our Race Day family pool monitor
        asyncio.create_task(race_service.update_leaderboard_loop())

        threads = [
            notification_worker.run_notification_worker,
            fitness_notification_worker.run_fitness_notification_worker,
            swimming_pool_monitor.run_pool_monitor,
            plex_dl_monitor.main,
            field_status_watcher.run_monitor,
            # jury_watch.run_monitor,
            speed_test_worker.run_monitor,
            weather_monitor.run_weather_monitor,
            finance_worker.run_finance_worker,
            kids_investing_worker.run_kids_investing_worker,
            mead_task_worker.run_mead_task_worker,
            blue_jackets_worker.run_blue_jackets_worker,
        ]

        # 0 - Kick off the Threads
        for thread in threads:
            threading.Thread(target=thread, daemon=True).start()

    yield
    if adventures_cleanup_task is not None:
        adventures_cleanup_task.cancel()
        try:
            await adventures_cleanup_task
        except asyncio.CancelledError:
            pass
    if drink_tracker_cleanup_task is not None:
        drink_tracker_cleanup_task.cancel()
        try:
            await drink_tracker_cleanup_task
        except asyncio.CancelledError:
            pass
    if challenges_cleanup_task is not None:
        challenges_cleanup_task.cancel()
        try:
            await challenges_cleanup_task
        except asyncio.CancelledError:
            pass

# Create the API and add the routers
app = FastAPI(lifespan=lifespan)
app.add_middleware(QARouteBoundary)

# Authentication verification has its own strict dependency so it remains
# testable while the rest of the API is temporarily in transition mode.
app.include_router(auth.router)
app.include_router(landing_page_settings.router)
app.include_router(codex_quota_alert_settings.router)

# The Agent implementation runs independently; this authenticated proxy
# preserves the portal API contract while enforcing admin access here.
app.include_router(agent_proxy.router)

# Infrastructure health is always strict and administrator-only. Register it
# before the web Health SPA fallback so /health/services remains an API route.
app.include_router(health.router)

# Race API authorization is explicit at the endpoint level. Public Race Day
# reads remain open while administrative operations require administrator auth.
app.include_router(race.router)

# Every other legacy application router participates in the authentication
# cutover. Transition mode keeps the currently installed Android app working;
# required mode rejects requests that do not carry a valid Firebase ID token.
module_protected_routers = [
    (pool.router, "pool"),
    (plex.router, "plex"),
    (fieldwatch.router, "fieldwatch"),
    (auto_logins.router, "auto_logins"),
    (speedtest.router, "speedtest"),
    (autographs.router, "autographs"),
    (weather.router, "weather"),
    (rh_storage.router, "rh_storage"),
    (fitness.router, "fitness"),
    (fitness_challenges.router, "fitness_challenges"),
    (finance.router, "finance"),
    (kids_investing.router, "kids_investing"),
    (mead.router, "mead"),
    (weightlifting.router, "weightlifting"),
    (spotify.router, "spotify"),
    (vehicles.router, "vehicles"),
    (blue_jackets.router, "blue_jackets"),
    (adventures.router, "adventures"),
    (drink_tracker.router, "drink_tracker"),
    (humidor.router, "humidor"),
    (christmas.router, "christmas"),
]

authenticated_shared_routers = [notifications.router, app_update.router, portal_preferences.router]

for router, module_key in module_protected_routers:
    app.include_router(
        router,
        dependencies=[
            Depends(get_current_principal),
            Depends(require_module_access(module_key)),
        ],
    )

for router in authenticated_shared_routers:
    app.include_router(
        router,
        dependencies=[Depends(get_current_principal)],
    )

# Allow connections from anywhere
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://192.168.1.106:5173"],  # Allows connections from React server to restrict
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static assets and the web bundle are generated or runtime-managed files and
# may not exist in a clean development worktree. Defer the directory check
# until the mount is requested; deployment validation still verifies them.
app.mount(
    '/static',
    StaticFiles(directory=str(STATIC_DIR), check_dir=False),
    name='static',
)

app.mount(
    '/assets',
    StaticFiles(directory=str(WEB_ASSETS_DIR), check_dir=False),
    name='web-assets',
)

app.mount(
    '/module-icons',
    StaticFiles(directory=str(WEB_MODULE_ICONS_DIR), check_dir=False),
    name='web-module-icons',
)


def serve_web_index():
    return FileResponse(WEB_DIST_DIR / "index.html")


# Serve React pages for public Race and private portal routes.
@app.get("/", include_in_schema=False)
def serve_portal_root():
    try:
        settings = landing_page_settings_service.get_settings()
    except Exception:
        logger.exception("Unable to read landing page settings; using visible public links")
        settings = landing_page_settings_service.DEFAULT_SETTINGS

    # Only constant boolean values enter this tag. The rest of the built SPA
    # remains unchanged and the administrator settings API stays private.
    visibility = (
        '<meta id="landing-page-settings" '
        f'data-show-race-center="{str(settings["show_race_center"]).lower()}" '
        f'data-show-race-draft="{str(settings["show_race_draft"]).lower()}" />'
    )
    page = (WEB_DIST_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        page.replace("</head>", f"{visibility}</head>", 1),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/race/draft", include_in_schema=False)
@app.get("/race/draft/{full_path:path}", include_in_schema=False)
async def serve_race_draft(full_path: str = ""):
    return serve_web_index()

@app.get("/storage", include_in_schema=False)
@app.get("/storage/{full_path:path}", include_in_schema=False)
async def serve_storage_status(full_path: str = ""):
    return serve_web_index()


@app.get("/agent", include_in_schema=False)
@app.get("/agent/{full_path:path}", include_in_schema=False)
async def serve_agent_portal(full_path: str = ""):
    return serve_web_index()


@app.get("/health", include_in_schema=False)
@app.get("/health/{full_path:path}", include_in_schema=False)
async def serve_health_portal(full_path: str = ""):
    return serve_web_index()


@app.get("/portal", include_in_schema=False)
@app.get("/portal/{full_path:path}", include_in_schema=False)
async def serve_portal(full_path: str = ""):
    return serve_web_index()


@app.get("/favicon.png", include_in_schema=False)
async def web_favicon():
    return FileResponse(WEB_DIST_DIR / "favicon.png")


@app.get("/remihub-favicon.svg", include_in_schema=False)
async def web_portal_favicon():
    return FileResponse(WEB_DIST_DIR / "remihub-favicon.svg")

app.mount(
    '/race',
    StaticFiles(directory=str(WEB_DIST_DIR), html=True, check_dir=False),
    name='race',
)

def db_dependency():
    conn = get_db_conn()
    try:
        yield conn
    finally:
        put_db_conn(conn)

@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)  # No Content


if __name__ == '__main__':
    pass
