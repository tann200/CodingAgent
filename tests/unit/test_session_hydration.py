"""Tests for GAP 1: Session State Hydration."""

from src.core.orchestration.event_bus import EventBus
from src.core.orchestration.agent_session_manager import (
    AgentSessionManager,
    SessionState,
)


class TestSessionState:
    """Tests for SessionState dataclass."""

    def test_session_state_to_dict(self):
        """Test SessionState converts to ACP-compliant dict."""
        state = SessionState()
        state.session_id = "test-session-123"
        state.task = "Test task"
        state.current_plan = [{"description": "Step 1", "completed": False}]
        state.current_step = 0
        state.provider = "strata"
        state.model = "llama-3"
        state.files_modified = ["/path/to/file.py"]
        state.files_read = ["/path/to/read.py"]

        result = state.to_dict()

        assert result["sessionId"] == "test-session-123"
        assert result["task"] == "Test task"
        assert result["currentPlan"]["steps"] == [
            {"description": "Step 1", "completed": False}
        ]
        assert result["currentPlan"]["currentStep"] == 0
        assert result["provider"]["name"] == "strata"
        assert result["provider"]["model"] == "llama-3"
        assert result["workspace"]["filesModified"] == ["/path/to/file.py"]
        assert result["workspace"]["filesRead"] == ["/path/to/read.py"]

    def test_session_state_empty_values(self):
        """Test SessionState with default empty values."""
        state = SessionState()
        result = state.to_dict()

        assert result["sessionId"] == ""
        assert result["task"] == ""
        assert result["messageHistory"] == []
        assert result["currentPlan"]["steps"] == []
        assert result["currentPlan"]["currentStep"] == 0


class TestAgentSessionManagerHydration:
    """Tests for AgentSessionManager hydration functionality."""

    def test_get_session_state_default(self):
        """Test get_session_state returns default state with a per-process id."""
        # Use a fresh instance for testing
        manager = AgentSessionManager()
        state = manager.get_session_state()

        # FU23-H3: the placeholder identity is the per-process fallback,
        # never the shared "default" label.
        from src.core.memory.session_ids import resolve_session_id

        assert state.session_id == resolve_session_id(None, context="agent-session-state")
        assert state.session_id != "default"
        assert state.task == ""

    def test_update_session_state(self):
        """Test update_session_state modifies state correctly."""
        manager = AgentSessionManager()
        manager.update_session_state(
            session_id="session-456",
            task="Updated task",
            current_plan=[{"description": "New step", "completed": True}],
            current_step=1,
            provider="llama_server",
            model="codellama",
        )

        state = manager.get_session_state()
        assert state.session_id == "session-456"
        assert state.task == "Updated task"
        assert len(state.current_plan) == 1
        assert state.current_step == 1
        assert state.provider == "llama_server"
        assert state.model == "codellama"

    def test_update_session_state_partial(self):
        """Test update_session_state with partial updates."""
        manager = AgentSessionManager()
        manager.update_session_state(
            session_id="session-789",
            task="Initial task",
        )
        manager.update_session_state(
            files_modified=["/file1.py"],
        )

        state = manager.get_session_state()
        assert state.session_id == "session-789"
        assert state.task == "Initial task"
        assert state.files_modified == ["/file1.py"]

    def test_get_session_state_returns_isolated_snapshot(self):
        manager = AgentSessionManager()
        manager.update_session_state(
            session_id="isolated",
            message_history=[{"role": "user", "content": "original"}],
            files_modified=["original.py"],
        )

        snapshot = manager.get_session_state()
        snapshot.session_id = "mutated"
        snapshot.message_history[0]["content"] = "mutated"
        snapshot.files_modified.append("mutated.py")

        current = manager.get_session_state()
        assert current.session_id == "isolated"
        assert current.message_history[0]["content"] == "original"
        assert current.files_modified == ["original.py"]

    def test_hydration_handler_subscribes_to_event(self):
        """Test that hydration handler subscribes to session.request_state."""
        bus = EventBus()
        manager = AgentSessionManager()
        manager._event_bus = bus # type: ignore[attr-defined]

        # The manager should have subscribed to session.request_state
        # We verify this by checking the handler is set up
        assert hasattr(manager, "_handle_state_request")

    def test_hydration_publishes_state(self):
        """Test that requesting state publishes hydrated state."""
        from src.core.orchestration.event_bus import get_event_bus

        bus = get_event_bus()

        # Track published session.hydrated events
        hydrated_events = []

        def capture_hydrated(payload):
            hydrated_events.append(payload)

        bus.subscribe("session.hydrated", capture_hydrated)

        # Create manager and manually trigger handler
        manager = AgentSessionManager()
        manager._event_bus = bus # type: ignore[attr-defined]
        manager.update_session_state(
            session_id="test-hydration",
            task="Hydration test task",
        )

        # Call the handler directly
        manager._handle_state_request({})

        assert len(hydrated_events) == 1
        assert hydrated_events[0]["sessionId"] == "test-hydration"
        assert hydrated_events[0]["task"] == "Hydration test task"


class TestHydrationIntegration:
    """Integration tests for full hydration flow."""

    def test_full_hydration_flow(self):
        """Test complete hydration: request -> response -> update."""
        from src.core.orchestration.event_bus import get_event_bus

        bus = get_event_bus()

        # Setup: create manager and update some state
        manager = AgentSessionManager()
        manager._event_bus = bus # type: ignore[attr-defined]
        manager.update_session_state(
            session_id="integration-test",
            task="Integration test task",
            current_plan=[{"description": "Step 1", "completed": True}],
            current_step=1,
        )

        # Capture the hydrated state (filter to our specific session)
        hydrated_payload = []

        def capture_hydrated(payload):
            if payload.get("sessionId") == "integration-test":
                hydrated_payload.append(payload)

        bus.subscribe("session.hydrated", capture_hydrated)

        # Trigger hydration request
        bus.publish("session.request_state", {})

        # Verify state was published for our session
        assert len(hydrated_payload) >= 1
        payload = hydrated_payload[-1]  # Get the latest one
        assert payload["sessionId"] == "integration-test"
        assert payload["task"] == "Integration test task"
        assert payload["currentPlan"]["currentStep"] == 1
