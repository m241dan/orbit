"""Backend: the agentic loop. Must not depend on any frontend.

Layered, outermost first; each layer may import only the ones below it:

- ``external``: adapters that reach outside the backend (the Claude CLI, processes, git).
- ``application``: the control plane and the workspace hosts, which handle commands and drive
  the ports.
- ``domain``: the rules the application decides by. Pure.
"""

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.browsing import Browsing
from orbit.agent.application.certificate_issuing import (
    CaExists,
    ClientExists,
    ClientRefusal,
    ClientRequest,
    InitRequest,
    Issued,
    NamesHeld,
    NoCertificates,
    ServerRequest,
    init_certificates,
    issue_client_certificate,
    list_certificate_lines,
    renew_server,
)
from orbit.agent.application.container_processes import make_container_scanner
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.credentials import LayeredCredentials
from orbit.agent.application.desk import Agents
from orbit.agent.application.egress_refusals import (
    AddressingRuntime,
    RunAddresses,
    build_refusal_reports,
)
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_parts import HabitatParts, LockHold, build_habitat_parts
from orbit.agent.application.page_fetching import PageFetching
from orbit.agent.application.ports import (
    AgentLauncher,
    CertificateError,
    ChangedPaths,
    CloneFailed,
    ConfigureRegistries,
    ContainerPlace,
    HabitatRuntime,
    KeyType,
    RefusalReports,
    RuntimeFailed,
    SessionStore,
    Spawner,
    SpawnOptions,
    StepRunner,
    StoredSession,
    StoreFailed,
    Workspace,
)
from orbit.agent.application.purge import purge
from orbit.agent.application.recovery import RecoveryFailed
from orbit.agent.application.role_copies import TreeCopies
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.schedules import ScheduleClock
from orbit.agent.application.tool_proxy import McpProxying
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceSource, WorkspaceUnavailable
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.batch_file import (
    PathFacts,
    check_batch,
    drop_repeats,
    list_named_paths,
)
from orbit.agent.domain.bundle_target import BundleExists, UrlNotWss, UrlWithoutBundle
from orbit.agent.domain.certificate_list import certificate_lines
from orbit.agent.domain.certificate_names import list_server_names
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.client_bundle import (
    REMOTE_FILE,
    bundle_directory,
)
from orbit.agent.domain.config import LIMIT_KEYS, OrbitConfig
from orbit.agent.domain.config_errors import INVALID_CONFIG, ConfigError
from orbit.agent.domain.config_report import (
    MAPPED_CELL,
    NEVER_CELL,
    REVIEWED_TASK_CELL,
    ROLE_CELL,
    TASK_CELL,
    ConfigReport,
    Instructions,
    Setting,
    SkillFileText,
    SkillMap,
    UnknownKey,
    config_report,
    key_parts,
    skill_map,
    subtree,
)
from orbit.agent.domain.config_update import InstructionLines, instructions_setting
from orbit.agent.domain.egress import find_remote_host
from orbit.agent.domain.habitat_settings import (
    HabitatSettings,
    ImageSettings,
    find_memory_limit,
    find_runner_socket,
    word_no_runner,
)
from orbit.agent.domain.layers import Layer
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.purging import Purged, PurgeRefused, word_forgotten
from orbit.agent.domain.registries_conf import build_registry_plan
from orbit.agent.domain.remotes import RemoteSettings
from orbit.agent.domain.role_runtimes import runtime_roles
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    MinimumVersion,
    known_runtimes,
    knows_runtime,
    not_on_path,
    refuse_outdated,
)
from orbit.agent.domain.server import (
    LocalTls,
    RunningServer,
    ServerSettings,
    TlsMode,
    suggest_ca_setting,
    suggest_mtls_settings,
)
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.uploads import UPLOADS_DIR
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.domain.workspaces import PathKind
from orbit.agent.external.batch_paths import (
    read_path_facts,
)
from orbit.agent.external.built_in_roles import read_planner_depths
from orbit.agent.external.certificates import (
    CA_DAYS,
    CERTIFICATE_DAYS,
    CertsDir,
)
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.cli_turns import RunnerWiring
from orbit.agent.external.cloner import Cloner
from orbit.agent.external.config_file import (
    read_checks,
    read_config,
    read_config_sources,
)
from orbit.agent.external.config_init import (
    ConfigExists,
    ExistingFile,
    InitResult,
    RolesResult,
    SkillCopy,
    UnknownSkill,
    UpdateResult,
    add_roles,
    add_skills,
    create_user_config,
    init_config,
    init_user_config,
    update_config,
    update_user_config,
)
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.contract_files import CONTRACTS_DIR, ContractFiles
from orbit.agent.external.control_plane import ControlPlaneServer, ListenFailed
from orbit.agent.external.credentials_file import CredentialsFile
from orbit.agent.external.directories import resolve_config_dir, resolve_state_dir
from orbit.agent.external.directory_copies import DirectoryCopies, copies_folder
from orbit.agent.external.directory_lister import DirectoryLister
from orbit.agent.external.environment_credentials import EnvironmentCredentials
from orbit.agent.external.fallback_files import FallbackFiles
from orbit.agent.external.file_names import file_names
from orbit.agent.external.file_uploads import FileUploads, make_uploads
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import GitCoderTree
from orbit.agent.external.identity_homes import IdentityHomes
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.local_zone import LocalZone
from orbit.agent.external.machine import read_machine
from orbit.agent.external.mcp_connectors import TransportConnector
from orbit.agent.external.mcp_host import McpHost
from orbit.agent.external.mcp_http import HttpConnector
from orbit.agent.external.mcp_stdio import StdioConnector, find_mcp_folder
from orbit.agent.external.meminfo import read_available_memory
from orbit.agent.external.page_fetcher import HttpxPageFetcher
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.agent.external.repository import (
    RepositoryUnreadable,
    git_top_level,
    has_git_identity,
    in_git_work_tree,
    list_tracked_files,
    orbit_dir,
    read_origin_url,
)
from orbit.agent.external.run_file import RunFile, ServeLock, running_server
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.runtimes import (
    RUNNERS,
    list_runtime_names,
    read_package_models,
    read_version,
)
from orbit.agent.external.served_workspaces import (
    Configuring,
    HostMaker,
    OpenedWorkspace,
    Opening,
    Restored,
    ServedWorkspace,
    ServedWorkspaces,
    open_workspace,
    top_level,
)
from orbit.agent.external.session_import import ImportBlocked
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.sqlite_store import SqliteStore, WorkspaceStore
from orbit.agent.external.store_startup import OpenedStore, open_workspace_store
from orbit.agent.external.temp_dirs import SystemTempDirs
from orbit.agent.external.tls import LocalDiscoveryUnavailable, TlsError, local_tls, tls_warnings
from orbit.agent.external.token_file import TokenError, TokenFile, TokenOutcome
from orbit.agent.external.usage_api import UsageApi
from orbit.agent.external.user_config import (
    USER_CONFIG_FILE,
    read_habitats,
    read_images,
    read_remotes,
    read_server,
    read_storage,
    read_user_config,
)
from orbit.agent.external.workspace import list_changed_paths, write_workspace_tree
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_purge import StorePurging, forget_workspace, purge_workspace
from orbit.agent.external.workspace_registry import WorkspaceRegistry

