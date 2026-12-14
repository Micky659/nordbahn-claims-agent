"""railclaim: an agentic delay-compensation desk for a fictional rail operator (Nordbahn).

A passenger writes in free text; three LLM agents and three tools turn it into a decision and a reply:
intake (extracts the claim) -> resolver (verifies it with tools) -> writer (answers with citations).
"""

from .pipeline import handle_claim

__all__ = ["handle_claim"]
