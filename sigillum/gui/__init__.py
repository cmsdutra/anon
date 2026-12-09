"""Interface gráfica desktop (PySide6) do anonimizador de documentos judiciais."""

from __future__ import annotations


def executar_gui() -> int:
    from sigillum.gui.app import executar

    return executar()


__all__ = ["executar_gui"]
