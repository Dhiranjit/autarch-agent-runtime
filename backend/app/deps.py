"""Single composition root wiring app services, tools, and AgentRuntime."""

from dataclasses import dataclass
from fastapi import Request

from app.approval.manager import ApprovalManager
from app.config import Settings, settings
from app.core.llm_client import LLMClient
from app.events.bus import EventBus
from app.runtime.agent import AgentRuntime
from app.runtime.context import MemoryStore
from app.tools.builtin import MockEmailProvider, TodoProvider
from app.tools.registry import Tool
from app.tools.tools import build_tools


@dataclass
class AppContainer:
    llm_client: LLMClient
    event_bus: EventBus
    memory_store: MemoryStore
    tools: list[Tool]
    approval_manager: ApprovalManager
    runtime: AgentRuntime


def build_container(app_settings: Settings = settings) -> AppContainer:
    """Build and wire all runtime dependencies once at application startup."""
    llm_client = LLMClient(
        base_url=app_settings.base_url,
        api_key=app_settings.open_router_api_key,
        model=app_settings.model,
    )
    event_bus = EventBus()
    memory_store = MemoryStore(memory_dir=app_settings.memory_dir)
    email_provider = MockEmailProvider()
    todo_provider = TodoProvider()
    tools = build_tools(
        llm_client=llm_client,
        memory_store=memory_store,
        email_provider=email_provider,
        todo_provider=todo_provider,
        event_bus=event_bus,
    )
    approval_manager = ApprovalManager(event_bus=event_bus)
    runtime = AgentRuntime(
        llm_client=llm_client,
        tools=tools,
        approval_manager=approval_manager,
        memory_store=memory_store,
        event_bus=event_bus,
    )
    return AppContainer(
        llm_client=llm_client,
        event_bus=event_bus,
        memory_store=memory_store,
        tools=tools,
        approval_manager=approval_manager,
        runtime=runtime,
    )


def get_container(request: Request) -> AppContainer:
    """FastAPI dependency returning the wired AppContainer from app state."""
    return request.app.state.container
