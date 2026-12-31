"""
Main purpose: Shared PostgreSQL connection helper for the study_assistant app.
Uses the DATABASE_URL environment variable when set (e.g., for the restricted
study_app role), and defaults to local peer authentication against study_assistant.
"""

import os

import psycopg

DEFAULT_DSN = "dbname=study_assistant"


def get_dsn() -> str:
    """Return the configured PostgreSQL connection string."""
    return os.environ.get("DATABASE_URL", DEFAULT_DSN)


def connect(autocommit: bool = False) -> psycopg.Connection:
    """Open a psycopg v3 connection to PostgreSQL."""
    return psycopg.connect(get_dsn(), autocommit=autocommit)
