from __future__ import annotations

from dataclasses import dataclass

from ..application.services.event_processor import SdlcEventProcessor
from ..application.services.sdlc_service import SdlcService
from ..application.services.task_context import TaskContextComposer
from ..application.services.workflow_service import WorkflowService
from ..config import Settings
from ..domain.catalog import Catalog, storage_identity
from ..domain.errors import ErrorCode, SdlcError
from ..engines.policy_engine import PolicyEngine
from ..engines.practice_engine import PracticeEngine
from ..engines.workflow_engine import WorkflowEngine
from .catalog.binding import ProjectBinding, bound_realm
from .catalog.loader import CatalogLoader
from .database.db import (
    SqlAlchemyUnitOfWork,
    create_database_engine,
    create_schema,
    create_session_factory,
)
from .database.migrations import run_migrations
from .database.realm_guard import claim_storage_realm
from .policy_loader.loader import PolicyLoader
from .repositories.sqlalchemy_repositories import (
    SqlAlchemyAuditRepository,
    SqlAlchemyEvaluationRepository,
    SqlAlchemyEventRepository,
    SqlAlchemyEvidenceRepository,
    SqlAlchemyExperienceRepository,
    SqlAlchemyPracticeRepository,
    SqlAlchemyProjectRepository,
    SqlAlchemySprintRepository,
    SqlAlchemyUserStoryRepository,
    SqlAlchemyWorkflowRepository,
)
from .sddnxp.reader import SddnxpReader
from .workflow.loader import WorkflowInitializer, load_workflow


@dataclass(slots=True)
class ApplicationContainer:
    service: SdlcService
    policy_engine: PolicyEngine
    workflow_service: WorkflowService
    workflow_engine: WorkflowEngine
    event_processor: SdlcEventProcessor
    catalog: Catalog
    task_context: TaskContextComposer


def build_container(
    settings: Settings,
    initialize_schema: bool = True,
    migrate: bool = False,
    *,
    expected_catalog: tuple[str, tuple[str, ...]] | None = None,
) -> ApplicationContainer:
    """Arma la aplicacion: catalogo, marca de ambito, migraciones y servicios.

    El orden es parte del contrato (D-39): un catalogo invalido o mezclado no arranca, y
    la marca de ambito de la base se comprueba antes de migrar o escribir.
    """
    catalog = CatalogLoader(settings.resolved_catalog_paths()).load()
    identity = storage_identity(catalog.realm)
    if expected_catalog is not None and (
        expected_catalog != (identity, catalog.catalog_ids)
        or bound_realm(settings.project_root) not in (None, catalog.realm)
    ):
        raise SdlcError(ErrorCode.REALM_MISMATCH, "El hook no corresponde al catalogo del proyecto")
    database_url = settings.database_url_for(catalog.realm)
    engine = create_database_engine(database_url)
    claim_storage_realm(engine, identity)
    if migrate:
        run_migrations(settings, database_url, identity)
    elif initialize_schema:
        create_schema(engine)
    factory = create_session_factory(engine)
    unit_of_work = SqlAlchemyUnitOfWork(factory)
    projects = SqlAlchemyProjectRepository(factory)
    workflow_repository = SqlAlchemyWorkflowRepository(factory)
    default_workflow = WorkflowInitializer(workflow_repository, projects, unit_of_work).install(
        load_workflow(settings.resolve_path(settings.workflow_template_path))
    )
    policies = PolicyLoader(settings.resolved_policy_paths()).load()
    policy_engine = PolicyEngine(policies)
    practice_repository = SqlAlchemyPracticeRepository(factory)
    practice_engine = PracticeEngine(practice_repository.list(include_unapproved=True))
    workflow_engine = WorkflowEngine()
    audit_repository = SqlAlchemyAuditRepository(factory)
    event_repository = SqlAlchemyEventRepository(factory)
    service = SdlcService(
        projects=projects,
        sprints=SqlAlchemySprintRepository(factory),
        stories=SqlAlchemyUserStoryRepository(factory),
        experiences=SqlAlchemyExperienceRepository(factory),
        evidences=SqlAlchemyEvidenceRepository(factory),
        evaluations=SqlAlchemyEvaluationRepository(factory),
        policy_engine=policy_engine,
        practices=practice_repository,
        practice_engine=practice_engine,
        workflows=workflow_repository,
        workflow_engine=workflow_engine,
        audits=audit_repository,
        default_workflow_id=default_workflow.id,
    )
    # Se inyecta aparte para mantener el constructor en el limite de parametros (S107).
    service.unit_of_work = unit_of_work
    workflow_service = WorkflowService(workflow_repository, projects, unit_of_work)
    return ApplicationContainer(
        service=service,
        policy_engine=policy_engine,
        workflow_service=workflow_service,
        workflow_engine=workflow_engine,
        event_processor=SdlcEventProcessor(
            service,
            event_repository,
            audit_repository,
            SddnxpReader(settings.project_root),
            unit_of_work,
        ),
        catalog=catalog,
        # SPEC-014: la vinculacion se lee solo del proyecto de la instancia (D-43).
        task_context=TaskContextComposer(
            service, workflow_service, catalog, ProjectBinding(settings.project_root)
        ),
    )
