#!/usr/bin/env python3
"""Shared helpers for workspace-scoped Software Factory runtime metadata."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import factory_release

FACTORY_DIRNAME = ".copilot/softwareFactoryVscode"
TMP_SUBPATH = Path(FACTORY_DIRNAME) / ".tmp"
RUNTIME_MANIFEST_FILENAME = "runtime-manifest.json"
REGISTRY_FILENAME = "workspace-registry.json"
REGISTRY_VERSION = 1
DEFAULT_WORKSPACE_FILENAME = "software-factory.code-workspace"
WORKSPACE_TEMPLATE_FILENAME = "workspace.code-workspace.template"
PORT_BLOCK_STRIDE = 100
DEFAULT_COMPOSE_PROJECT_PREFIX_MAX = 40
DEFAULT_WORKSPACE_FOLDERS = [
    {"name": "Host Project (Root)", "path": "."},
    {"name": "AI Agent Factory", "path": FACTORY_DIRNAME},
]
MANAGED_TMP_SUBDIRS = (
    "agent-script-runs",
    "mcp-docker-compose",
    "mcp-test-runner",
    "mcp-github-ops",
    "mcp-offline-docs",
)

PORT_LAYOUT: dict[str, int] = {
    "PORT_CONTEXT7": 3010,
    "PORT_BASH": 3011,
    "PORT_FS": 3012,
    "PORT_GIT": 3013,
    "PORT_SEARCH": 3014,
    "PORT_TEST": 3015,
    "PORT_COMPOSE": 3016,
    "PORT_DOCS": 3017,
    "PORT_GITHUB": 3018,
    "MEMORY_MCP_PORT": 3030,
    "AGENT_BUS_PORT": 3031,
    "APPROVAL_GATE_PORT": 8001,
    "PORT_TUI": 9090,
    "MOCK_LLM_PORT": 9091,
}

SHARED_SERVICE_MODE_ENV_KEY = "FACTORY_SHARED_SERVICE_MODE"
PER_WORKSPACE_TOPOLOGY_MODE = "per-workspace"
SHARED_TOPOLOGY_MODE = "shared"
RUNTIME_MODE_ENV_KEY = "FACTORY_RUNTIME_MODE"
DEVELOPMENT_RUNTIME_MODE = "development"
PRODUCTION_RUNTIME_MODE = "production"
HOST_UID_ENV_KEY = "FACTORY_HOST_UID"
HOST_GID_ENV_KEY = "FACTORY_HOST_GID"
TENANCY_MODE_ENV_KEY = "FACTORY_TENANCY_MODE"
COMPATIBILITY_TENANCY_MODE = "compatibility"
PROMOTED_SHARED_TENANCY_MODE = "shared"
WORKSPACE_ID_HEADER = "X-Workspace-ID"
SHARED_SERVICE_URL_ENV_KEYS: dict[str, str] = {
    "mcp-memory": "FACTORY_SHARED_MEMORY_URL",
    "mcp-agent-bus": "FACTORY_SHARED_AGENT_BUS_URL",
    "approval-gate": "FACTORY_SHARED_APPROVAL_GATE_URL",
}
PROMOTABLE_SHARED_SERVICES = set(SHARED_SERVICE_URL_ENV_KEYS)

MCP_SERVER_PORT_KEYS: dict[str, str] = {
    "context7": "PORT_CONTEXT7",
    "bashGateway": "PORT_BASH",
    "git": "PORT_FS",
    "search": "PORT_GIT",
    "filesystem": "PORT_SEARCH",
    "dockerCompose": "PORT_COMPOSE",
    "testRunner": "PORT_TEST",
    "offlineDocs": "PORT_DOCS",
    "githubOps": "PORT_GITHUB",
}

RUNTIME_SERVICE_CONTRACT: dict[str, dict[str, Any]] = {
    "mock-llm-gateway": {
        "port_key": "MOCK_LLM_PORT",
        "health_path": "/admin/mocks",
        "require_healthy_status": True,
        "allow_http_error": False,
        "scope": "workspace-scoped",
    },
    "mcp-memory": {
        "port_key": "MEMORY_MCP_PORT",
        "health_path": "/mcp",
        "require_healthy_status": True,
        "allow_http_error": True,
        "scope": "candidate-shared",
    },
    "mcp-agent-bus": {
        "port_key": "AGENT_BUS_PORT",
        "health_path": "/mcp",
        "require_healthy_status": True,
        "allow_http_error": True,
        "scope": "candidate-shared",
    },
    "approval-gate": {
        "port_key": "APPROVAL_GATE_PORT",
        "health_path": "/health",
        "require_healthy_status": True,
        "allow_http_error": False,
        "scope": "candidate-shared",
    },
    "agent-worker": {
        "port_key": "",
        "health_path": "",
        "require_healthy_status": True,
        "allow_http_error": False,
        "scope": "workspace-scoped",
    },
}

HEALTH_ENDPOINTS: dict[str, tuple[str, str]] = {
    service_name: (str(metadata["port_key"]), str(metadata["health_path"]))
    for service_name, metadata in RUNTIME_SERVICE_CONTRACT.items()
    if metadata.get("port_key") and metadata.get("health_path")
}

WORKSPACE_SCOPED_SERVICES = {
    "context7",
    "bashGateway",
    "git",
    "search",
    "filesystem",
    "dockerCompose",
    "testRunner",
    "offlineDocs",
    "githubOps",
    "agent-worker",
}

CANDIDATE_SHARED_SERVICES = {
    service_name
    for service_name, metadata in RUNTIME_SERVICE_CONTRACT.items()
    if metadata.get("scope") == "candidate-shared"
}

MANAGED_ENV_KEYS = [
    "TARGET_WORKSPACE_PATH",
    "PROJECT_WORKSPACE_ID",
    "COMPOSE_PROJECT_NAME",
    "FACTORY_DIR",
    "FACTORY_DATA_DIR",
    HOST_UID_ENV_KEY,
    HOST_GID_ENV_KEY,
    "FACTORY_INSTANCE_ID",
    "FACTORY_PORT_INDEX",
    RUNTIME_MODE_ENV_KEY,
    "FACTORY_GIT_REMOTE_TRANSPORT",
    "FACTORY_GIT_SIGNING_PRIORITY",
    *PORT_LAYOUT.keys(),
]

SELECTION_LEASE_METADATA_KEYS = (
    "activity_lease_present",
    "activity_lease_holder",
    "activity_lease_renewed_at",
    "activity_lease_expires_at",
    "execution_lease_present",
    "execution_lease_holder",
    "execution_lease_renewed_at",
    "execution_lease_expires_at",
)


@dataclass(frozen=True)
class WorkspaceRuntimeConfig:
    target_dir: Path
    factory_dir: Path
    workspace_file: str
    workspace_file_path: Path
    runtime_manifest_path: Path
    project_workspace_id: str
    factory_instance_id: str
    compose_project_name: str
    port_index: int
    env_values: dict[str, str]
    ports: dict[str, int]
    runtime_mode: str
    shared_service_mode: str
    shared_service_urls: dict[str, str]
    mcp_server_urls: dict[str, str]
    workspace_settings: dict[str, Any]


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=str(path.parent), delete=False
    ) as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
        temp_path = Path(handle.name)
    temp_path.replace(path)


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value
    return values


def write_env_file(path: Path, values: dict[str, str]) -> None:
    lines = [f"{key}={value}" for key, value in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _resolve_host_posix_id(getter_name: str) -> str:
    getter = getattr(os, getter_name, None)
    if not callable(getter):
        return "0"
    try:
        return str(int(getter()))
    except (OSError, TypeError, ValueError):
        return "0"


def current_host_uid() -> str:
    return _resolve_host_posix_id("getuid")


def current_host_gid() -> str:
    return _resolve_host_posix_id("getgid")


def slugify_identifier(value: str) -> str:
    lowered = value.strip().lower()
    slug = "".join(ch if ch.isalnum() else "-" for ch in lowered)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-") or "workspace"


def default_registry_path() -> Path:
    override = os.environ.get("SOFTWARE_FACTORY_REGISTRY_PATH", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    xdg_state_home = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg_state_home:
        base_dir = Path(xdg_state_home).expanduser().resolve()
    else:
        base_dir = (Path.home() / ".local" / "state").resolve()

    return base_dir / "softwareFactoryVscode" / REGISTRY_FILENAME


def load_registry(registry_path: Path | None = None) -> dict[str, Any]:
    path = registry_path or default_registry_path()
    if not path.exists():
        return {
            "version": REGISTRY_VERSION,
            "active_workspace": "",
            "workspaces": {},
            "updated_at": utc_now_iso(),
        }

    data = load_json(path)
    if not isinstance(data, dict):
        return {
            "version": REGISTRY_VERSION,
            "active_workspace": "",
            "workspaces": {},
            "updated_at": utc_now_iso(),
        }

    data.setdefault("version", REGISTRY_VERSION)
    data.setdefault("active_workspace", "")
    data.setdefault("workspaces", {})
    data.setdefault("updated_at", utc_now_iso())
    if not isinstance(data["workspaces"], dict):
        data["workspaces"] = {}
    return data


def save_registry(data: dict[str, Any], registry_path: Path | None = None) -> Path:
    path = registry_path or default_registry_path()
    data = dict(data)
    data["version"] = REGISTRY_VERSION
    data["updated_at"] = utc_now_iso()
    write_json_atomic(path, data)
    return path


def build_port_values(port_index: int) -> dict[str, int]:
    offset = port_index * PORT_BLOCK_STRIDE
    return {key: default + offset for key, default in PORT_LAYOUT.items()}


def infer_port_index_from_ports(ports: dict[str, int]) -> int | None:
    for key, default in PORT_LAYOUT.items():
        value = ports.get(key)
        if not isinstance(value, int):
            continue
        offset = value - default
        if offset >= 0 and offset % PORT_BLOCK_STRIDE == 0:
            return offset // PORT_BLOCK_STRIDE
    return None


def ports_conflict(left: dict[str, int], right: dict[str, int]) -> bool:
    return bool(set(left.values()) & set(right.values()))


def can_bind_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def ports_available(ports: dict[str, int]) -> bool:
    return all(can_bind_port(port) for port in ports.values())


def derive_instance_id(target_dir: Path) -> str:
    digest = hashlib.sha1(str(target_dir).encode("utf-8")).hexdigest()[:12]
    return f"factory-{digest}"


def default_compose_project_name(
    project_workspace_id: str, factory_instance_id: str
) -> str:
    workspace_slug = slugify_identifier(project_workspace_id)
    workspace_prefix = (
        workspace_slug[:DEFAULT_COMPOSE_PROJECT_PREFIX_MAX].rstrip("-") or "workspace"
    )
    instance_slug = slugify_identifier(factory_instance_id)
    instance_suffix = instance_slug.removeprefix("factory-") or instance_slug
    if not instance_suffix:
        instance_suffix = hashlib.sha1(factory_instance_id.encode("utf-8")).hexdigest()[
            :12
        ]
    return f"factory_{workspace_prefix}-{instance_suffix[:12]}"


def build_mcp_server_urls(ports: dict[str, int]) -> dict[str, str]:
    return {
        server_name: f"http://127.0.0.1:{ports[port_key]}/mcp"
        for server_name, port_key in MCP_SERVER_PORT_KEYS.items()
    }


def build_health_urls(ports: dict[str, int]) -> dict[str, str]:
    return {
        service_name: f"http://127.0.0.1:{ports[port_key]}{path}"
        for service_name, (port_key, path) in HEALTH_ENDPOINTS.items()
    }


def normalize_shared_service_mode(raw_value: str | None) -> str:
    normalized = str(raw_value or "").strip().lower()
    if normalized in {"", PER_WORKSPACE_TOPOLOGY_MODE, "workspace", "local"}:
        return PER_WORKSPACE_TOPOLOGY_MODE
    if normalized in {SHARED_TOPOLOGY_MODE, "external-shared", "promoted-shared"}:
        return SHARED_TOPOLOGY_MODE
    return PER_WORKSPACE_TOPOLOGY_MODE


def normalize_runtime_mode(raw_value: str | None) -> str:
    normalized = str(raw_value or "").strip().lower()
    if normalized in {"", DEVELOPMENT_RUNTIME_MODE, "dev", "local"}:
        return DEVELOPMENT_RUNTIME_MODE
    if normalized in {PRODUCTION_RUNTIME_MODE, "prod"}:
        return PRODUCTION_RUNTIME_MODE
    return DEVELOPMENT_RUNTIME_MODE


def normalize_tenancy_mode(raw_value: str | None) -> str:
    normalized = str(raw_value or "").strip().lower()
    if normalized in {
        "",
        COMPATIBILITY_TENANCY_MODE,
        "compat",
        PER_WORKSPACE_TOPOLOGY_MODE,
    }:
        return COMPATIBILITY_TENANCY_MODE
    if normalized in {PROMOTED_SHARED_TENANCY_MODE, "promoted-shared", "strict"}:
        return PROMOTED_SHARED_TENANCY_MODE
    return COMPATIBILITY_TENANCY_MODE


def build_service_probe_url(discovery_url: str, health_path: str) -> str:
    normalized_url = discovery_url.strip().rstrip("/")
    if not normalized_url:
        return ""
    normalized_path = health_path.strip()
    if not normalized_path:
        return normalized_url
    if normalized_url.endswith(normalized_path):
        return normalized_url
    return f"{normalized_url}{normalized_path}"


def build_runtime_topology(config: WorkspaceRuntimeConfig) -> dict[str, Any]:
    local_health_urls = build_health_urls(config.ports)
    services: dict[str, dict[str, Any]] = {}

    for service_name, metadata in RUNTIME_SERVICE_CONTRACT.items():
        architectural_scope = str(metadata.get("scope", "workspace-scoped"))
        topology_mode = PER_WORKSPACE_TOPOLOGY_MODE
        if (
            config.shared_service_mode == SHARED_TOPOLOGY_MODE
            and service_name in PROMOTABLE_SHARED_SERVICES
        ):
            topology_mode = SHARED_TOPOLOGY_MODE

        workspace_owned = topology_mode != SHARED_TOPOLOGY_MODE
        shared_service_env_key = SHARED_SERVICE_URL_ENV_KEYS.get(service_name, "")
        discovery_url = (
            local_health_urls.get(service_name, "")
            if workspace_owned
            else config.shared_service_urls.get(service_name, "").strip()
        )
        services[service_name] = {
            "scope": architectural_scope,
            "topology_mode": topology_mode,
            "workspace_owned": workspace_owned,
            "launch_scope": (
                "workspace-compose" if workspace_owned else "external-shared"
            ),
            "discovery_url": discovery_url,
            "probe_url": build_service_probe_url(
                discovery_url, str(metadata.get("health_path", ""))
            ),
            "configured_via": (
                str(metadata.get("port_key", ""))
                if workspace_owned
                else shared_service_env_key
            ),
            "shared_service_env_key": shared_service_env_key,
        }

    return {
        "mode": config.shared_service_mode,
        "runtime_mode": config.runtime_mode,
        "services": services,
    }


def build_shared_mode_diagnostics(config: WorkspaceRuntimeConfig) -> dict[str, Any]:
    shared_mode_configured = config.shared_service_mode == SHARED_TOPOLOGY_MODE
    tenant_identity_mode = normalize_tenancy_mode(
        config.env_values.get(TENANCY_MODE_ENV_KEY, "")
    )
    expected_tenant_identity = config.project_workspace_id
    expected_header_value = (
        f"{WORKSPACE_ID_HEADER}: {expected_tenant_identity}"
        if expected_tenant_identity
        else WORKSPACE_ID_HEADER
    )
    tenant_identity_required = bool(
        shared_mode_configured
        and tenant_identity_mode == PROMOTED_SHARED_TENANCY_MODE
        and expected_tenant_identity
    )

    if not shared_mode_configured:
        shared_mode_status = "per-workspace-default"
    elif tenant_identity_required:
        shared_mode_status = "shared-ready"
    else:
        shared_mode_status = "shared-topology-without-tenant-enforcement"

    missing_tenant_remediation = (
        f"Send `{expected_header_value}` from workspace clients and configure "
        f"`{TENANCY_MODE_ENV_KEY}={PROMOTED_SHARED_TENANCY_MODE}` for promoted shared services."
        if expected_tenant_identity
        else "Provide a non-empty PROJECT_WORKSPACE_ID before enabling promoted shared mode."
    )
    tenant_mismatch_remediation = (
        "Align `X-Workspace-ID`, `project_id`, and any other explicit tenant selector "
        f"to `{expected_tenant_identity}`."
        if expected_tenant_identity
        else "Align all explicit tenant selectors to the intended workspace identity."
    )

    return {
        "shared_mode_configured": shared_mode_configured,
        "shared_mode_status": shared_mode_status,
        "tenant_identity_mode": tenant_identity_mode,
        "tenant_identity_required": tenant_identity_required,
        "expected_tenant_identity": expected_tenant_identity,
        "tenant_identity_header": WORKSPACE_ID_HEADER,
        "expected_tenant_header_value": expected_header_value,
        "missing_tenant_remediation": missing_tenant_remediation,
        "tenant_mismatch_remediation": tenant_mismatch_remediation,
    }


def build_shared_mode_diagnostic_issues(
    config: WorkspaceRuntimeConfig,
) -> list[str]:
    diagnostics = build_shared_mode_diagnostics(config)
    if not diagnostics["shared_mode_configured"]:
        return []
    if diagnostics["tenant_identity_required"]:
        return []

    return [
        "Shared-mode rollout verification requires explicit tenant identity "
        f"enforcement, but `{TENANCY_MODE_ENV_KEY}` resolves to "
        f"`{diagnostics['tenant_identity_mode']}`. Expected tenant identity "
        f"`{diagnostics['expected_tenant_identity']}` via "
        f"`{diagnostics['tenant_identity_header']}`. Remediation: "
        f"{diagnostics['missing_tenant_remediation']}"
    ]


def build_runtime_health_urls_for_topology(
    config: WorkspaceRuntimeConfig,
) -> dict[str, str]:
    topology = build_runtime_topology(config)
    return {
        service_name: str(entry.get("probe_url", ""))
        for service_name, entry in topology["services"].items()
        if str(entry.get("probe_url", "")).strip()
    }


def validate_runtime_topology(config: WorkspaceRuntimeConfig) -> list[str]:
    topology = build_runtime_topology(config)
    if topology["mode"] != SHARED_TOPOLOGY_MODE:
        return []

    issues: list[str] = []
    for service_name in sorted(PROMOTABLE_SHARED_SERVICES):
        entry = topology["services"][service_name]
        discovery_url = str(entry.get("discovery_url", "")).strip()
        if discovery_url:
            continue
        env_key = str(entry.get("shared_service_env_key", "")).strip()
        issues.append(
            "Shared-service topology requires an explicit discovery URL for "
            f"`{service_name}` via `{env_key}` when "
            f"`{SHARED_SERVICE_MODE_ENV_KEY}={SHARED_TOPOLOGY_MODE}`."
        )
    return issues


def workspace_owned_runtime_services(config: WorkspaceRuntimeConfig) -> set[str]:
    topology = build_runtime_topology(config)
    return {
        service_name
        for service_name, entry in topology["services"].items()
        if bool(entry.get("workspace_owned"))
        and (
            config.env_values.get("FACTORY_MCP_PROFILE")
            not in {"local", "local-integrations"}
            or service_name in {"mcp-memory", "mcp-agent-bus"}
        )
    }


def load_canonical_workspace_settings(factory_dir: Path) -> dict[str, Any]:
    config_path = factory_dir / ".copilot" / "config" / "vscode-agent-settings.json"
    config = load_json(config_path)
    workspace_settings = config.get("workspace", {})
    return workspace_settings if isinstance(workspace_settings, dict) else {}


def build_effective_workspace_settings(
    factory_dir: Path,
    ports: dict[str, int],
) -> dict[str, Any]:
    settings = json.loads(json.dumps(load_canonical_workspace_settings(factory_dir)))
    mcp = settings.get("mcp")
    if not isinstance(mcp, dict):
        return settings
    servers = mcp.get("servers")
    if not isinstance(servers, dict):
        return settings
    urls = build_mcp_server_urls(ports)
    for server_name, server_config in servers.items():
        if server_name not in urls or not isinstance(server_config, dict):
            continue
        server_config["url"] = urls[server_name]
    return settings


def load_workspace_template(factory_dir: Path) -> dict[str, Any]:
    template_path = factory_dir / WORKSPACE_TEMPLATE_FILENAME
    template = load_json(template_path)
    if not isinstance(template, dict):
        template = {}

    folders = template.get("folders")
    if not isinstance(folders, list) or not folders:
        template["folders"] = json.loads(json.dumps(DEFAULT_WORKSPACE_FOLDERS))

    settings = template.get("settings")
    if not isinstance(settings, dict):
        template["settings"] = {}

    return template


def deep_merge_dict(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_dict(merged[key], value)
        else:
            merged[key] = value
    return merged


def merge_workspace_folders(
    existing_folders: list[dict[str, Any]],
    desired_folders: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    desired_pairs = {
        (entry.get("name"), entry.get("path"))
        for entry in desired_folders
        if isinstance(entry, dict)
    }
    extras = [
        entry
        for entry in existing_folders
        if isinstance(entry, dict)
        and (entry.get("name"), entry.get("path")) not in desired_pairs
    ]
    return [*desired_folders, *extras]


def can_refresh_managed_workspace(current_data: dict[str, Any]) -> bool:
    allowed_top_level_keys = {"folders", "settings"}
    if any(key not in allowed_top_level_keys for key in current_data):
        return False

    folders = current_data.get("folders")
    if not isinstance(folders, list):
        return False

    current_pairs = {
        (entry.get("name"), entry.get("path"))
        for entry in folders
        if isinstance(entry, dict)
    }
    required_pairs = {
        (entry["name"], entry["path"]) for entry in DEFAULT_WORKSPACE_FOLDERS
    }
    return required_pairs.issubset(current_pairs)


def merge_workspace_file_content(
    current_data: dict[str, Any],
    desired_data: dict[str, Any],
    native_mcp_servers: set[str] | None = None,
) -> dict[str, Any]:
    merged = dict(current_data)
    merged["folders"] = merge_workspace_folders(
        current_data.get("folders", []),
        desired_data.get("folders", []),
    )

    current_settings = current_data.get("settings", {})
    desired_settings = desired_data.get("settings", {})
    if not isinstance(current_settings, dict):
        current_settings = {}
    if not isinstance(desired_settings, dict):
        desired_settings = {}
    merged["settings"] = deep_merge_dict(current_settings, desired_settings)
    remove_native_mcp_servers(merged["settings"], native_mcp_servers or set())
    return merged


def native_mcp_server_names(target_dir: Path) -> set[str]:
    path = target_dir / ".mcp.json"
    if not path.exists():
        return set()
    servers = load_json(path).get("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"Invalid mcpServers mapping in {path}")
    return set(servers)


def load_workspace_server_urls(target_dir: Path, workspace_file: str) -> dict[str, str]:
    workspace_path = target_dir / workspace_file
    workspace = load_json(workspace_path) if workspace_path.exists() else {}
    servers = workspace.get("settings", {}).get("mcp", {}).get("servers", {})
    if not isinstance(servers, dict):
        servers = {}
    native_path = target_dir / ".mcp.json"
    if native_path.exists():
        native_servers = load_json(native_path).get("mcpServers", {})
        if not isinstance(native_servers, dict):
            raise ValueError(f"Invalid mcpServers mapping in {native_path}")
        servers = {**servers, **native_servers}
    return {
        name: server["url"]
        for name, server in servers.items()
        if isinstance(server, dict) and isinstance(server.get("url"), str)
    }


def remove_native_mcp_servers(settings: dict[str, Any], names: set[str]) -> None:
    mcp = settings.get("mcp")
    if not isinstance(mcp, dict) or not isinstance(mcp.get("servers"), dict):
        return
    for name in names:
        mcp["servers"].pop(name, None)
    if not mcp["servers"]:
        mcp.pop("servers")
    if not mcp:
        settings.pop("mcp")


def sync_native_mcp_urls(config: WorkspaceRuntimeConfig) -> None:
    path = config.target_dir / ".mcp.json"
    if not path.exists():
        return
    data = load_json(path)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        raise ValueError(f"Invalid mcpServers mapping in {path}")
    changed = False
    for name, url in config.mcp_server_urls.items():
        server = servers.get(name)
        if not isinstance(server, dict):
            continue
        current_url = server.get("url")
        if (
            server.get("type") != "http"
            or not isinstance(current_url, str)
            or not (
                current_url.startswith("http://127.0.0.1:")
                and current_url.endswith("/mcp")
            )
        ):
            raise ValueError(f"Cannot update factory MCP server {name!r} in {path}")
        if current_url != url:
            server["url"] = url
            changed = True
    if changed:
        write_json_atomic(path, data)


def render_workspace_file(config: WorkspaceRuntimeConfig) -> str:
    workspace_data = load_workspace_template(config.factory_dir)
    workspace_data["settings"] = json.loads(json.dumps(config.workspace_settings))
    remove_native_mcp_servers(
        workspace_data["settings"], native_mcp_server_names(config.target_dir)
    )
    return json.dumps(workspace_data, indent=2, ensure_ascii=False) + "\n"


def sync_workspace_file(config: WorkspaceRuntimeConfig) -> tuple[Path, str]:
    workspace_path = config.workspace_file_path
    workspace_path.parent.mkdir(parents=True, exist_ok=True)

    desired = render_workspace_file(config)
    if workspace_path.exists():
        current = workspace_path.read_text(encoding="utf-8")
        if current == desired:
            return workspace_path, "unchanged"

        try:
            current_data = json.loads(current)
            desired_data = json.loads(desired)
        except json.JSONDecodeError:
            return workspace_path, "skipped-conflict"

        if not isinstance(current_data, dict):
            return workspace_path, "skipped-conflict"

        if can_refresh_managed_workspace(current_data):
            merged_data = merge_workspace_file_content(
                current_data, desired_data, native_mcp_server_names(config.target_dir)
            )
            merged = json.dumps(merged_data, indent=2, ensure_ascii=False) + "\n"
            if merged != current:
                workspace_path.write_text(merged, encoding="utf-8")
                return workspace_path, "updated"
            return workspace_path, "unchanged"

        return workspace_path, "skipped-conflict"

    workspace_path.write_text(desired, encoding="utf-8")
    return workspace_path, "created"


def find_available_port_index(
    *,
    registry_path: Path | None = None,
    preferred_index: int | None = None,
    exclude_instance_id: str = "",
    max_port_index: int = 200,
    reconcile_before_scan: bool = True,
) -> int:
    if reconcile_before_scan:
        try:
            reconcile_registry(
                registry_path=registry_path,
                prune_ephemeral=False,
            )
        except RuntimeError as exc:
            raise RuntimeError(
                "Unable to reconcile workspace registry before port allocation. "
                "Conflicting ownership records remain and require explicit operator resolution."
            ) from exc

    registry = load_registry(registry_path)
    used_indices = {
        int(record.get("port_index", -1))
        for instance_id, record in registry.get("workspaces", {}).items()
        if instance_id != exclude_instance_id and isinstance(record, dict)
    }
    used_port_sets = [
        {
            key: int(value)
            for key, value in record.get("ports", {}).items()
            if key in PORT_LAYOUT
        }
        for instance_id, record in registry.get("workspaces", {}).items()
        if instance_id != exclude_instance_id and isinstance(record, dict)
    ]

    candidates: list[int] = []
    if preferred_index is not None:
        candidates.append(preferred_index)
    candidates.extend(
        index for index in range(max_port_index) if index != preferred_index
    )

    for index in candidates:
        if index in used_indices:
            continue
        ports = build_port_values(index)
        if any(ports_conflict(ports, used_ports) for used_ports in used_port_sets):
            continue
        if ports_available(ports):
            return index
    raise RuntimeError(
        "Unable to allocate a free workspace port block. "
        f"Checked {max_port_index} blocks ({PORT_BLOCK_STRIDE} ports each) "
        "after automatic stale-registry reconciliation. "
        "Run `factory_stack.py list` to inspect remaining conflicts or free local ports."
    )


def assert_ports_do_not_conflict(
    ports: dict[str, int],
    *,
    registry_path: Path | None = None,
    exclude_instance_id: str = "",
) -> None:
    registry = load_registry(registry_path)
    for instance_id, record in registry.get("workspaces", {}).items():
        if instance_id == exclude_instance_id or not isinstance(record, dict):
            continue
        record_ports = {
            key: int(value)
            for key, value in record.get("ports", {}).items()
            if key in PORT_LAYOUT
        }
        if record_ports and ports_conflict(ports, record_ports):
            raise RuntimeError(
                "Workspace runtime ports conflict with registered workspace "
                f"`{instance_id}`."
            )


def build_runtime_config(
    target_dir: Path,
    *,
    factory_dir: Path | None = None,
    workspace_file: str = DEFAULT_WORKSPACE_FILENAME,
    registry_path: Path | None = None,
    reconcile_registry_before_allocating: bool = True,
) -> WorkspaceRuntimeConfig:
    resolved_target = target_dir.expanduser().resolve()
    resolved_factory = (
        factory_dir.expanduser().resolve()
        if factory_dir is not None
        else (resolved_target / FACTORY_DIRNAME).resolve()
    )

    if reconcile_registry_before_allocating:
        try:
            reconcile_registry(
                registry_path=registry_path,
                prune_ephemeral=False,
            )
        except RuntimeError as exc:
            raise RuntimeError(
                "Unable to reconcile workspace registry before generating runtime metadata. "
                "Resolve conflicting workspace ownership records and retry."
            ) from exc

    env_path = resolved_target / FACTORY_DIRNAME / ".factory.env"
    manifest_path = resolved_target / TMP_SUBPATH / RUNTIME_MANIFEST_FILENAME
    existing_env = parse_env_file(env_path)
    existing_manifest = load_json(manifest_path)

    project_workspace_id = str(
        existing_env.get(
            "PROJECT_WORKSPACE_ID",
            existing_manifest.get(
                "project_workspace_id", slugify_identifier(resolved_target.name)
            ),
        )
    )
    project_workspace_id = slugify_identifier(project_workspace_id)

    factory_instance_id = str(
        existing_env.get(
            "FACTORY_INSTANCE_ID",
            existing_manifest.get(
                "factory_instance_id", derive_instance_id(resolved_target)
            ),
        )
    )

    compose_project_name = str(
        existing_env.get(
            "COMPOSE_PROJECT_NAME",
            existing_manifest.get(
                "compose_project_name",
                default_compose_project_name(project_workspace_id, factory_instance_id),
            ),
        )
    )

    registry = load_registry(registry_path)
    existing_record = registry.get("workspaces", {}).get(factory_instance_id, {})
    if not isinstance(existing_record, dict):
        existing_record = {}

    env_preferred_index: int | None = None
    raw_env_index = existing_env.get("FACTORY_PORT_INDEX", "").strip()
    if raw_env_index:
        try:
            env_preferred_index = int(raw_env_index)
        except ValueError:
            env_preferred_index = None

    manifest_preferred_index: int | None = None
    raw_manifest_index = str(existing_manifest.get("port_index", "")).strip()
    if raw_manifest_index:
        try:
            manifest_preferred_index = int(raw_manifest_index)
        except ValueError:
            manifest_preferred_index = None

    record_preferred_index: int | None = None
    raw_record_index = existing_record.get("port_index")
    if isinstance(raw_record_index, int):
        record_preferred_index = raw_record_index

    preferred_index = (
        manifest_preferred_index
        if manifest_preferred_index is not None
        else (
            record_preferred_index
            if record_preferred_index is not None
            else env_preferred_index
        )
    )

    persisted_ports: dict[str, int] = {}
    manifest_ports = existing_manifest.get("ports", {})
    if isinstance(manifest_ports, dict):
        for key, value in manifest_ports.items():
            if key not in PORT_LAYOUT:
                continue
            try:
                persisted_ports[key] = int(value)
            except (TypeError, ValueError):
                continue

    raw_record_ports = existing_record.get("ports", {})
    if isinstance(raw_record_ports, dict):
        for key, value in raw_record_ports.items():
            if key not in PORT_LAYOUT:
                continue
            try:
                persisted_ports.setdefault(key, int(value))
            except (TypeError, ValueError):
                continue

    metadata_ports_available = bool(persisted_ports)

    for key in PORT_LAYOUT:
        raw_value = existing_env.get(key, "").strip()
        if not raw_value:
            continue
        try:
            parsed_value = int(raw_value)
        except ValueError:
            continue
        if metadata_ports_available:
            persisted_ports.setdefault(key, parsed_value)
        else:
            persisted_ports[key] = parsed_value

    if persisted_ports:
        if preferred_index is None:
            preferred_index = infer_port_index_from_ports(persisted_ports)
        port_index = preferred_index if preferred_index is not None else 0
        ports = {
            **build_port_values(port_index),
            **persisted_ports,
        }
    else:
        port_index = find_available_port_index(
            registry_path=registry_path,
            preferred_index=preferred_index if preferred_index is not None else 0,
            exclude_instance_id=factory_instance_id,
            reconcile_before_scan=False,
        )
        ports = build_port_values(port_index)

    assert_ports_do_not_conflict(
        ports,
        registry_path=registry_path,
        exclude_instance_id=factory_instance_id,
    )

    managed_env = {
        "TARGET_WORKSPACE_PATH": str(resolved_target),
        "PROJECT_WORKSPACE_ID": project_workspace_id,
        "COMPOSE_PROJECT_NAME": compose_project_name,
        "FACTORY_DIR": str(resolved_factory),
        "FACTORY_DATA_DIR": existing_env.get(
            "FACTORY_DATA_DIR", str(resolved_factory / "data")
        ),
        HOST_UID_ENV_KEY: current_host_uid(),
        HOST_GID_ENV_KEY: current_host_gid(),
        "FACTORY_INSTANCE_ID": factory_instance_id,
        "FACTORY_PORT_INDEX": str(port_index),
        RUNTIME_MODE_ENV_KEY: normalize_runtime_mode(
            existing_env.get(RUNTIME_MODE_ENV_KEY, "")
        ),
        "FACTORY_GIT_REMOTE_TRANSPORT": existing_env.get(
            "FACTORY_GIT_REMOTE_TRANSPORT", "ssh"
        ),
        "FACTORY_GIT_SIGNING_PRIORITY": existing_env.get(
            "FACTORY_GIT_SIGNING_PRIORITY", "ssh,gpg"
        ),
        **{key: str(value) for key, value in ports.items()},
    }
    if "CONTEXT7_API_KEY" in existing_env:
        managed_env["CONTEXT7_API_KEY"] = existing_env["CONTEXT7_API_KEY"]
    else:
        managed_env["CONTEXT7_API_KEY"] = ""

    extra_env = {
        key: value
        for key, value in existing_env.items()
        if key not in managed_env and key not in MANAGED_ENV_KEYS
    }
    env_values = {**managed_env, **extra_env}
    runtime_mode = normalize_runtime_mode(env_values.get(RUNTIME_MODE_ENV_KEY, ""))
    mcp_profile = env_values.get("FACTORY_MCP_PROFILE", "").strip()
    if mcp_profile not in {"", "local", "local-integrations"}:
        raise ValueError(f"Unknown FACTORY_MCP_PROFILE: {mcp_profile}")
    if "FACTORY_MCP_PROFILE" in env_values:
        env_values["FACTORY_MCP_PROFILE"] = mcp_profile
    if (
        mcp_profile in {"local", "local-integrations"}
        and runtime_mode != DEVELOPMENT_RUNTIME_MODE
    ):
        raise ValueError(f"FACTORY_MCP_PROFILE={mcp_profile} requires development mode")
    shared_service_mode = normalize_shared_service_mode(
        existing_env.get(SHARED_SERVICE_MODE_ENV_KEY, "")
    )
    if (
        mcp_profile in {"local", "local-integrations"}
        and shared_service_mode != PER_WORKSPACE_TOPOLOGY_MODE
    ):
        raise ValueError(
            f"FACTORY_MCP_PROFILE={mcp_profile} requires per-workspace services"
        )
    if mcp_profile == "local-integrations":
        if not env_values.get("GITHUB_OPS_ALLOWED_REPOS", "").strip():
            raise ValueError(
                "FACTORY_MCP_PROFILE=local-integrations requires "
                "GITHUB_OPS_ALLOWED_REPOS"
            )
        if not (
            env_values.get("GH_TOKEN", "").strip()
            or env_values.get("GITHUB_TOKEN", "").strip()
        ):
            raise ValueError(
                "FACTORY_MCP_PROFILE=local-integrations requires GH_TOKEN "
                "or GITHUB_TOKEN"
            )
    shared_service_urls = {
        service_name: existing_env.get(env_key, "").strip()
        for service_name, env_key in SHARED_SERVICE_URL_ENV_KEYS.items()
        if existing_env.get(env_key, "").strip()
    }

    workspace_file_path = (
        Path(workspace_file).expanduser().resolve()
        if Path(workspace_file).is_absolute()
        else (resolved_target / workspace_file).resolve()
    )
    workspace_settings = build_effective_workspace_settings(resolved_factory, ports)
    mcp_server_urls = build_mcp_server_urls(ports)
    if mcp_profile == "local":
        remove_native_mcp_servers(workspace_settings, {"context7", "githubOps"})
        mcp_server_urls = {
            name: url
            for name, url in mcp_server_urls.items()
            if name not in {"context7", "githubOps"}
        }

    return WorkspaceRuntimeConfig(
        target_dir=resolved_target,
        factory_dir=resolved_factory,
        workspace_file=workspace_file,
        workspace_file_path=workspace_file_path,
        runtime_manifest_path=manifest_path,
        project_workspace_id=project_workspace_id,
        factory_instance_id=factory_instance_id,
        compose_project_name=compose_project_name,
        port_index=port_index,
        env_values=env_values,
        ports=ports,
        runtime_mode=runtime_mode,
        shared_service_mode=shared_service_mode,
        shared_service_urls=shared_service_urls,
        mcp_server_urls=mcp_server_urls,
        workspace_settings=workspace_settings,
    )


def build_runtime_manifest(config: WorkspaceRuntimeConfig) -> dict[str, Any]:
    runtime_topology = build_runtime_topology(config)
    release_metadata = factory_release.build_release_metadata(
        config.factory_dir,
        repo_url=factory_release.git_output(
            config.factory_dir, ["remote", "get-url", "origin"]
        ),
        source_ref=factory_release.current_branch(config.factory_dir),
    )
    factory_version = release_metadata["version_core"]

    return {
        "version": REGISTRY_VERSION,
        "generated_at": utc_now_iso(),
        "target_workspace_path": str(config.target_dir),
        "factory_dir": str(config.factory_dir),
        "workspace_file": config.workspace_file,
        "workspace_file_path": str(config.workspace_file_path),
        "project_workspace_id": config.project_workspace_id,
        "factory_instance_id": config.factory_instance_id,
        "compose_project_name": config.compose_project_name,
        "port_index": config.port_index,
        "ports": config.ports,
        "factory_version": factory_version,
        "factory_display_version": release_metadata["display_version"],
        "factory_release": release_metadata,
        "runtime_mode": config.runtime_mode,
        "runtime_topology": runtime_topology,
        "mcp_servers": {
            name: {
                "url": url,
                "scope": (
                    "workspace-scoped"
                    if name in WORKSPACE_SCOPED_SERVICES
                    else "candidate-shared"
                ),
                "topology_mode": PER_WORKSPACE_TOPOLOGY_MODE,
                "workspace_owned": True,
                "launch_scope": "workspace-compose",
            }
            for name, url in config.mcp_server_urls.items()
        },
        "runtime_health": {
            service_name: {
                "url": str(runtime_topology["services"][service_name]["probe_url"]),
                "scope": str(runtime_topology["services"][service_name]["scope"]),
                "topology_mode": str(
                    runtime_topology["services"][service_name]["topology_mode"]
                ),
                "workspace_owned": bool(
                    runtime_topology["services"][service_name]["workspace_owned"]
                ),
                "launch_scope": str(
                    runtime_topology["services"][service_name]["launch_scope"]
                ),
                "discovery_url": str(
                    runtime_topology["services"][service_name]["discovery_url"]
                ),
            }
            for service_name in HEALTH_ENDPOINTS
        },
    }


def build_registry_record_from_manifest(
    manifest: dict[str, Any],
    *,
    runtime_state: str = "installed",
    existing_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    existing = existing_record if isinstance(existing_record, dict) else {}
    installed_at = existing.get("installed_at", utc_now_iso())
    normalized_runtime_state = str(runtime_state).strip() or "installed"
    factory_release = (
        manifest.get("factory_release", {})
        if isinstance(manifest.get("factory_release"), dict)
        else {}
    )
    retained_metadata_keys = (
        "activity_lease_present",
        "activity_lease_holder",
        "activity_lease_renewed_at",
        "activity_lease_expires_at",
        "execution_lease_present",
        "execution_lease_holder",
        "execution_lease_renewed_at",
        "execution_lease_expires_at",
        "last_runtime_action",
        "last_runtime_action_at",
        "last_runtime_action_reason_codes",
        "last_completed_tool_call_boundary_at",
        "repair_failure_count",
        "repair_circuit_breaker_tripped_at",
    )

    record = {
        "factory_instance_id": str(manifest.get("factory_instance_id", "")),
        "project_workspace_id": str(manifest.get("project_workspace_id", "")),
        "target_workspace_path": str(manifest.get("target_workspace_path", "")),
        "factory_dir": str(manifest.get("factory_dir", "")),
        "workspace_file_path": str(manifest.get("workspace_file_path", "")),
        "compose_project_name": str(manifest.get("compose_project_name", "")),
        "port_index": manifest.get("port_index", 0),
        "ports": manifest.get("ports", {}),
        "factory_version": str(manifest.get("factory_version", "unknown")),
        "factory_display_version": str(manifest.get("factory_display_version", "")),
        "factory_commit": str(factory_release.get("commit_sha", "")),
        "runtime_state": normalized_runtime_state,
        "installed_at": installed_at,
        "last_activated_at": existing.get("last_activated_at"),
        "updated_at": utc_now_iso(),
    }
    for key in retained_metadata_keys:
        if key in existing:
            record[key] = existing[key]
    return record


def normalize_record_ports(record: dict[str, Any]) -> dict[str, int]:
    raw_ports = record.get("ports", {}) if isinstance(record, dict) else {}
    if not isinstance(raw_ports, dict):
        return {}

    normalized: dict[str, int] = {}
    for key, value in raw_ports.items():
        if key not in PORT_LAYOUT:
            continue
        try:
            normalized[key] = int(value)
        except (TypeError, ValueError):
            continue
    return normalized


def load_or_rebuild_runtime_manifest(
    target_dir: Path,
    *,
    registry_path: Path | None = None,
) -> tuple[dict[str, Any], bool]:
    resolved_target = target_dir.expanduser().resolve()
    manifest_path = resolved_target / TMP_SUBPATH / RUNTIME_MANIFEST_FILENAME

    manifest: dict[str, Any] = {}
    if manifest_path.exists():
        try:
            loaded = load_json(manifest_path)
            if isinstance(loaded, dict):
                manifest = loaded
        except Exception:
            manifest = {}

    if str(manifest.get("factory_instance_id", "")).strip():
        return manifest, False

    factory_dir = resolved_target / FACTORY_DIRNAME
    env_path = factory_dir / ".factory.env"
    if not factory_dir.exists() or not env_path.exists():
        return {}, False

    try:
        config = build_runtime_config(
            resolved_target,
            factory_dir=factory_dir,
            registry_path=registry_path,
            reconcile_registry_before_allocating=False,
        )
    except Exception:
        return {}, False

    rebuilt_manifest = build_runtime_manifest(config)
    write_json_atomic(manifest_path, rebuilt_manifest)
    return rebuilt_manifest, True


def ensure_factory_data_dirs(config: WorkspaceRuntimeConfig) -> None:
    """Ensure bind-mounted runtime data directories exist for this workspace."""

    data_dir_value = str(config.env_values.get("FACTORY_DATA_DIR", "")).strip()
    if not data_dir_value:
        return

    base_dir = Path(data_dir_value).expanduser().resolve()
    for subdir in ("memory", "bus"):
        (base_dir / subdir / config.factory_instance_id).mkdir(
            parents=True,
            exist_ok=True,
        )


def ensure_runtime_tmp_dirs(target_dir: Path) -> Path:
    """Ensure managed namespaced .tmp runtime directories exist."""

    tmp_dir = target_dir / TMP_SUBPATH
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for subdir in MANAGED_TMP_SUBDIRS:
        (tmp_dir / subdir).mkdir(parents=True, exist_ok=True)
    return tmp_dir


def sync_runtime_artifacts(
    config: WorkspaceRuntimeConfig,
    *,
    registry_path: Path | None = None,
    runtime_state: str = "installed",
    active: bool | None = None,
    write_env: bool = True,
) -> dict[str, Any]:
    ensure_runtime_tmp_dirs(config.target_dir)
    if write_env:
        (config.target_dir / FACTORY_DIRNAME).mkdir(parents=True, exist_ok=True)
    (config.target_dir / FACTORY_DIRNAME).mkdir(parents=True, exist_ok=True)
    ensure_factory_data_dirs(config)
    write_env_file(
        config.target_dir / FACTORY_DIRNAME / ".factory.env", config.env_values
    )
    sync_native_mcp_urls(config)
    sync_workspace_file(config)

    manifest = build_runtime_manifest(config)
    write_json_atomic(config.runtime_manifest_path, manifest)
    upsert_workspace_record(
        manifest,
        registry_path=registry_path,
        runtime_state=runtime_state,
        active=active,
    )
    return manifest


def upsert_workspace_record(
    manifest: dict[str, Any],
    *,
    registry_path: Path | None = None,
    runtime_state: str = "installed",
    active: bool | None = None,
) -> Path:
    registry = load_registry(registry_path)
    instance_id = str(manifest.get("factory_instance_id", "")).strip()
    if not instance_id:
        raise ValueError("Runtime manifest is missing factory_instance_id.")

    existing = registry["workspaces"].get(instance_id, {})
    record = build_registry_record_from_manifest(
        manifest,
        runtime_state=runtime_state,
        existing_record=existing,
    )
    if active and not record.get("last_activated_at"):
        record["last_activated_at"] = utc_now_iso()
    registry["workspaces"][instance_id] = record

    if active is True:
        registry["active_workspace"] = instance_id
    elif active is False and registry.get("active_workspace") == instance_id:
        registry["active_workspace"] = ""

    return save_registry(registry, registry_path)


def set_active_workspace(
    instance_id: str | None,
    *,
    registry_path: Path | None = None,
) -> Path:
    registry = load_registry(registry_path)
    workspaces = registry.get("workspaces", {})
    refreshed_at = utc_now_iso()

    if isinstance(workspaces, dict):
        for record in workspaces.values():
            if not isinstance(record, dict):
                continue
            for key in SELECTION_LEASE_METADATA_KEYS:
                record.pop(key, None)
            record["updated_at"] = refreshed_at

    registry["active_workspace"] = instance_id or ""
    if instance_id and instance_id in registry.get("workspaces", {}):
        registry["workspaces"][instance_id]["last_activated_at"] = refreshed_at
        registry["workspaces"][instance_id]["updated_at"] = refreshed_at
    return save_registry(registry, registry_path)


def clear_active_workspace(
    instance_id: str,
    *,
    registry_path: Path | None = None,
) -> Path:
    registry = load_registry(registry_path)
    record = registry.get("workspaces", {}).get(instance_id)
    if isinstance(record, dict):
        for key in SELECTION_LEASE_METADATA_KEYS:
            record.pop(key, None)
        record["updated_at"] = utc_now_iso()
    if registry.get("active_workspace") == instance_id:
        registry["active_workspace"] = ""
    return save_registry(registry, registry_path)


def update_runtime_state(
    instance_id: str,
    runtime_state: str,
    *,
    registry_path: Path | None = None,
) -> Path:
    registry = load_registry(registry_path)
    record = registry.get("workspaces", {}).get(instance_id)
    if not isinstance(record, dict):
        raise KeyError(f"Workspace `{instance_id}` is not present in the registry.")
    record["runtime_state"] = runtime_state
    record["updated_at"] = utc_now_iso()
    registry["workspaces"][instance_id] = record
    return save_registry(registry, registry_path)


def is_ephemeral_workspace_path(target_dir: Path) -> bool:
    """Return True for temporary pytest-generated workspace paths.

    These records are useful transiently during tests but add long-term noise
    when persisted in the operator registry.
    """
    target = str(target_dir)
    return "/pytest-of-" in target or "/pytest-" in target


def has_managed_workspace_contract(target_dir: Path) -> bool:
    """Return True when target path contains managed factory runtime artifacts."""

    factory_dir = target_dir / FACTORY_DIRNAME
    if not factory_dir.exists() or not factory_dir.is_dir():
        return False

    markers = (
        factory_dir / ".factory.env",
        factory_dir / "lock.json",
        target_dir / TMP_SUBPATH / RUNTIME_MANIFEST_FILENAME,
        target_dir / DEFAULT_WORKSPACE_FILENAME,
    )
    return any(path.exists() for path in markers)


def reconcile_registry(
    *,
    registry_path: Path | None = None,
    prune_ephemeral: bool = True,
) -> dict[str, Any]:
    registry = load_registry(registry_path)
    workspaces = registry.get("workspaces", {})
    if not isinstance(workspaces, dict):
        workspaces = {}

    active_workspace = str(registry.get("active_workspace", ""))
    stale_ids: list[str] = []
    missing_target_ids: list[str] = []
    invalid_target_ids: list[str] = []
    ephemeral_target_ids: list[str] = []
    recovered_ids: list[str] = []
    rebuilt_manifest_ids: list[str] = []
    remapped_instance_ids: dict[str, str] = {}
    conflicts: list[str] = []
    canonical_records: dict[str, dict[str, Any]] = {}
    target_owners: dict[str, str] = {}

    for iid, record in workspaces.items():
        if not isinstance(record, dict):
            stale_ids.append(iid)
            continue

        target_value = str(record.get("target_workspace_path", "")).strip()
        if not target_value:
            stale_ids.append(iid)
            continue

        try:
            target_dir = Path(target_value).expanduser().resolve()
        except Exception:
            stale_ids.append(iid)
            invalid_target_ids.append(iid)
            continue

        if not target_dir.exists() or not target_dir.is_dir():
            stale_ids.append(iid)
            missing_target_ids.append(iid)
            continue

        if (
            prune_ephemeral
            and iid != active_workspace
            and is_ephemeral_workspace_path(target_dir)
        ):
            stale_ids.append(iid)
            ephemeral_target_ids.append(iid)
            continue

        if not has_managed_workspace_contract(target_dir):
            stale_ids.append(iid)
            invalid_target_ids.append(iid)
            continue

        manifest, rebuilt_manifest = load_or_rebuild_runtime_manifest(
            target_dir,
            registry_path=registry_path,
        )
        if rebuilt_manifest:
            rebuilt_manifest_ids.append(iid)

        canonical_iid = str(manifest.get("factory_instance_id", "")).strip()
        if not canonical_iid:
            stale_ids.append(iid)
            invalid_target_ids.append(iid)
            continue

        if canonical_iid != iid:
            remapped_instance_ids[iid] = canonical_iid
            recovered_ids.append(iid)

        target_key = str(target_dir)
        target_owner = target_owners.get(target_key)
        if target_owner and target_owner != canonical_iid:
            conflicts.append(
                "Duplicate registry ownership for target "
                f"`{target_key}` via `{target_owner}` and `{canonical_iid}`."
            )
            continue
        target_owners[target_key] = canonical_iid

        existing_canonical = canonical_records.get(canonical_iid)
        if isinstance(existing_canonical, dict):
            existing_target = str(
                existing_canonical.get("target_workspace_path", "")
            ).strip()
            if existing_target != target_key:
                conflicts.append(
                    "Instance identity conflict for registry workspace "
                    f"`{canonical_iid}` (`{existing_target}` vs `{target_key}`)."
                )
                continue

        runtime_state = (
            str(record.get("runtime_state", "installed")).strip() or "installed"
        )
        if isinstance(existing_canonical, dict):
            existing_runtime_state = str(
                existing_canonical.get("runtime_state", "")
            ).strip()
            if existing_runtime_state and existing_runtime_state != "installed":
                runtime_state = existing_runtime_state

        canonical_records[canonical_iid] = build_registry_record_from_manifest(
            manifest,
            runtime_state=runtime_state,
            existing_record=existing_canonical or record,
        )

    port_sets: list[tuple[str, dict[str, int], str]] = []
    for iid, record in canonical_records.items():
        ports = normalize_record_ports(record)
        target = str(record.get("target_workspace_path", ""))
        for other_iid, other_ports, other_target in port_sets:
            if ports and other_ports and ports_conflict(ports, other_ports):
                conflicts.append(
                    "Port ownership conflict between registry workspaces "
                    f"`{iid}` ({target}) and `{other_iid}` ({other_target})."
                )
        port_sets.append((iid, ports, target))

    if conflicts:
        details = "\n".join(f"- {message}" for message in conflicts)
        raise RuntimeError(
            "Registry reconciliation detected conflicting records. "
            "Resolve duplicates/inconsistent ownership before retrying:\n"
            f"{details}"
        )

    resolved_active_workspace = remapped_instance_ids.get(
        active_workspace, active_workspace
    )
    if resolved_active_workspace not in canonical_records:
        resolved_active_workspace = ""

    updated_registry = {
        **registry,
        "workspaces": canonical_records,
        "active_workspace": resolved_active_workspace,
    }

    changed = updated_registry != registry
    if changed:
        save_registry(updated_registry, registry_path)

    return {
        "stale_removed": stale_ids,
        "missing_targets_removed": missing_target_ids,
        "invalid_targets_removed": invalid_target_ids,
        "ephemeral_targets_removed": ephemeral_target_ids,
        "recovered_ids": recovered_ids,
        "rebuilt_manifest_ids": rebuilt_manifest_ids,
        "remaining": len(canonical_records),
    }


def refresh_registry_entry(
    target_dir: Path, *, registry_path: Path | None = None
) -> None:
    resolved_target = target_dir.expanduser().resolve()
    manifest, _ = load_or_rebuild_runtime_manifest(
        resolved_target,
        registry_path=registry_path,
    )
    instance_id = str(manifest.get("factory_instance_id", "")).strip()
    if not instance_id:
        raise FileNotFoundError(
            "Unable to refresh workspace registry entry for "
            f"`{resolved_target}` because runtime metadata is missing."
        )

    existing_record = (
        load_registry(registry_path).get("workspaces", {}).get(instance_id, {})
    )
    runtime_state = (
        str(existing_record.get("runtime_state", "installed"))
        if isinstance(existing_record, dict)
        else "installed"
    )
    upsert_workspace_record(
        manifest,
        registry_path=registry_path,
        runtime_state=runtime_state,
        active=None,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Factory Workspace Registry CLI")
    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    parser_list = subparsers.add_parser("list", help="List workspaces")
    parser_reconcile = subparsers.add_parser(
        "reconcile", help="Clean up stale registry records"
    )
    parser_refresh = subparsers.add_parser(
        "refresh", help="Refresh a workspace in the registry"
    )
    parser_refresh.add_argument(
        "target_dir", type=Path, help="Path to workspace target dir"
    )

    args = parser.parse_args()

    if args.command == "list":
        reg = load_registry()
        print(json.dumps(reg, indent=2))
    elif args.command == "reconcile":
        res = reconcile_registry()
        print(json.dumps(res, indent=2))
    elif args.command == "refresh":
        refresh_registry_entry(args.target_dir)
        print(f"Refreshed {args.target_dir}")
    else:
        parser.print_help()
