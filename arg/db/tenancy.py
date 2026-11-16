"""Tenancy helpers shared by the API and CLI."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from .models import DEFAULT_ORG_ID, DEFAULT_ORG_SLUG, Organization


def ensure_default_org(db: Session) -> uuid.UUID:
    """Return the default org id, creating the row if absent.

    Migration 0013 seeds it; this covers databases built by create_all (tests, local SQLite)."""
    if db.get(Organization, DEFAULT_ORG_ID) is None:
        db.add(Organization(id=DEFAULT_ORG_ID, slug=DEFAULT_ORG_SLUG, name="Default organization"))
        db.flush()
    return DEFAULT_ORG_ID
