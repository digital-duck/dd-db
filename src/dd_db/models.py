"""
Pydantic data models for dd-db.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pandas as pd
from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    """Metadata for a single table column."""
    name: str
    data_type: str
    nullable: bool = True
    default: Optional[str] = None
    primary_key: bool = False
    comment: Optional[str] = None


class ForeignKeyInfo(BaseModel):
    """A foreign key: ``columns`` of this table reference ``ref_columns`` of ``ref_table``."""
    columns: List[str]
    ref_table: str
    ref_columns: List[str] = Field(default_factory=list)   # empty when the key refers to the target's primary key


class TableSchema(BaseModel):
    """Schema metadata for a database table."""
    table_name: str
    schema_name: Optional[str] = None
    columns: List[ColumnInfo] = Field(default_factory=list)
    row_count: Optional[int] = None
    comment: Optional[str] = None
    foreign_keys: List[ForeignKeyInfo] = Field(default_factory=list)

    @property
    def full_name(self) -> str:
        if self.schema_name:
            return f"{self.schema_name}.{self.table_name}"
        return self.table_name


class QueryResult(BaseModel):
    """Result of a SQL query execution."""
    sql: str
    rows_returned: int
    columns: List[str]
    execution_time_ms: Optional[float] = None
    error: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.error is None


class ConnectionInfo(BaseModel):
    """Human-readable connection summary (no secrets)."""
    adapter: str
    host: Optional[str] = None
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    extra: Dict[str, Any] = Field(default_factory=dict)

    def __str__(self) -> str:
        parts = [self.adapter]
        if self.host:
            parts.append(f"{self.host}:{self.port}" if self.port else self.host)
        if self.database:
            parts.append(self.database)
        if self.username:
            parts.append(f"user={self.username}")
        return " | ".join(parts)


@dataclass
class SelectResult:
    """The rows of a bounded SELECT (:meth:`BaseDB.run_select`): at most ``max_rows`` of them.

    ``truncated`` is True when the query had more rows than were fetched.
    """
    rows: pd.DataFrame
    truncated: bool = False


class QueryLimitExceeded(Exception):
    """A query stopped by one of :meth:`BaseDB.run_select`'s limits.

    ``kind`` is ``"timeout"`` (it ran past ``timeout_s``) or ``"disk"`` (free space where the database writes
    temporary files fell below ``min_free_bytes``); ``str(e)`` says which, in words.
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
