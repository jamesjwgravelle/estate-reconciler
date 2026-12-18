"""triage: a human review layer for any AI-assisted checking tool.

A tool converts its results into the common format (model.Report). This package then writes
a triage report (red first, with what to verify and the evidence for each item), a sign-off
sheet for the reviewer, and an audit record of who decided what. It knows nothing about any
particular tool and uses only the standard library, so it can be lifted into its own repository.
"""
from .model import BASES, DECISIONS, FORMAT_VERSION, RESULTS, RISKS, Evidence, Item, Report, SecondOpinion, validate

__all__ = ["BASES", "DECISIONS", "FORMAT_VERSION", "RESULTS", "RISKS", "Evidence", "Item", "Report",
           "SecondOpinion", "validate"]
