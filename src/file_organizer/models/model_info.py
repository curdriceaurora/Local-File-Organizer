"""Shared metadata for model catalogues, independent of registry initialization."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ModelInfo:
    """Metadata about an available AI model.

    Args:
        name: Ollama model tag (e.g. ``qwen2.5:3b-instruct-q4_K_M``).
        model_type: Category - ``text``, ``vision``, or ``audio``.
        size: Approximate download size (e.g. ``"1.9 GB"``).
        quantization: Quantization level (e.g. ``"q4_K_M"``).
        description: Short human-readable description.
        installed: Whether the model is currently available locally.
    """

    name: str
    model_type: str
    size: str
    quantization: str
    description: str
    installed: bool = False
