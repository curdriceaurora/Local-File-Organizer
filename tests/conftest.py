"""
Shared test fixtures and configuration for the file_organizer test suite.

Provides version-aware fixtures and skip markers for multi-version testing.
Requires Python 3.11.5+.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

if TYPE_CHECKING:
    from starlette.testclient import TestClient

from file_organizer.api.realtime import realtime_manager
from file_organizer.tui.app import FileOrganizerApp

# Patch-liveness report plugin (#1681): hooks are re-exported so pytest
# discovers them on this conftest. Inert unless FO_PATCH_LIVENESS_REPORT
# is set to a report path; never fails a test either way.
from tests._plugins.patch_liveness import (  # noqa: F401
    pytest_configure,
    pytest_runtest_setup,
    pytest_runtest_teardown,
    pytest_sessionfinish,
    pytest_unconfigure,
)

# Review-regression fixtures include intentionally failing `test_*.py` files used as detector input.
# Ignore them in normal pytest discovery so they don't execute as real tests in full-suite CI runs.
collect_ignore_glob = [
    # Review-regression fixtures contain intentionally failing test_*.py files used
    # as detector input — exclude from normal pytest discovery.
    "fixtures/review_regressions/**/tests/test_*.py",
]

# Playwright browser tests require the `playwright` package and a browser install.
# When playwright is NOT installed (the common case for default `pytest tests/`),
# importing tests/playwright/conftest.py would raise ImportError at collection time.
# Exclude the directory only in that case. The dedicated Playwright E2E CI job
# installs the package and therefore collects and runs them.
# Run explicitly: pytest tests/playwright/ --browser chromium --override-ini='addopts='
try:
    import playwright  # noqa: F401
except ImportError:
    collect_ignore_glob.append("playwright/**")

# cv2 (opencv-python) is imported lazily inside video service functions, so the
# first real `import cv2` in a test run can land at an arbitrary point in
# collection/execution order. Several tests mock `sys.modules["cv2"]` (and run
# on background threads via executor/watch-loop tests), and a first cold
# import racing against that sys.modules mutation can abort cv2's own package
# init partway through — leaving `cv2.dnn` cached as a real submodule while
# the top-level `cv2` entry is evicted, so every later `import cv2` in the
# same process repeats the same failure
# (AttributeError: module 'cv2.dnn' has no attribute 'DictValue').
# Importing it for real here, before any test can mock or race it, ensures
# `sys.modules["cv2"]` is always the fully-initialized real module that
# `unittest.mock.patch.dict` restores after each test.
try:
    import cv2  # noqa: F401
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Version-aware fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def python_version() -> tuple[int, int]:
    """Return the current Python (major, minor) version tuple.

    Useful for tests that need to branch logic based on runtime version.
    """
    return sys.version_info[:2]


@pytest.fixture
def python_version_string() -> str:
    """Return a human-readable Python version string like '3.12.1'."""
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


@pytest.fixture
def is_py311_plus() -> bool:
    """True when running on Python 3.11 or later (always True for this project)."""
    return sys.version_info >= (3, 11)


# ---------------------------------------------------------------------------
# Skip markers
# ---------------------------------------------------------------------------

skip_below_py311 = pytest.mark.skipif(
    sys.version_info < (3, 11),
    reason="Requires Python 3.11+",
)

skip_below_py312 = pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="Requires Python 3.12+",
)


# ---------------------------------------------------------------------------
# Shared test fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def default_api_auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give tests a non-placeholder API JWT secret unless they override it."""
    if "FO_API_AUTH_JWT_SECRET" not in os.environ:
        monkeypatch.setenv("FO_API_AUTH_JWT_SECRET", "test-secret-32-bytes-minimum-key!!")


@pytest.fixture(autouse=True)
def _skip_setup_wizard():
    """Bypass the setup wizard so the main app view is always shown."""
    with patch.object(FileOrganizerApp, "_check_setup_needed", return_value=False):
        yield


@pytest.fixture(autouse=True)
def reset_realtime_state() -> None:
    """Reset realtime manager state between tests."""
    realtime_manager.reset()
    yield
    realtime_manager.reset()


