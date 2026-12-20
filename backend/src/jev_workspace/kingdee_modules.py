"""Shared Kingdee module taxonomy. Inventory membership does not grant write access."""

MODULES = {
    "共享基础资料": (
        "department",
        "customer",
        "supplier",
        "material_group",
        "material",
        "unit_group",
        "unit",
    ),
    "采购管理": ("purchase_requisition", "purchase_order", "purchase_in_stock", "purchase_return"),
    "库存管理": (
        "warehouse",
        "stock_gain",
        "stock_loss",
        "other_out_stock",
        "production_return",
    ),
    "销售管理": ("sales_order", "sales_out_stock"),
    "简单生产": ("production_in_stock",),
}
SHARED_MODULE = "共享基础资料"
