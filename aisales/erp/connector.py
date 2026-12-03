"""Plug-in point for a live ERP link.

Version 1 exchanges files (erp/files.py). To connect an ERP API (SAP, Oracle,
Yonyou, Kingdee, Odoo, ...), implement this interface and call it from a
scheduled job. Keep the same rules: the ERP owns customer codes, orders and
payments; the CRM owns leads, contacts, activities and projects.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class ErpConnector(ABC):
    @abstractmethod
    def fetch_customers(self, since: str | None) -> list[dict]:
        """Rows with the columns of erp.files.CUSTOMER_COLS."""

    @abstractmethod
    def fetch_orders(self, since: str | None) -> list[dict]:
        """Rows with the columns of erp.files.ORDER_COLS."""

    @abstractmethod
    def push_new_customer(self, row: dict) -> str:
        """Create a customer in the ERP; return the ERP customer code."""

    @abstractmethod
    def push_sales_order(self, row: dict) -> str:
        """Create a draft sales order from a won project; return the order number."""
