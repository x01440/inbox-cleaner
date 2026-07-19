"""Pydantic request/response models for the API."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel


class Status(BaseModel):
    authenticated: bool
    email: Optional[str] = None
    older_than_months: int


class SenderGroup(BaseModel):
    email: str
    name: str
    count: int
    size_bytes: int
    ids: List[str]


class CategoryGroup(BaseModel):
    category: str
    count: int
    size_bytes: int
    deletable: bool
    is_people: bool
    senders: List[SenderGroup]


class ScanResult(BaseModel):
    older_than_months: int
    total_messages: int
    total_size_bytes: int
    categories: List[CategoryGroup]


class IdsRequest(BaseModel):
    ids: List[str]


class ScanStartRequest(BaseModel):
    # "Older than N months" — the newest boundary of the scan.
    months: Optional[int] = None
    # How far back to scan from that boundary, in months.
    depth_months: Optional[int] = None
    # Optional override of the per-window size (months).
    window_months: Optional[int] = None


class ActionResult(BaseModel):
    affected: int
