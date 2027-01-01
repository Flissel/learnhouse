from fastapi import APIRouter

from src.core.learning_mode import is_local_learning_mode_enabled


def mount_local_learning_bootstrap(target_router: APIRouter) -> bool:
    if not is_local_learning_mode_enabled():
        return False

    from src.routers.learning import bootstrap
    from src.routers.learning import freigabe
    from src.routers.learning import gespraech
    from src.routers.learning import kursseite
    from src.routers.learning import kursverwaltung
    from src.routers.learning import practice
    from src.routers.learning import service
    from src.routers.learning import verwaltung

    target_router.include_router(
        bootstrap.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        service.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        practice.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        verwaltung.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        kursverwaltung.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        kursseite.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        gespraech.router,
        prefix="/learning",
        tags=["learning"],
    )
    target_router.include_router(
        freigabe.router,
        prefix="/learning",
        tags=["learning"],
    )
    return True
