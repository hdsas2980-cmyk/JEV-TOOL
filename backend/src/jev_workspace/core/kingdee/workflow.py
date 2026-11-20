"""Workbench-owned delivery policy; financial approval is never automated."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class KingdeeWorkflow:
    # Conservative initial policy. Persisted workbench settings override the seed.
    purchase_order_mode: str = "save"

    def __post_init__(self) -> None:
        if self.purchase_order_mode not in {"save", "submit", "audit"}:
            raise ValueError("采购订单流程只能是 save、submit 或 audit。")

    @classmethod
    def from_environment(cls) -> KingdeeWorkflow:
        return cls(os.getenv("JEV_KINGDEE_PURCHASE_ORDER_MODE", "save").strip().lower())

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    def target(self, document_type: str, form_id: str) -> str:
        if document_type == "purchase_order" and form_id == "PUR_PurchaseOrder":
            return self.purchase_order_mode
        if document_type == "purchase_in_stock" and form_id == "STK_InStock":
            return "submit"  # Finance approves in Kingdee, not in Jev.
        return "save"
