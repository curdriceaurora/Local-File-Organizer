"""Lazy loading infrastructure for Typer to improve CLI startup latency."""

from __future__ import annotations

import importlib
import typing
from collections import OrderedDict

import typer
import typer.core
import typer.main

from file_organizer.cli._typer_compat import Command, Context, HelpFormatter, Parameter

# Mapping of command/group name -> (module_path, attribute_name, short_help)
LAZY_COMMANDS: dict[str, tuple[str, str, str]] = {
    "config": ("file_organizer.cli.config_cli", "config_app", "Manage configuration and profiles."),
    "model": ("file_organizer.cli.models_cli", "model_app", "Manage AI models."),
    "autotag": ("file_organizer.cli.autotag_v2", "autotag_app", "Automatically tag files."),
    "benchmark": ("file_organizer.cli.benchmark", "benchmark_app", "Run performance benchmarks."),
    "copilot": ("file_organizer.cli.copilot", "copilot_app", "AI assistant for file operations."),
    "daemon": ("file_organizer.cli.daemon", "daemon_app", "Run the background file watcher."),
    "dedupe": ("file_organizer.cli.dedupe_v2", "dedupe_app", "Find and manage duplicate files."),
    "rules": ("file_organizer.cli.rules", "rules_app", "Manage automated organization rules."),
    "setup": ("file_organizer.cli.setup", "setup_app", "Initial configuration wizard."),
    "suggest": ("file_organizer.cli.suggest", "suggest_app", "Get AI suggestions for files."),
    "update": ("file_organizer.cli.update", "update_app", "Update the application."),
    "api": (
        "file_organizer.cli.api",
        "api_app",
        "Remote API operations via the official Python client.",
    ),
    "api-keys": (
        "file_organizer.cli.api_keys",
        "api_keys_app",
        "Manage API keys locally.",
    ),
    "marketplace": (
        "file_organizer.cli.marketplace",
        "marketplace_app",
        "Browse and manage marketplace plugins.",
    ),
}

DEVELOPER_ONLY_COMMANDS: frozenset[str] = frozenset({"benchmark", "docs"})
"""Commands excluded from the public product capability registry."""

COMMAND_CATEGORIES: dict[str, str] = {
    # Core
    "start": "Core",
    "quickstart": "Core",
    "setup": "Core",
    "organize": "Core",
    "preview": "Core",
    "search": "Core",
    "analyze": "Core",
    # Interfaces
    "serve": "Interfaces",
    "desktop": "Interfaces",
    "tui": "Interfaces",
    "api": "Interfaces",
    "api-keys": "Interfaces",
    # Automation
    "autotag": "Automation",
    "dedupe": "Automation",
    "rules": "Automation",
    "daemon": "Automation",
    "suggest": "Automation",
    # Advanced
    "analytics": "Advanced",
    "benchmark": "Advanced",
    "config": "Advanced",
    "copilot": "Advanced",
    "doctor": "Advanced",
    "docs": "Advanced",
    "hardware-info": "Advanced",
    "history": "Advanced",
    "marketplace": "Advanced",
    "model": "Advanced",
    "profile": "Advanced",
    "recover": "Advanced",
    "redo": "Advanced",
    "undo": "Advanced",
    "update": "Advanced",
    "version": "Advanced",
}

HELP_CATEGORY_ORDER: tuple[str, ...] = ("Core", "Interfaces", "Automation", "Advanced")