def _drop_closed_stream_sinks() -> None:
    """Remove any loguru or stdlib logging handler bound to a *closed* stream.

    Root cause (xdist-only): ``api.main.configure_logging()`` — invoked by
    ``create_app()`` and guarded by the module-global ``_LOGGING_CONFIGURED`` —
    binds an ``enqueue=True`` loguru sink, backed by a background writer thread,
    to whatever ``sys.stdout`` is live at first-call time. When that first call
    happens inside a per-test output-capture buffer (pytest capture / Typer's
    ``CliRunner``), the sink stays bound to a stream that closes when the test
    ends. Any later loguru write in the same worker then raises
    ``ValueError: I/O operation on closed file`` from the background thread and
    loguru appends its ``--- End of logging error ---`` banner to whatever is
    being captured — corrupting the benchmark ``--json`` payload and starving
    the ASGI portal thread (search-endpoint 60s timeouts). The same failure
    mode exists for any stdlib ``StreamHandler`` a dependency leaves bound to a
    closed capture buffer via ``logging.basicConfig()``.

    A handler whose stream is already closed can only ever error, so removing it
    is always safe. We target *only* closed-stream handlers, leaving loguru's
    healthy default stderr sink (and every live handler) untouched — so tests
    that assert on captured log output keep working.
    """
    # --- loguru: remove only handlers whose StreamSink wraps a closed stream ---
    try:
        from loguru import logger

        core = getattr(logger, "_core", None)
        handlers = dict(getattr(core, "handlers", {})) if core is not None else {}
        for handler_id, handler in handlers.items():
            sink = getattr(handler, "_sink", None)
            stream = getattr(sink, "_stream", None)
            if stream is not None and getattr(stream, "closed", False):
                try:
                    logger.remove(handler_id)
                except (ValueError, RuntimeError):
                    pass
    except Exception:  # logging cleanup must never fail a test
        pass

    # --- stdlib: same treatment for root + named loggers ---
    try:
        import logging

        loggers = [logging.getLogger()]
        loggers += [
            logger_obj
            for logger_obj in list(logging.root.manager.loggerDict.values())
            if isinstance(logger_obj, logging.Logger)
        ]
        for lg in loggers:
            for handler in list(getattr(lg, "handlers", ())):
                stream = getattr(handler, "stream", None)
                if stream is not None and getattr(stream, "closed", False):
                    lg.removeHandler(handler)
    except Exception:  # logging cleanup must never fail a test, least of all at teardown
        pass


@pytest.fixture(autouse=True)
def reset_api_logging_config() -> None:
    """Keep a leaked ``enqueue=True`` loguru sink from poisoning later tests.

    See ``_drop_closed_stream_sinks`` for the full mechanism. We sweep at
    *setup* — the reliable point, because the poisoning test's capture buffer is
    already closed by the time the next test starts — and again at teardown as a
    backstop. After teardown we also clear ``api.main._LOGGING_CONFIGURED`` so a
    subsequent ``create_app()`` re-runs ``configure_logging()`` and rebinds its
    sink against the then-current stream instead of a stale one.
    """
    _drop_closed_stream_sinks()
    yield
    _drop_closed_stream_sinks()
    api_main = sys.modules.get("file_organizer.api.main")
    if api_main is not None and getattr(api_main, "_LOGGING_CONFIGURED", False):
        api_main._LOGGING_CONFIGURED = False


