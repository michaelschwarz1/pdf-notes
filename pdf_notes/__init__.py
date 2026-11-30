"""Extrahiert und benennt Einzelstimmen aus eingescannten Notensätzen."""

from .core import PageAnalysis, build_output_name, extract_from_pdf
from .instruments import PartLabel, parse_part_label
from .version import __version__

__all__ = ["__version__", "PageAnalysis", "PartLabel", "build_output_name", "extract_from_pdf", "parse_part_label"]
