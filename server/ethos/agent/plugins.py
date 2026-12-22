"""Dynamic Plugin System (Hermes-style PluginContext API)."""

import importlib.util
from pathlib import Path
from typing import Any, Callable, Dict, List

from .tools import ToolRegistry


class PluginContext:
    """Public API exposed to external plugins."""

    def __init__(
        self,
        plugin_name: str,
        registry: ToolRegistry,
        register_hook_fn: Callable[[str, Callable[..., Any]], None],
    ) -> None:
        self.plugin_name = plugin_name
        self._registry = registry
        self._register_hook = register_hook_fn
        self.logs: List[str] = []

    def register_tool(
        self,
        func: Callable[..., Any],
        name: str = "",
        description: str = "",
    ) -> Callable[..., Any]:
        return self._registry.register(
            func,
            name=name or None,
            description=description or None,
        )

    def register_hook(self, event: str, fn: Callable[..., Any]) -> None:
        self._register_hook(event, fn)

    def log(self, message: str) -> None:
        self.logs.append(f"[{self.plugin_name}] {message}")


class PluginLoader:
    """Discovers and loads Python plugins from plugins_dir (*.py)."""

    def __init__(self, plugins_dir: Path) -> None:
        self.plugins_dir = plugins_dir.resolve()
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self.loaded_plugins: List[str] = []

    def load_all(
        self,
        registry: ToolRegistry,
        register_hook_fn: Callable[[str, Callable[..., Any]], None],
    ) -> List[str]:
        loaded: List[str] = []
        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            plugin_name = py_file.stem
            spec = importlib.util.spec_from_file_location(f"agent_plugin_{plugin_name}", py_file)
            if not spec or not spec.loader:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            setup_fn = getattr(module, "setup", None)
            if callable(setup_fn):
                ctx = PluginContext(plugin_name, registry, register_hook_fn)
                setup_fn(ctx)
                loaded.append(plugin_name)
        self.loaded_plugins = loaded
        return loaded