__all__ = [
    "CA_DAYS",
    "CERTIFICATE_DAYS",
    "CLAUDE",
    "CONTRACTS_DIR",
    "INVALID_CONFIG",
    "KIRO",
    "LIMIT_KEYS",
    "MAPPED_CELL",
    "NEVER_CELL",
    "REMOTE_FILE",
    "REVIEWED_TASK_CELL",
    "ROLE_CELL",
    "RUNNERS",
    "TASK_CELL",
    "UPLOADS_DIR",
    "USER_CONFIG_FILE",
    "AddressingRuntime",
    "AgentLauncher",
    "Agents",
    "BootstrapSlices",
    "Browsing",
    "BundleExists",
    "CaExists",
    "CertificateError",
    "CertsDir",
    "ChangedPaths",
    "CheckoutCoderTree",
    "ClaudeCliRunner",
    "ClientExists",
    "ClientRefusal",
    "ClientRequest",
    "CloneFailed",
    "Cloner",
    "ConfigError",
    "ConfigExists",
    "ConfigReport",
    "ConfigureRegistries",
    "Configuring",
    "ContainerPlace",
    "ContainerSpawner",
    "ContractFiles",
    "ControlPlane",
    "ControlPlaneServer",
    "CredentialsFile",
    "DirectoryCopies",
    "DirectoryLister",
    "EnvironmentCredentials",
    "ExistingFile",
    "FallbackFiles",
    "FileUploads",
    "GatewayLink",
    "GatewayPolicy",
    "GitCheckouts",
    "GitCoderTree",
    "GitMirror",
    "HabitatCheckouts",
    "HabitatParts",
    "HabitatRuntime",
    "HabitatSettings",
    "HostMaker",
    "HostParts",
    "HttpConnector",
    "HttpxPageFetcher",
    "IdentityHomes",
    "ImageSettings",
    "ImportBlocked",
    "InitRequest",
    "InitResult",
    "InstructionLines",
    "Instructions",
    "Issued",
    "KeyType",
    "KiroAcpRunner",
    "Layer",
    "LayeredCredentials",
    "Limits",
    "ListenFailed",
    "LocalDiscoveryUnavailable",
    "LocalTls",
    "LocalZone",
    "LockHold",
    "McpHost",
    "McpProxying",
    "MinimumVersion",
    "NamesHeld",
    "NoCertificates",
    "OpenedStore",
    "OpenedWorkspace",
    "Opening",
    "OrbitConfig",
    "PageFetching",
    "PathFacts",
    "PathKind",
    "PlaneParts",
    "PurgeRefused",
    "Purged",
    "PypdfReader",
    "RecoveryFailed",
    "RefusalReports",
    "RemoteSettings",
    "RepositoryUnreadable",
    "Restored",
    "Role",
    "RolesResult",
    "RunAddresses",
    "RunFile",
    "RunMounts",
    "RunnerClient",
    "RunnerWiring",
    "RunningServer",
    "RuntimeFailed",
    "ScheduleClock",
    "ServeLock",
    "ServedWorkspace",
    "ServedWorkspaces",
    "ServerRequest",
    "ServerSettings",
    "SessionStore",
    "Setting",
    "Setup",
    "SkillCopy",
    "SkillFileText",
    "SkillMap",
    "SpawnOptions",
    "Spawner",
    "SqliteStore",
    "StdioConnector",
    "StepFailed",
    "StepKilled",
    "StepOutcome",
    "StepPassed",
    "StepRunner",
    "StorageSettings",
    "StoreError",
    "StoreFailed",
    "StorePurging",
    "StoredSession",
    "SystemTempDirs",
    "TlsError",
    "TlsMode",
    "TokenError",
    "TokenFile",
    "TokenOutcome",
    "TransportConnector",
    "TreeCopies",
    "TurnContainers",
    "UnknownKey",
    "UnknownSkill",
    "UpdateResult",
    "UrlNotWss",
    "UrlWithoutBundle",
    "UsageApi",
    "Verification",
    "VerificationStep",
    "Workspace",
    "WorkspaceHost",
    "WorkspaceLock",
    "WorkspaceOwner",
    "WorkspaceRegistry",
    "WorkspaceSource",
    "WorkspaceStore",
    "WorkspaceUnavailable",
    "add_roles",
    "add_skills",
    "build_habitat_parts",
    "build_refusal_reports",
    "build_registry_plan",
    "build_step_runner",
    "bundle_directory",
    "certificate_lines",
    "check_batch",
    "config_report",
    "copies_folder",
    "create_user_config",
    "drop_repeats",
    "file_names",
    "find_mcp_folder",
    "find_memory_limit",
    "find_remote_host",
    "find_runner_socket",
    "forget_workspace",
    "git_top_level",
    "has_git_identity",
    "in_git_work_tree",
    "init_certificates",
    "init_config",
    "init_user_config",
    "instructions_setting",
    "issue_client_certificate",
    "key_parts",
    "known_runtimes",
    "knows_runtime",
    "list_certificate_lines",
    "list_changed_paths",
    "list_named_paths",
    "list_runtime_names",
    "list_server_names",
    "list_tracked_files",
    "local_tls",
    "make_container_scanner",
    "make_uploads",
    "not_on_path",
    "open_workspace",
    "open_workspace_store",
    "orbit_dir",
    "purge",
    "purge_workspace",
    "read_available_memory",
    "read_checks",
    "read_config",
    "read_config_sources",
    "read_habitats",
    "read_images",
    "read_machine",
    "read_origin_url",
    "read_package_models",
    "read_path_facts",
    "read_planner_depths",
    "read_remotes",
    "read_server",
    "read_storage",
    "read_user_config",
    "read_version",
    "refuse_outdated",
    "renew_server",
    "resolve_config_dir",
    "resolve_state_dir",
    "running_server",
    "runtime_roles",
    "skill_map",
    "subtree",
    "suggest_ca_setting",
    "suggest_mtls_settings",
    "tls_warnings",
    "top_level",
    "update_config",
    "update_user_config",
    "word_forgotten",
    "word_no_runner",
    "write_workspace_tree",
]
