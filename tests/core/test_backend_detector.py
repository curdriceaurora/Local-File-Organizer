"""Unit tests for backend_detector module."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, Mock, patch

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.ci]

# Mock the ollama module before importing backend_detector
# This is required because backend_detector conditionally imports ollama
_mock_ollama = MagicMock()
_original_ollama = sys.modules.get("ollama")
sys.modules["ollama"] = _mock_ollama

import file_organizer.core.backend_detector as backend_detector  # noqa: E402
from file_organizer.core.backend_detector import (  # noqa: E402
    InstalledModel,
    OllamaStatus,
    detect_ollama,
    list_installed_models,
)

# Ensure ollama is available in the backend_detector module namespace
backend_detector.ollama = _mock_ollama

# Note: We don't clean up the mock because:
# 1. Ollama has import issues in this environment (missing socksio dependency)
# 2. Other tests that need ollama will also benefit from the mock
# 3. The test suite was already running with ollama-related issues


class TestDetectOllama:
    """Tests for detect_ollama() function."""

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", False)
    def test_ollama_package_not_available(self):
        """When ollama package not installed, return not installed status."""
        result = detect_ollama()
        assert result.installed is False
        assert result.running is False
        assert result.version is None
        assert result.models_count == 0

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_cli_not_found(self, mock_run, mock_client):
        """When ollama CLI not in PATH and service also unreachable, return not installed."""
        mock_run.side_effect = FileNotFoundError("ollama command not found")
        mock_client.return_value.list.side_effect = ConnectionError("service not reachable")

        result = detect_ollama()

        assert result.installed is False
        assert result.running is False

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_installed_but_not_running(self, mock_run, mock_client):
        """When Ollama CLI installed but service not running."""
        mock_run.return_value = Mock(returncode=0, stdout="ollama version 0.1.0\n")
        mock_client.return_value.list.side_effect = RuntimeError("Connection refused")

        result = detect_ollama()

        assert result.installed is True
        assert result.running is False
        assert result.version == "ollama version 0.1.0"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_installed_and_running(self, mock_run, mock_client):
        """When Ollama fully operational, return running status with model count."""
        mock_run.return_value = Mock(returncode=0, stdout="ollama version 0.1.29\n")
        mock_client.return_value.list.return_value = {
            "models": [
                {"name": "llama2:7b"},
                {"name": "qwen2.5:3b-instruct"},
            ]
        }

        result = detect_ollama()

        assert result.installed is True
        assert result.running is True
        assert result.version == "ollama version 0.1.29"
        assert result.models_count == 2

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_subprocess_timeout(self, mock_run, mock_client):
        """When subprocess times out and service unreachable, return not installed."""
        import subprocess

        mock_run.side_effect = subprocess.TimeoutExpired("ollama", 5)
        mock_client.return_value.list.side_effect = ConnectionError("service not reachable")

        result = detect_ollama()

        assert result.installed is False
        assert result.running is False

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_cli_returns_error(self, mock_run, mock_client):
        """When Ollama CLI returns non-zero exit code and service unreachable."""
        mock_run.return_value = Mock(returncode=1, stdout="")
        mock_client.return_value.list.side_effect = ConnectionError("service not reachable")

        result = detect_ollama()

        assert result.installed is False
        assert result.running is False

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_with_list_response_format(self, mock_run, mock_client):
        """When ollama client returns list instead of dict."""
        mock_run.return_value = Mock(returncode=0, stdout="ollama version 0.1.29\n")
        # Return a list directly instead of dict with "models" key
        mock_client.return_value.list.return_value = [
            {"name": "llama2:7b"},
            {"name": "qwen2.5:3b-instruct"},
        ]

        result = detect_ollama()

        assert result.installed is True
        assert result.running is True
        assert result.models_count == 2

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_ollama_with_list_response_object(self, mock_run, mock_client):
        """When ollama client returns a ListResponse object (new ollama client API)."""
        mock_run.return_value = Mock(returncode=0, stdout="ollama version 0.5.0\n")
        # Simulate the new ollama.ListResponse object (has .models attribute)
        mock_response = MagicMock()
        mock_response.models = [MagicMock(), MagicMock(), MagicMock()]
        # Ensure it's not a dict or list so the hasattr branch is hit
        mock_response.__class__ = type("ListResponse", (), {})
        del mock_response.__iter__  # not iterable like a list
        mock_client.return_value.list.return_value = mock_response

        result = detect_ollama()

        assert result.installed is True
        assert result.running is True
        assert result.models_count == 3

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_cli_not_found_but_service_running(self, mock_run, mock_client):
        """CLI absent but Ollama service reachable — non-fatal CLI check."""
        # CLI not installed
        mock_run.side_effect = FileNotFoundError("ollama not found")
        # Service is reachable
        mock_client.return_value.list.return_value = {"models": [{"name": "llama2:7b"}]}

        result = detect_ollama()

        # Service reachable → installed=True, running=True even without CLI
        assert result.installed is True
        assert result.running is True
        assert result.models_count == 1
        # version stays None (no CLI); UI must handle None gracefully
        assert result.version is None

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    @patch("file_organizer.core.backend_detector.subprocess.run")
    def test_cli_error_code_but_service_running(self, mock_run, mock_client):
        """CLI returns non-zero but service still reachable (Docker remote scenario)."""
        mock_run.return_value = Mock(returncode=1, stdout="")
        mock_client.return_value.list.return_value = {"models": []}

        result = detect_ollama()

        assert result.installed is True
        assert result.running is True
        assert result.version is None


class TestListInstalledModels:
    """Tests for list_installed_models() function."""

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", False)
    def test_ollama_not_available(self):
        """When ollama package not available, return empty list."""
        result = list_installed_models()
        assert result == []

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_success(self, mock_client):
        """Successfully list installed models with metadata."""
        mock_client.return_value.list.return_value = {
            "models": [
                {"name": "llama2:7b", "size": 3825819519, "modified_at": "2024-01-15T10:30:00Z"},
                {
                    "name": "qwen2.5:3b-instruct",
                    "size": 1974030336,
                    "modified_at": "2024-01-20T14:45:00Z",
                },
            ]
        }

        result = list_installed_models()

        assert len(result) == 2
        assert result[0].name == "llama2:7b"
        assert result[0].size == 3825819519
        assert result[1].name == "qwen2.5:3b-instruct"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_empty(self, mock_client):
        """When no models installed, return empty list."""
        mock_client.return_value.list.return_value = {"models": []}

        result = list_installed_models()

        assert result == []

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("file_organizer.core.backend_detector.subprocess.run")
    @patch("ollama.Client")
    def test_list_models_connection_error(self, mock_client, mock_run):
        """When Ollama service not reachable, return empty list."""
        import subprocess

        mock_client.return_value.list.side_effect = ConnectionError("Cannot connect to Ollama")
        # Mock CLI fallback to also fail
        mock_run.side_effect = subprocess.CalledProcessError(1, "ollama")

        result = list_installed_models()

        assert result == []

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_unexpected_format(self, mock_client):
        """When API returns unexpected format, handle gracefully."""
        mock_client.return_value.list.return_value = {"unexpected": "format"}

        result = list_installed_models()

        assert result == []

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_as_list_format(self, mock_client):
        """When API returns list format instead of dict."""
        mock_client.return_value.list.return_value = [
            {"name": "llama2:7b", "size": 3825819519, "modified_at": "2024-01-15T10:30:00Z"},
        ]

        result = list_installed_models()

        assert len(result) == 1
        assert result[0].name == "llama2:7b"
        assert result[0].size == 3825819519

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_as_list_response_object(self, mock_client):
        """When ollama client returns a ListResponse object (new client API)."""
        # Simulate ollama.Model dataclass objects inside the response
        model1 = MagicMock()
        model1.model = "llama2:7b"
        model1.size = 3825819519
        model1.modified_at = "2024-01-15T10:30:00Z"

        model2 = MagicMock()
        model2.model = "qwen2.5:3b-instruct"
        model2.size = 1974030336
        model2.modified_at = "2024-01-20T14:45:00Z"

        mock_response = MagicMock()
        mock_response.models = [model1, model2]
        mock_client.return_value.list.return_value = mock_response

        result = list_installed_models()

        assert len(result) == 2
        assert result[0].name == "llama2:7b"
        assert result[0].size == 3825819519
        assert result[0].modified == "2024-01-15T10:30:00Z"
        assert result[1].name == "qwen2.5:3b-instruct"
        assert result[1].size == 1974030336
        assert result[1].modified == "2024-01-20T14:45:00Z"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("ollama.Client")
    def test_list_models_dict_items_in_list_response(self, mock_client):
        """When ListResponse contains plain dict items (fallback dict path)."""
        mock_response = MagicMock()
        # Models are plain dicts (no .model attribute)
        dict_model = {
            "name": "mistral:7b",
            "size": 4109799670,
            "modified_at": "2024-02-01T09:00:00Z",
        }
        mock_response.models = [dict_model]
        mock_client.return_value.list.return_value = mock_response

        result = list_installed_models()

        assert len(result) == 1
        assert result[0].name == "mistral:7b"
        assert result[0].size == 4109799670
        assert result[0].modified == "2024-02-01T09:00:00Z"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("file_organizer.core.backend_detector.subprocess.run")
    @patch("ollama.Client")
    def test_list_models_fallback_to_cli_json(self, mock_client, mock_run):
        """When Python client fails, fallback to CLI JSON output."""
        mock_client.return_value.list.side_effect = RuntimeError("Client failed")

        mock_run.return_value = Mock(
            returncode=0, stdout='{"models": [{"name": "llama2:7b", "size": 3825819519}]}'
        )

        result = list_installed_models()

        assert len(result) == 1
        assert result[0].name == "llama2:7b"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("file_organizer.core.backend_detector.subprocess.run")
    @patch("ollama.Client")
    def test_list_models_fallback_to_cli_text(self, mock_client, mock_run):
        """When JSON parsing fails, fallback to text output parser."""
        mock_client.return_value.list.side_effect = RuntimeError("Client failed")

        # First call: JSON format fails
        # Second call: Text format succeeds
        mock_run.side_effect = [
            Mock(returncode=1, stdout=""),  # JSON command failed
            Mock(
                returncode=0,
                stdout="NAME                SIZE\nllama2:7b           4.0 GB\nqwen2.5:3b          2.0 GB\n",
            ),
        ]

        result = list_installed_models()

        assert len(result) == 2
        assert result[0].name == "llama2:7b"
        assert result[1].name == "qwen2.5:3b"

    @patch("file_organizer.core.backend_detector.OLLAMA_AVAILABLE", True)
    @patch("file_organizer.core.backend_detector.subprocess.run")
    @patch("ollama.Client")
    def test_list_models_cli_not_found(self, mock_client, mock_run):
        """When CLI not found, return empty list."""
        mock_client.return_value.list.side_effect = RuntimeError("Client failed")
        mock_run.side_effect = FileNotFoundError("ollama not found")

        result = list_installed_models()

        assert result == []


class TestOllamaStatus:
    """Tests for OllamaStatus dataclass."""

    def test_create_not_installed(self):
        status = OllamaStatus(installed=False, running=False)
        assert status.installed is False
        assert status.running is False
        assert status.version is None
        assert status.models_count == 0

    def test_create_with_all_fields(self):
        status = OllamaStatus(installed=True, running=True, version="0.1.29", models_count=5)
        assert status.installed is True
        assert status.running is True
        assert status.version == "0.1.29"
        assert status.models_count == 5


class TestInstalledModel:
    """Tests for InstalledModel dataclass."""

    def test_create_minimal(self):
        model = InstalledModel(name="llama2:7b")
        assert model.name == "llama2:7b"
        assert model.size is None
        assert model.modified is None

    def test_create_with_metadata(self):
        model = InstalledModel(name="qwen2.5:3b", size=1974030336, modified="2024-01-20T14:45:00Z")
        assert model.name == "qwen2.5:3b"
        assert model.size == 1974030336
        assert model.modified == "2024-01-20T14:45:00Z"


class TestDetectOpenAIEndpoint:
    """Tests for detect_openai_endpoint() against a local HTTP server."""

    @pytest.fixture
    def server_url(self):
        import http.server
        import json
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get("Authorization") != "Bearer tok":
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps({"data": [{"id": "qwen3-14b-mlx"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}/v1"
        server.shutdown()

    def test_lists_models_with_valid_key(self, server_url):
        status = backend_detector.detect_openai_endpoint(server_url, "tok")
        assert status.reachable
        assert status.models == ["qwen3-14b-mlx"]

    def test_missing_key_reports_api_key_hint(self, server_url):
        status = backend_detector.detect_openai_endpoint(server_url, None)
        assert not status.reachable
        assert "FO_OPENAI_API_KEY" in (status.error or "")

    def test_wrong_key_reports_rejection(self, server_url):
        status = backend_detector.detect_openai_endpoint(server_url, "bad")
        assert not status.reachable
        assert "rejected" in (status.error or "")

    def test_unreachable_host(self):
        status = backend_detector.detect_openai_endpoint("http://127.0.0.1:1/v1", None, timeout=1)
        assert not status.reachable
        assert "cannot reach" in (status.error or "")

    def test_malformed_url(self):
        status = backend_detector.detect_openai_endpoint("http://[broken", None)
        assert not status.reachable
        assert status.error
