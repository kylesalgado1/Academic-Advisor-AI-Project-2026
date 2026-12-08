"""Typed repositories over the schema; the only code that runs SQL on it.

Obtain them from a unit of work (``Database.read()`` / ``Database.write()``
in ``academic_advisor.persistence.database``) rather than constructing them.
"""

from academic_advisor.persistence.repositories.actions import ActionRequestRepository
from academic_advisor.persistence.repositories.audits import AuditRepository
from academic_advisor.persistence.repositories.catalog import CatalogRepository
from academic_advisor.persistence.repositories.evidence import EvidenceRepository
from academic_advisor.persistence.repositories.passages import (
    PassageIndexRepository,
    SourceWrite,
)
from academic_advisor.persistence.repositories.plans import PlanRepository
from academic_advisor.persistence.repositories.provenance import ProvenanceRepository
from academic_advisor.persistence.repositories.publication import (
    CatalogPublicationRepository,
)
from academic_advisor.persistence.repositories.students import StudentRepository

__all__ = [
    "ActionRequestRepository",
    "AuditRepository",
    "CatalogPublicationRepository",
    "CatalogRepository",
    "EvidenceRepository",
    "PassageIndexRepository",
    "PlanRepository",
    "ProvenanceRepository",
    "SourceWrite",
    "StudentRepository",
]