class LazyCommandProxy(typer.core.TyperGroup):
    """A proxy for a Typer/Click group that defers importing its module.

    Subclasses ``typer.core.TyperGroup`` (rather than a plain Click group)
    so it is built on whichever Command base typer's own dispatch expects
    for a given typer version -- see cli/_typer_compat.py. ``list_commands``/
    ``get_command`` duck-type on the *loaded* command instead of asserting
    a specific Group class, since the loaded command may itself be a real
    ``click.Group`` (a hand-written, non-Typer command module).
    """

    def __init__(self, name: str, module_name: str, attr_name: str, help_text: str) -> None:
        """Initialize the proxy with the target module and command name."""
        super().__init__(name=name, help=help_text)
        self.module_name = module_name
        self.attr_name = attr_name
        self._real_cmd: Command | None = None

    def _load(self) -> Command:
        """Load and return the Click command or group referenced by this proxy, caching the result for subsequent calls.

        If the referenced attribute is a `typer.Typer`, it is converted to a Click group; otherwise the attribute is treated as a `click.Command` and returned as-is.

        Returns:
            click.Command: The resolved Click command or group.
        """
        if self._real_cmd is None:
            module = importlib.import_module(self.module_name)
            obj = getattr(module, self.attr_name)
            if isinstance(obj, typer.Typer):
                self._real_cmd = typer.main.get_group(obj)
            else:
                self._real_cmd = obj
        return self._real_cmd

    def invoke(self, ctx: Context) -> typing.Any:
        """Invoke the proxied command using the provided Click context.

        Parameters:
            ctx (click.Context): The Click context to pass to the underlying command.

        Returns:
            typing.Any: The value returned by the underlying command's `invoke` call.
        """
        return self._load().invoke(ctx)

    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        """Delegate argument parsing to the lazily loaded command.

        Parameters:
            ctx (click.Context): Invocation context passed through to the real command.
            args (list[str]): The argument list to parse.

        Returns:
            list[str]: The list of remaining/unconsumed arguments after parsing.
        """
        remaining: list[str] = self._load().parse_args(ctx, args)
        return remaining

    def get_params(self, ctx: Context) -> list[Parameter]:
        """Delegate parameter retrieval to the lazily-loaded command.

        Returns:
            list[click.Parameter]: The parameters defined by the underlying command.
        """
        params: list[Parameter] = self._load().get_params(ctx)
        return params

    def list_commands(self, ctx: Context) -> list[str]:
        """Return the subcommand names from the loaded command when that command implements a group interface.

        Duck-types on ``list_commands`` rather than checking against a
        specific Group class: the loaded command may be a Typer app's own
        group (built on typer's vendored Click fork) or a hand-written real
        ``click.Group`` (e.g. cli/profile.py) -- both expose the same method.

        Returns:
            list[str]: The subcommand names provided by the loaded command, or an empty list if the loaded command does not provide `list_commands`.
        """
        cmd = self._load()
        list_commands = getattr(cmd, "list_commands", None)
        if list_commands is not None:
            return typing.cast("list[str]", list_commands(ctx))
        return []

    def get_command(self, ctx: Context, cmd_name: str) -> Command | None:
        """Delegate retrieval of a subcommand to the loaded command when that command is a group.

        Parameters:
            ctx (click.Context): Invocation context used for command lookup.
            cmd_name (str): Name of the subcommand to retrieve.

        Returns:
            click.Command | None: The resolved subcommand if found, `None` otherwise.
        """
        cmd = self._load()
        get_command = getattr(cmd, "get_command", None)
        if get_command is not None:
            return typing.cast("Command | None", get_command(ctx, cmd_name))
        return None