@pytest.fixture(autouse=True)
def clear_leaked_running_loop() -> None:
    """Clear any leaked running event loop from the thread-local state.

    Playwright's sync API uses greenlets and leaves the event loop marked as running
    in the thread-local state even after the Playwright test has paused or finished.
    This prevents subsequent async tests from running their own event loops.
    We clear the running loop if there is no active asyncio task currently executing.
    """
    import asyncio
    import asyncio.events

    try:
        if asyncio.events._get_running_loop() is not None:
            try:
                task = asyncio.current_task()
            except RuntimeError:
                task = None
            if task is None:
                asyncio.events._set_running_loop(None)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def ensure_default_event_loop(request: pytest.FixtureRequest) -> None:
    """Ensure sync tests can instantiate asyncio-bound widgets across Python versions.

    Some Textual widgets allocate ``asyncio.Lock`` during ``__init__``. On Python 3.9,
    after async tests run, the default loop policy can be left with no current loop
    in the main thread, which raises ``RuntimeError`` for later sync widget tests.
    This fixture gives each sync test an explicit default loop; async tests use
    ``pytest-asyncio``/``anyio`` loop management and are skipped here.
    """
    import inspect

    # Skip if the test is an async test managed by pytest-asyncio or anyio
    if (
        request.node.get_closest_marker("asyncio")
        or request.node.get_closest_marker("anyio")
        or inspect.iscoroutinefunction(request.node.obj)
    ):
        yield
        return

    # Skip for playwright E2E tests, which manage their own browser loops
    if request.node.get_closest_marker("playwright") or "playwright" in request.node.nodeid:
        yield
        return

    # Check if there is already a running loop in the current thread
    try:
        loop = asyncio.get_running_loop()
        if loop.is_running():
            yield
            return
    except RuntimeError:
        pass

    created_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(created_loop)

    yield

    created_loop.close()
    asyncio.set_event_loop(None)


@pytest.fixture
def mock_text_model() -> MagicMock:
    """Create a mock TextModel that returns deterministic responses.

    Returns:
        A MagicMock mimicking the TextModel interface.
    """
    model = MagicMock()
    model.generate.return_value = "Mock AI response for testing."
    model.generate_streaming.return_value = iter(["Mock ", "response."])
    model.is_initialized = True
    model._initialized = True
    model.config = MagicMock()
    model.config.name = "mock-model:test"
    return model


@pytest.fixture
def mock_ollama() -> MagicMock:
    """Create a mock Ollama client.

    Returns:
        A MagicMock mimicking the ollama.Client interface.
    """
    client = MagicMock()
    client.list.return_value = {
        "models": [
            {"name": "qwen2.5:3b-instruct-q4_K_M", "size": "1.9 GB"},
            {"name": "qwen2.5vl:7b-q4_K_M", "size": "6.0 GB"},
        ]
    }
    client.show.return_value = {"name": "test-model"}
    client.generate.return_value = {"response": "Test output", "total_duration": 1_000_000_000}
    return client


@pytest.fixture
def sample_config_dir(tmp_path: Path) -> Path:
    """Create a temporary directory for configuration files.

    Returns:
        Path to the temp config directory.
    """
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    return config_dir


@pytest.fixture
def sample_files_dir(tmp_path: Path) -> Path:
    """Create a temporary directory with sample files for testing.

    Returns:
        Path to the temp directory containing sample files.
    """
    d = tmp_path / "samples"
    d.mkdir()
    (d / "document.txt").write_text("Sample document content for testing.")
    (d / "notes.md").write_text("# Notes\n\n- Item 1\n- Item 2\n")
    (d / "data.csv").write_text("col1,col2\nval1,val2\n")
    return d


# ---------------------------------------------------------------------------
# NLTK test fixtures for hermeticity (Issue #470)
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_nltk_tokenizer() -> MagicMock:
    """Create a mock NLTK word_tokenize function.

    Returns a list of tokens that mimics NLTK tokenization behavior.
    """
    tokenizer_mock = MagicMock()

    def tokenize_text(text: str) -> list[str]:
        """Simple tokenizer that splits on whitespace and punctuation."""
        import re

        # Simple regex-based tokenization
        tokens = re.findall(r"\b\w+\b", text.lower())
        return tokens

    tokenizer_mock.side_effect = tokenize_text
    return tokenizer_mock


@pytest.fixture
def mock_nltk_stopwords() -> MagicMock:
    """Create a mock NLTK stopwords corpus.

    Returns a mock that provides English stopwords without requiring downloads.
    """
    stopwords_mock = MagicMock()

    # Minimal English stopwords set
    english_stopwords = {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "has",
        "he",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "will",
        "with",
        "i",
        "you",
        "we",
        "they",
        "she",
        "him",
        "her",
        "me",
        "us",
        "can",
        "could",
        "would",
        "should",
        "do",
        "does",
        "did",
        "have",
        "having",
        "not",
        "no",
        "nor",
        "so",
        "than",
        "too",
        "very",
        "just",
        "own",
        "same",
    }

    def get_stopwords(language: str = "english") -> set[str]:
        """Return a minimal set of stopwords."""
        if language == "english":
            return english_stopwords
        return set()

    stopwords_mock.words.side_effect = get_stopwords
    return stopwords_mock


