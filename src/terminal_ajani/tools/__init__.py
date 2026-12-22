"""Araç kayıt yardımcıları."""

from __future__ import annotations

from .apps import AppLauncher, register_app_tools
from .base import ToolOutput, ToolRegistry, ToolSpec
from .files import register_file_tools
from .hardware import register_hardware_tools
from .processes import register_process_tools
from .screen import register_screen_tools
from .terminal import TerminalManager, register_terminal_tools

__all__ = [
    "AppLauncher", "TerminalManager", "ToolOutput", "ToolRegistry", "ToolSpec", "register_all",
]


def register_all(registry: ToolRegistry, config, terminals: TerminalManager, launcher: AppLauncher) -> None:
    register_terminal_tools(registry, terminals, config)
    register_app_tools(registry, launcher)
    register_hardware_tools(registry)
    register_process_tools(registry)
    register_file_tools(registry, config)
    register_screen_tools(registry, config.screenshots_dir)
