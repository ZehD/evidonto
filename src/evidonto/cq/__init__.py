"""Competency questions."""

from evidonto.cq.generate import generate_from_vocabulary, generate_with_llm
from evidonto.cq.sparql import CQResult, compile_cq, run_cqs

__all__ = ["CQResult", "compile_cq", "generate_from_vocabulary", "generate_with_llm", "run_cqs"]