@pytest.fixture
def mock_nltk_lemmatizer() -> MagicMock:
    """Create a mock NLTK WordNetLemmatizer.

    Returns a mock lemmatizer that performs basic lemmatization.
    """
    lemmatizer_class = MagicMock()
    lemmatizer_instance = MagicMock()

    def lemmatize(word: str, pos: str = "n") -> str:
        """Simple lemmatization - just return the word."""
        # In real lemmatization, this would transform words to their base form
        # For testing, we just return the word as-is
        return word.lower()

    lemmatizer_instance.lemmatize.side_effect = lemmatize
    lemmatizer_class.return_value = lemmatizer_instance
    return lemmatizer_class


@pytest.fixture
def mock_nltk_freqdist() -> MagicMock:
    """Create a mock NLTK FreqDist class.

    Returns a mock frequency distribution that supports most_common().
    """
    freqdist_class = MagicMock()

    def create_freq_dist(words: list[str]) -> MagicMock:
        """Create a mock FreqDist instance."""
        from collections import Counter

        freq_dist_instance = MagicMock()
        word_counts = Counter(words)

        def most_common(n: int | None = None) -> list[tuple[str, int]]:
            """Return the most common words."""
            return word_counts.most_common(n)

        freq_dist_instance.most_common.side_effect = most_common
        return freq_dist_instance

    freqdist_class.side_effect = create_freq_dist
    return freqdist_class


@pytest.fixture
def mock_nltk_ensure_data_no_op() -> None:
    """Fixture that ensures ensure_nltk_data() doesn't create directories.

    When used, mocks ensure_nltk_data() to be a no-op, preventing any
    filesystem operations during test setup.

    Usage:
        def test_something(mock_nltk_ensure_data_no_op):
            # ensure_nltk_data() is mocked as a no-op
            ...
    """
    from unittest.mock import patch

    with patch("file_organizer.utils.text_processing.ensure_nltk_data"):
        yield


@pytest.fixture
def isolated_nltk_environment() -> None:
    """Fixture that simulates a clean container without NLTK corpus.

    As of WP-4.4 (#1234) text processing no longer depends on NLTK or any
    downloadable corpus: stopwords are vendored and stemming uses the pure-Python
    ``snowballstemmer`` package. There is therefore nothing to isolate — the module
    is already fully offline and deterministic. This fixture is retained so the
    hermeticity tests (which assert offline behavior) keep their intent, and now
    pass trivially.

    Usage:
        def test_something_without_nltk(isolated_nltk_environment):
            # Text processing runs fully offline (no NLTK, no corpus).
            ...
    """
    # No-op: the module is offline by construction; nothing to patch.
    return None


# ---------------------------------------------------------------------------
# Database fixtures for API tests
# ---------------------------------------------------------------------------


@pytest.fixture
def db_session() -> MagicMock:
    """Create a mock database session for API tests.

    Used for dependency injection in tests that require a database session
    but don't need a real database connection.

    Returns:
        A MagicMock session object suitable for API testing.
    """
    from sqlalchemy.orm import Session

    session = MagicMock(spec=Session)
    return session


# ---------------------------------------------------------------------------
# Web route test fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def web_client_builder(tmp_path: Path):
    """Factory fixture for creating web test clients with customizable settings.

    Centralizes _build_client logic to avoid duplication across test files.

    Returns:
        A callable that creates TestClient instances with specified options.
    """
    from starlette.testclient import TestClient

    from file_organizer.api.main import create_app
    from file_organizer.api.test_utils import build_test_settings

    def _build(allowed_paths: list[str] | None = None, auth_enabled: bool = False) -> TestClient:
        """Build a test client with the specified settings.

        Args:
            allowed_paths: List of allowed directory paths. Defaults to [str(tmp_path)].
            auth_enabled: Whether authentication is enabled. Defaults to False.

        Returns:
            A FastAPI TestClient for the app.
        """
        if allowed_paths is None:
            allowed_paths = [str(tmp_path)]
        settings = build_test_settings(
            tmp_path,
            allowed_paths=allowed_paths,
            auth_overrides={"auth_enabled": auth_enabled},
        )
        app = create_app(settings)
        return TestClient(app)

    return _build