class LazyTyperGroup(typer.core.TyperGroup):
    """A TyperGroup that integrates with LazyCommandProxy for deferred loading."""

    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        """Stash presentation-flag presence in ctx.meta before Click consumes args.

        Click's ``Group.parse_args`` calls ``resolve_command``, which removes
        ``--help`` / ``-h`` from ``ctx.args`` before the group callback fires.
        By the time ``main_callback`` runs, the flags are gone and
        ``ctx.resilient_parsing`` is ``False`` (it is only ``True`` during
        shell-completion parsing, not for ``--help``).  Stashing the flag here
        gives ``main_callback`` a reliable signal to bypass the first-run setup
        gate when the user just wants help text.

        Parameters:
            ctx (click.Context): The Click invocation context.
            args (list[str]): Raw argument list before Click's parsing pass.

        Returns:
            list[str]: Remaining/unconsumed arguments after parsing.
        """
        # Only inspect tokens before the end-of-options marker (``--``).
        # Tokens after ``--`` are positional values and should not be
        # mistaken for a help invocation (e.g. ``fo search -- --help``
        # must NOT bypass the setup gate).
        # Only ``--help`` is checked, not ``-h``: this CLI does not register
        # ``-h`` as a help alias (Click's default help option is ``--help``
        # only), so ``-h`` can legitimately appear as a value to another
        # option (e.g. ``--type -h``) and must not trigger a gate bypass.
        args_before_terminator = args[: args.index("--")] if "--" in args else args
        ctx.meta["help_requested"] = "--help" in args_before_terminator
        # Command-local ``--json`` is parsed only after the root callback, but
        # the first-run setup gate executes inside that callback. Preserve the
        # raw intent so even setup-gate failures honor the JSON-only stdout
        # contract. The root ``--json`` option remains the canonical source
        # for normal command execution.
        ctx.meta["json_requested"] = "--json" in args_before_terminator
        return super().parse_args(ctx, args)

    def list_commands(self, ctx: Context) -> list[str]:
        """Return a combined list of available command names including lazy-registered commands.

        Returns:
            list[str]: Sorted list of unique command names exposed by this group.
        """
        rv = super().list_commands(ctx)
        rv.extend(LAZY_COMMANDS.keys())
        return sorted(set(rv))

    def get_command(self, ctx: Context, cmd_name: str) -> Command | None:
        """Resolve a command by name, returning a LazyCommandProxy for entries registered in LAZY_COMMANDS.

        If `cmd_name` is present in LAZY_COMMANDS, a LazyCommandProxy configured with the registered
        module, attribute, and help text is returned; otherwise the base class resolution is used.

        Parameters:
            ctx (click.Context): The Click context for command resolution.
            cmd_name (str): The command name to resolve; if this name exists in LAZY_COMMANDS a proxy is returned.

        Returns:
            click.Command | None: A `LazyCommandProxy` or other `click.Command` when found, `None` if no command matches.
        """
        command: Command | None
        if cmd_name in LAZY_COMMANDS:
            module_name, attr_name, help_text = LAZY_COMMANDS[cmd_name]
            command = LazyCommandProxy(cmd_name, module_name, attr_name, help_text)
        else:
            command = super().get_command(ctx, cmd_name)

        if command is not None:
            command.__dict__["rich_help_panel"] = (
                f"{COMMAND_CATEGORIES.get(cmd_name, 'Advanced')} Commands"
            )
        return command

    def format_commands(self, ctx: Context, formatter: HelpFormatter) -> None:
        """Render top-level commands grouped by user-facing complexity tiers."""
        command_rows: list[tuple[str, Command]] = []
        for subcommand in self.list_commands(ctx):
            cmd = self.get_command(ctx, subcommand)
            if cmd is None or cmd.hidden:
                continue
            command_rows.append((subcommand, cmd))

        if not command_rows:
            return

        max_len = max(len(name) for name, _ in command_rows)
        formatter_width = formatter.width or 80
        limit = formatter_width - 6 - max_len
        if limit < 10:
            limit = 10

        grouped: OrderedDict[str, list[tuple[str, str]]] = OrderedDict(
            (category, []) for category in HELP_CATEGORY_ORDER
        )
        for name, cmd in sorted(command_rows, key=lambda item: item[0]):
            category = COMMAND_CATEGORIES.get(name, "Advanced")
            grouped.setdefault(category, []).append((name, cmd.get_short_help_str(limit)))

        for category, rows in grouped.items():
            if not rows:
                continue
            with formatter.section(f"{category} Commands"):
                formatter.write_dl(rows)
