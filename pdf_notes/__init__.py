"""Starter project for extracting and naming PDF pages from orchestral sheet music."""

from .core import PageAnalysis, RuleBasedExtractor, build_output_name, extract_from_pdf

__all__ = ["PageAnalysis", "RuleBasedExtractor", "build_output_name", "extract_from_pdf"]