def get_csrf_token(client: TestClient, seed_url: str = "/ui/") -> str:
    """Seed the CSRF cookie via a GET request and return the token value.

    The CSRF middleware sets the ``_csrf_token`` cookie on every GET response.
    ``TestClient`` (httpx) stores it in its cookie jar so subsequent POSTs
    through the same client automatically include the cookie.

    Prefer :func:`get_csrf_headers` for POST requests that use FastAPI
    ``Form(...)`` parameters — passing the token via ``x-csrf-token`` header
    avoids the body-consumption issue described in :func:`get_csrf_headers`.

    Raises ``AssertionError`` if the cookie was not set, failing the test with
    a clear message rather than a confusing 403 downstream.
    """
    client.get(seed_url)
    token = client.cookies.get("_csrf_token", "")
    assert token, (
        f"CSRF cookie '_csrf_token' was not set by GET {seed_url!r} — check middleware registration"
    )
    return token


def get_csrf_headers(client: TestClient, seed_url: str = "/ui/") -> dict[str, str]:
    """Seed the CSRF cookie and return a headers dict with the token.

    Use this instead of adding ``csrf_token`` to form data when the POST
    handler uses FastAPI ``Form(...)`` parameters.  When the CSRF middleware
    calls ``request.form()`` to locate the form-field token, it internally
    calls ``request.stream()``, which marks the body as consumed in
    Starlette's ``BaseHTTPMiddleware`` caching layer; the route handler then
    receives an empty body and all ``Form`` parameters are empty strings.
    Sending the token via ``x-csrf-token`` is read from headers only, leaving
    the body stream intact for FastAPI's ``Form(...)`` dependency injection.
    """
    token = get_csrf_token(client, seed_url=seed_url)
    return {"x-csrf-token": token}


@pytest.fixture
def mock_marketplace_service() -> MagicMock:
    """Create a marketplace service mock with deterministic test behavior.

    Configured with:
    - list_plugins() returns ([], 0) - empty list with count
    - list_installed() returns [] - empty list, iterable for rendering
    - install() returns stable object with name/version (no MagicMock string variation)

    Returns:
        A MagicMock configured as MarketplaceService instance.
    """
    mock_instance = MagicMock()
    mock_instance.list_plugins.return_value = ([], 0)
    mock_instance.list_installed.return_value = []

    # Configure install() to return a stable object with name/version attributes
    # Prevents non-deterministic responses if tests assert on flash messages
    installed_plugin = MagicMock()
    installed_plugin.name = "test-plugin"
    installed_plugin.version = "1.0.0"
    installed_plugin.source_url = "https://example.com/test-plugin.zip"
    mock_instance.install.return_value = installed_plugin

    return mock_instance


# ---------------------------------------------------------------------------
# Step 3: global setup-gate bypass for all CLI-invoking tests.
# ---------------------------------------------------------------------------
# The first-run setup gate now lives in `cli.main.main_callback` and runs
# for every non-allowlisted command. Existing CLI smoke/contract tests
# don't pre-mark setup as complete (they assumed the command-level gate
# they patched explicitly), so the gate would block them and break
# dozens of pre-existing tests.
#
# This autouse fixture patches `cli.organize._check_setup_completed` to
# return True for ALL tests project-wide. The gate in `cli.main` imports
# this function LAZILY (inside the callback body via
# `from file_organizer.cli.organize import _check_setup_completed`) rather than at
# module level, so each invocation re-fetches the attribute from
# `cli.organize` — patching the origin module is therefore correct.
# Tests that specifically exercise the gate must opt out by adding
# `@pytest.mark.uses_setup_gate`.
# Those tests configure the on-disk `setup_completed` flag via a
# tmp_path config dir and need the gate to actually run.
@pytest.fixture(autouse=True)
def _bypass_setup_gate(request: pytest.FixtureRequest) -> object:
    """Default-bypass the global setup gate; opt-out via `uses_setup_gate` marker."""
    if request.node.get_closest_marker("uses_setup_gate") is not None:
        yield
        return
    from unittest.mock import patch

    with patch("file_organizer.cli.organize._check_setup_completed", return_value=True):
        yield
