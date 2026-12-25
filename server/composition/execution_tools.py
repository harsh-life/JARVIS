"""Builds the execution branch's tools from `ExecutionConfig` — the seam
`build_application` (server/composition/__init__.py) uses by default, and
that a self-hoster's own entrypoint or a test can override via
`extra_tools` exactly as before this branch existed.

Every primitive here is constructed once per process and closed over by its
adapter (server/tools/platforms.py); nothing is re-read from config per
call, so a request can never widen what it was configured with.
"""

from __future__ import annotations

import logging

from server.composition.secret_context import key_provider_for
from server.config.schema import AppConfig
from server.execution.android import DeviceTransport
from server.execution.automation import InputField, InvocationLedger, N8nWorkflowExecutor, PinnedWorkflow
from server.execution.darwin_jobs import DarwinJobRunner, DarwinServer
from server.tools.device_vision import ScreenshotVision
from server.execution.break_glass import BreakGlassLookup
from server.execution.process import ConstrainedProcessExecutor
from server.fs import FilesystemSandbox
from server.net import EgressClient
from server.tools.platforms import (
    android_app_interact_tool,
    android_device_read_tool,
    automation_workflow_tool,
    darwin_jobs_tool,
    file_read_tool,
    file_write_tool,
    net_request_tool,
    shell_command_tool,
)
from server.secrets.requester import SecretRequester
from server.tools.registry import ToolDefinition
from shared.schemas.execution import EgressPolicy

logger = logging.getLogger("hypermind.composition.execution_tools")


def build_execution_tools(
    config: AppConfig,
    *,
    break_glass: BreakGlassLookup | None = None,
    device_transport: DeviceTransport | None = None,
    screenshot_vision: ScreenshotVision | None = None,
    automation_ledger: InvocationLedger | None = None,
) -> list[ToolDefinition]:
    """`file.read`/`file.write` are always real and immediately usable
    (sandboxed, quota-capped) once a principal is granted the capability —
    there is nothing unsafe about that by default (09's containment holds
    regardless of what an operator has or hasn't configured). `net.request`
    and `system.shell` are registered too, so the capability/tool machinery
    is provably wired end-to-end, but are inert by default (10/§4's
    "closed by default" posture): an empty destination list and an empty
    executable allow-list mean granting the capability still authorizes
    nothing to actually happen until an operator configures one. The
    Android tools send through `device_transport` — the device channel's hub
    when `android.enabled` — and otherwise through `UnavailableDeviceTransport`,
    failing every call deterministically.

    `break_glass` is the record store the composition root built (20 §2). The
    executor gets it — and the separate break-glass executable list — only
    when `execution.process.break_glass.enabled` is true; otherwise every
    child is kernel-confined, with no path around it.
    """

    fs_config = config.execution.filesystem
    sandbox = FilesystemSandbox(
        base_root=fs_config.base_root,
        containment_mode=fs_config.containment_mode,
        max_file_bytes=fs_config.max_file_bytes,
        max_sandbox_bytes=fs_config.max_sandbox_bytes,
        max_archive_entries=fs_config.max_archive_entries,
        max_archive_uncompressed_bytes=fs_config.max_archive_uncompressed_bytes,
    )

    net_config = config.execution.network
    egress_client = EgressClient(enforcement_mode=net_config.enforcement_mode)
    default_policy = EgressPolicy(
        destinations=frozenset(net_config.default_destinations),
        internet=net_config.default_internet,
        private_net=net_config.default_private_net,
        may_send_credentials=False,
        max_response_bytes=net_config.max_response_bytes,
        connect_timeout_seconds=net_config.connect_timeout_seconds,
        read_timeout_seconds=net_config.read_timeout_seconds,
        max_redirects=net_config.max_redirects,
    )

    process_config = config.execution.process
    executor = ConstrainedProcessExecutor(
        allowed_executables=process_config.allowed_executables,
        default_timeout_seconds=process_config.default_timeout_seconds,
        max_timeout_seconds=process_config.max_timeout_seconds,
        max_output_bytes=process_config.max_output_bytes,
        read_only_paths=process_config.read_only_paths,
        **(
            {"break_glass_executables": process_config.break_glass.allowed_executables,
             "break_glass": break_glass}
            if process_config.break_glass.enabled and break_glass is not None
            else {}
        ),
    )

    tools = [
        file_read_tool(sandbox),
        file_write_tool(sandbox),
        net_request_tool(egress_client, egress_policy=default_policy),
        shell_command_tool(executor, sandbox=sandbox),
        android_app_interact_tool(device_transport, operation_ttl_seconds=config.android.operation_ttl_seconds),
        android_device_read_tool(
            device_transport, operation_ttl_seconds=config.android.operation_ttl_seconds, vision=screenshot_vision
        ),
    ]
    automation = build_automation_executor(config, ledger=automation_ledger)
    if automation is not None:
        tools.append(automation_workflow_tool(automation))
    darwin = config.compute.darwin
    if darwin.enabled:  # docs/34: no tool at all otherwise
        tools.append(darwin_jobs_tool(DarwinJobRunner(
            DarwinServer(host=darwin.host, port=darwin.port, user=darwin.user,
                         identity_file=darwin.identity_file, known_hosts_file=darwin.known_hosts_file,
                         timeout_seconds=darwin.timeout_seconds),
            jobs=darwin.jobs,
        )))
    return tools


def build_automation_executor(config: AppConfig, *, ledger: InvocationLedger | None = None,
                              ) -> N8nWorkflowExecutor | None:
    """docs/32 ([PROPOSAL] OD-AUTO-1): nothing at all unless
    `automation.n8n.enabled`. The webhook token is a server-owned operator
    credential, resolved by reference at call time here in the composition
    root — the execution layer receives only an opaque callable.

    The idempotency record must be durable (`StorageInvocationLedger`). With
    none supplied the tool is **not registered**: a webhook POST without a
    durable duplicate record could be re-sent after a restart."""

    n8n = config.automation.n8n
    if not n8n.enabled:
        return None
    if ledger is None:
        logger.error("automation.n8n is enabled but no durable idempotency ledger was wired; "
                     "the automation tool is not registered")
        return None
    token = key_provider_for(n8n.secret_ref, SecretRequester.server())
    if token is None:  # config validation already refuses this; fail closed anyway
        return None
    return N8nWorkflowExecutor(
        base_url=n8n.base_url,
        workflows=[
            PinnedWorkflow(
                id=w.id, webhook_path=w.webhook_path, description=w.description,
                inputs={k: InputField(type=f.type, required=f.required, max_length=f.max_length)
                        for k, f in w.inputs.items()},
                timeout_seconds=w.timeout_seconds,
            )
            for w in n8n.workflows
        ],
        token=token,
        ledger=ledger,
        auth_header=n8n.auth_header,
        max_request_bytes=n8n.max_request_bytes,
        max_response_bytes=n8n.max_response_bytes,
    )


__all__ = ["build_automation_executor", "build_execution_tools"]
