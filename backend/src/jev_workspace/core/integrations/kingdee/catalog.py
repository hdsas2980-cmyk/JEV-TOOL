"""Target preview fields. New object keys verified against live QueryBusinessInfo.

This is a configuration catalog, not proof of Save/Submit/Audit business acceptance.
Account-specific defaults must be fetched, never hard-coded from another account.
"""

from __future__ import annotations

from dataclasses import dataclass

from .inspection import OBSERVED_TASK_FORMS


@dataclass(frozen=True)
class TargetField:
    path: str
    label: str
    value_type: str
    scope: str = "header"
    required: bool = False


_CATALOG: dict[str, tuple[TargetField, ...]] = {
    # Header contracts verified with BD_STOCK / BD_UNIT QueryBusinessInfo on
    # 2026-11-09. Runtime required flags/enums still come from the bound account.
    # Conversion subentities and warehouse locations are deliberately not inferred.
    "warehouse": (
        TargetField("Model.FNumber", "仓库编码", "text", required=True),
        TargetField("Model.FName", "仓库名称", "text", required=True),
        TargetField("Model.FDescription", "描述", "text"),
        # Organization requirements depend on the bound account form lifecycle.
        # Live MustInput still enforces editable organization fields; a locked
        # context field must not be a universal static payload requirement.
        TargetField("Model.FCreateOrgId.FNumber", "创建组织", "text"),
        TargetField("Model.FUseOrgId.FNumber", "使用组织", "text"),
        TargetField("Model.FStockProperty", "仓库属性", "text", required=True),
        TargetField("Model.FAllowMinusQty", "允许即时库存负库存", "boolean"),
        TargetField("Model.FIsOpenLocation", "启用仓位管理", "boolean"),
        TargetField("Model.FNotExpQty", "不参与可发量统计", "boolean"),
        TargetField("Model.FAvailableAlert", "参与预警", "boolean"),
        TargetField("Model.FStockStatusType", "库存状态类型", "text", required=True),
        TargetField("Model.FLocListFormatter", "仓位列表显示格式", "text", required=True),
        TargetField("Model.FDefStockStatusId.FNumber", "默认库存状态", "text"),
        TargetField("Model.FAddress", "仓库地址", "text"),
        TargetField("Model.FTel", "联系电话", "text"),
        TargetField("Model.FSupplierId.FNumber", "供应商", "text"),
        TargetField("Model.FCustomerId.FNumber", "客户", "text"),
    ),
    "unit_group": (
        TargetField("Model.FNumber", "计量组编码", "text", required=True),
        TargetField("Model.FName", "计量组名称", "text", required=True),
        TargetField("Model.FDescription", "描述", "text"),
        TargetField("Model.FBaseUnitNumber", "基准单位编码", "text", required=True),
        TargetField("Model.FBaseUnitName", "基准单位名称", "text", required=True),
        TargetField("Model.FIsConvertEnable", "存在换算关系", "boolean"),
        TargetField("Model.FPrecision", "基准单位精度", "integer"),
        TargetField("Model.FRoundType", "基准单位舍入类型", "text", required=True),
    ),
    "unit": (
        TargetField("Model.FNumber", "单位编码", "text", required=True),
        TargetField("Model.FName", "单位名称", "text", required=True),
        TargetField("Model.FDescription", "描述", "text"),
        TargetField("Model.FUnitGroupId.FNumber", "所属组别", "text", required=True),
        TargetField("Model.FRoundType", "舍入类型", "text", required=True),
        TargetField("Model.FPrecision", "精度", "integer"),
        TargetField("Model.FIsBaseUnit", "基准计量单位", "boolean"),
        # BD_UNITGROUP creates the base unit.  This adapter lane creates only
        # the other units and therefore requires their complete conversion
        # relationship, even though Kingdee marks part of the subentity as
        # hidden/locked in QueryBusinessInfo.
        TargetField("Model.SubHeadEntity.FConvertType", "换算类型", "text", required=True),
        TargetField("Model.SubHeadEntity.FDestUnitId.FNumber", "目标基准单位", "text", required=True),
        TargetField("Model.SubHeadEntity.FCurrentUnitId.FNumber", "当前单位", "text", required=True),
        TargetField("Model.SubHeadEntity.FConvertDenominator", "换算分母", "decimal", required=True),
        TargetField("Model.SubHeadEntity.FConvertNumerator", "换算分子", "decimal", required=True),
    ),
    "material_group": (
        TargetField("GroupFieldKey", "分组字段标识", "text", required=True),
        TargetField("GroupPkId", "分组内码", "integer"),
        TargetField("FParentId", "父级分组", "integer"),
        TargetField("FNumber", "分组编码", "text", required=True),
        TargetField("FName", "分组名称", "text", required=True),
        TargetField("FDescription", "分组说明", "text"),
    ),
    "material": (
        TargetField("Model.FNumber", "物料编码", "text", required=True),
        TargetField("Model.FName", "物料名称", "text", required=True),
        TargetField("Model.FSpecification", "规格型号", "text"),
        TargetField("Model.FMaterialGroup", "物料分组", "text"),
        TargetField("Model.FBaseUnitId.FNumber", "基本单位", "text"),
        TargetField('Model.FCreateOrgId.FNumber', '创建组织', 'text', 'header'),
        TargetField('Model.FUseOrgId.FNumber', '使用组织', 'text', 'header'),
        TargetField('Model.FMaterialGroup.FNumber', '物料分组', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FErpClsID', '物料属性', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FBaseUnitId.FNumber', '基本单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FCategoryID.FNumber', '存货类别', 'text', 'header'),
        TargetField('Model.SubHeadEntity1.FStoreUnitID.FNumber', '库存单位', 'text', 'header', required=True),
        TargetField('Model.SubHeadEntity1.FCurrencyId.FNumber', '币别', 'text', 'header', required=True),
        TargetField('Model.SubHeadEntity.FSuite', '套件', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FFeatureItem', '特征件子项', 'text', 'header'),
        # These are target-directory candidates, not portable static
        # requirements.  QueryBusinessInfo is authoritative for MustInput and
        # will promote them to required after the account is refreshed; keeping
        # them optional here lets offline/reconciliation fixtures remain
        # backward compatible without weakening the live-account gate.
        # The conversion direction is a Kingdee enum, not an NX master-data
        # reference.  Keep it available for controlled global-parameter
        # insertion after the bound account metadata is refreshed.
        TargetField('Model.SubHeadEntity1.FUnitConvertDir', '换算方向', 'text', 'header'),
        TargetField('Model.FBarCodeEntity_CMK[].FCodeType_CMK', '条码类型', 'text', 'detail'),
        TargetField('Model.FBarCodeEntity_CMK[].FUnitId_CMK.FNumber', '条码单位', 'text', 'detail'),
        # Kingdee stores sales/purchase/minimum-issue units in separate
        # sub-head tables.  They are unit-directory references, not free text
        # and must be filled from the NX unit-code columns explicitly.
        TargetField('Model.SubHeadEntity2.FSalePriceUnitId.FNumber', '销售计价单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity2.FSaleUnitId.FNumber', '销售单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity3.FPurchaseUnitId.FNumber', '采购单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity3.FPurchasePriceUnitId.FNumber', '采购计价单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity5.FMinIssueUnitId.FNumber', '最小发料单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity1.FSNGenerateTime', '序列号生成时机', 'text', 'header'),
        # Some target accounts expose this as a visible required enum; keep it
        # as a candidate and let live QueryBusinessInfo decide MustInput.
        TargetField('Model.SubHeadEntity1.FSNManageType', '序列号管理范围', 'text', 'header'),
        TargetField('Model.SubHeadEntity3.FQuotaType', '限额方式', 'text', 'header'),
        TargetField('Model.SubHeadEntity4.FPlanningStrategy', '计划策略', 'text', 'header'),
        TargetField('Model.SubHeadEntity4.FOrderPolicy', '订货策略', 'text', 'header'),
        TargetField('Model.SubHeadEntity4.FOrderIntervalTimeType', '订货间隔时间单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity4.FReserveType', '预留类型', 'text', 'header'),
        TargetField('Model.SubHeadEntity4.FPlanOffsetTimeType', '计划偏置时间单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity5.FIssueType', '发料方式', 'text', 'header'),
        TargetField('Model.SubHeadEntity5.FOverControlMode', '超额控制方式', 'text', 'header'),
        TargetField('Model.SubHeadEntity5.FStandHourUnitId', '标准工时单位', 'text', 'header'),
        TargetField('Model.SubHeadEntity5.FBackFlushType', '倒冲方式', 'text', 'header'),
        TargetField('Model.SubHeadEntity6.FFirstQCControlType', '首检控制方式', 'text', 'header'),
    ),
    "purchase_order": (
        TargetField("Model.FBillNo", "单据编号", "text", required=True),
        TargetField("Model.FDate", "日期", "date", required=True),
        TargetField("Model.FSupplierId.FNumber", "供应商", "text", required=True),
        TargetField("Model.FPurchaseOrgId.FNumber", "采购组织", "text", required=True),
        # Account plugins may require these even when QueryBusinessInfo.MustInput is 0.
        TargetField("Model.FPurchaserId.FNumber", "采购员", "text"),
        TargetField("Model.FPurchaseDeptId.FNumber", "采购部门", "text"),
        TargetField("Model.FPOOrderEntry[].FMaterialId.FNumber", "物料", "text", "detail", True),
        TargetField("Model.FPOOrderEntry[].FQty", "数量", "decimal", "detail", True),
        TargetField("Model.FPOOrderEntry[].FUnitID.FNumber", "单位", "text", "detail"),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header'),
        TargetField('Model.FBusinessType', '业务类型', 'text', 'header'),
        TargetField('Model.FPOOrderFinance.FSettleCurrId.FNumber', '结算币别', 'text', 'header'),
        TargetField('Model.FPOOrderFinance.FPriceTimePoint', '定价时点', 'text', 'header'),
        TargetField('Model.FPOOrderEntry[].FPrice', '单价', 'decimal', 'detail'),
        TargetField('Model.FPOOrderEntry[].FEntryTaxRate', '税率%', 'decimal', 'detail'),
        TargetField('Model.FPOOrderEntry[].FTaxPrice', '含税单价', 'decimal', 'detail'),
        TargetField('Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber', '结算组织', 'text', 'detail'),
        TargetField('Model.FPOOrderEntry[].FPriceUnitId.FNumber', '计价单位', 'text', 'detail'),
        TargetField('Model.FPOOrderEntry[].FStockUnitID.FNumber', '库存单位', 'text', 'detail'),
    ),
    "purchase_in_stock": (
        TargetField("Model.FBillNo", "单据编号", "text", required=True),
        TargetField("Model.FDate", "日期", "date", required=True),
        TargetField("Model.FStockOrgId.FNumber", "库存组织", "text", required=True),
        TargetField("Model.FSupplierId.FNumber", "供应商", "text", required=True),
        TargetField("Model.FInStockEntry[].FMaterialId.FNumber", "物料", "text", "detail", True),
        TargetField("Model.FInStockEntry[].FRealQty", "实收数量", "decimal", "detail", True),
        TargetField("Model.FInStockEntry[].FStockId.FNumber", "仓库", "text", "detail", True),
        TargetField("Model.FInStockEntry[].FStockStatusId.FNumber", "库存状态", "text", "detail"),
        TargetField("Model.FInStockEntry[].FPOOrderNo", "采购订单号", "text", "detail"),
        TargetField("Model.FInStockEntry[].FPOORDERENTRYID", "采购订单分录内码", "integer", "detail"),
        TargetField("Model.FInStockEntry[].FSRCBILLTYPEID", "源单类型", "text", "detail"),
        TargetField("Model.FInStockEntry[].FSRCBillNo", "源单编号", "text", "detail"),
        TargetField("Model.FInStockEntry[].FSRCRowId", "源单行内码", "integer", "detail"),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header'),
        TargetField('Model.FOwnerTypeIdHead', '货主类型', 'text', 'header'),
        TargetField('Model.FOwnerIdHead.FNumber', '货主', 'text', 'header'),
        TargetField('Model.FPurchaseOrgId.FNumber', '采购组织', 'text', 'header'),
        TargetField('Model.FBusinessType', '业务类型', 'text', 'header'),
        TargetField('Model.FInStockFin.FSettleOrgId.FNumber', '结算组织', 'text', 'header'),
        TargetField('Model.FInStockFin.FSettleCurrId.FNumber', '结算币别', 'text', 'header'),
        TargetField('Model.FInStockFin.FPriceTimePoint', '定价时点', 'text', 'header'),
        TargetField('Model.FInStockEntry[].FTaxPrice', '含税单价', 'decimal', 'detail'),
        TargetField('Model.FInStockEntry[].FEntryTaxRate', '税率(%)', 'decimal', 'detail'),
        TargetField('Model.FInStockEntry[].FUnitID.FNumber', '库存单位', 'text', 'detail'),
        TargetField('Model.FInStockEntry[].FPriceUnitID.FNumber', '计价单位', 'text', 'detail'),
        TargetField('Model.FInStockEntry[].FOWNERTYPEID', '货主类型', 'text', 'detail'),
        TargetField('Model.FInStockEntry[].FOWNERID.FNumber', '货主', 'text', 'detail'),
        TargetField('Model.FInStockEntry[].FPrice', '单价', 'decimal', 'detail'),
        TargetField('Model.FInStockEntry[].FRemainInStockUnitId.FNumber', '采购单位', 'text', 'detail'),
    ),
    'other_out_stock': (
        TargetField('Model.FDeptId.FNumber', '领用部门', 'text', 'header', False),
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', True),
        TargetField('Model.FStockOrgId.FNumber', '库存组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', False),
        TargetField('Model.FOwnerTypeIdHead', '货主类型', 'text', 'header', False),
        TargetField('Model.FStockDirect', '库存方向', 'text', 'header', False),
        TargetField('Model.FBizType', '业务类型', 'text', 'header', True),
        TargetField('Model.FEntity[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockId.FNumber', '发货仓库', 'text', 'detail', True),
        TargetField('Model.FEntity[].FQty', '实发数量', 'decimal', 'detail', True),
        TargetField('Model.FEntity[].FUnitID.FNumber', '单位', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockStatusId.FNumber', '库存状态', 'text', 'detail', True),
        TargetField('Model.FEntity[].FOwnerTypeId', '货主类型', 'text', 'detail', False),
        TargetField('Model.FEntity[].FOwnerId.FNumber', '货主', 'text', 'detail', True),
        TargetField('Model.FEntity[].FKeeperTypeId', '保管者类型', 'text', 'detail', False),
        TargetField('Model.FEntity[].FKeeperId.FNumber', '保管者', 'text', 'detail', True),
        TargetField('Model.FEntity[].FBaseUnitId.FNumber', '基本单位', 'text', 'detail', False),
    ),
    'sales_order': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', True),
        TargetField('Model.FSaleOrgId.FNumber', '销售组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', True),
        TargetField('Model.FCustId.FNumber', '客户', 'text', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', False),
        TargetField('Model.FSaleOrderEntry[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FUnitID.FNumber', '销售单位', 'text', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FPriceUnitId.FNumber', '计价单位', 'text', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FSettleOrgIds.FNumber', '结算组织', 'text', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FQty', '销售数量', 'decimal', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FDeliveryDate', '要货日期', 'date', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FReserveType', '预留类型', 'text', 'detail', False),
        TargetField('Model.FSaleOrderEntry[].FStockUnitID.FNumber', '库存单位', 'text', 'detail', True),
        TargetField('Model.FSaleOrderEntry[].FOUTLMTUNIT', '超发控制单位类型', 'text', 'detail', False),
        TargetField('Model.FSaleOrderFinance.FSettleCurrId.FNumber', '结算币别', 'text', 'header'),
    ),
    # Offline labels only; the bound account owns the full field catalogue.
    'production_in_stock': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header'),
        TargetField('Model.FDate', '日期', 'datetime', 'header'),
        TargetField('Model.FStockOrgId.FNumber', '入库组织', 'text', 'header'),
        TargetField('Model.FPrdOrgId.FNumber', '生产组织', 'text', 'header'),
        TargetField('Model.FBillType.FNumber', '单据类型', 'text', 'header'),
        TargetField('Model.FOwnerTypeId0', '货主类型', 'text', 'header'),
        TargetField('Model.FOwnerId0.FNumber', '货主', 'text', 'header'),
        TargetField('Model.FDescription', '备注', 'text', 'header'),
        TargetField('Model.FStockerId.FNumber', '仓管员', 'text', 'header'),
        TargetField('Model.FEntity[].FMaterialId.FNumber', '物料编码', 'text', 'detail'),
        TargetField('Model.FEntity[].FInStockType', '入库类型', 'text', 'detail'),
        TargetField('Model.FEntity[].FUnitID.FNumber', '单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FBaseUnitId.FNumber', '基本单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FStockUnitId.FNumber', '库存单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FMustQty', '应收数量', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FRealQty', '实收数量', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FOwnerTypeId', '货主类型', 'text', 'detail'),
        TargetField('Model.FEntity[].FOwnerId.FNumber', '货主', 'text', 'detail'),
        TargetField('Model.FEntity[].FStockId.FNumber', '仓库', 'text', 'detail'),
        TargetField('Model.FEntity[].FWorkShopId1.FNumber', '生产车间', 'text', 'detail'),
        TargetField('Model.FEntity[].FStockStatusId.FNumber', '库存状态', 'text', 'detail'),
        TargetField('Model.FEntity[].FKeeperTypeId', '保管者类型', 'text', 'detail'),
        TargetField('Model.FEntity[].FKeeperId.FNumber', '保管者', 'text', 'detail'),
        TargetField('Model.FEntity[].FProductNo', '生产编号', 'text', 'detail'),
        TargetField('Model.FEntity[].FMemo', '备注', 'text', 'detail'),
        TargetField('Model.FEntity[].FLot.FNumber', '批号', 'text', 'detail'),
        TargetField('Model.FEntity[].FProduceDate', '生产日期', 'datetime', 'detail'),
        TargetField('Model.FEntity[].FExpiryDate', '有效期至', 'datetime', 'detail'),
    ),
    'sales_out_stock': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header'),
        TargetField('Model.FSaleOrgId.FNumber', '销售组织', 'text', 'header'),
        TargetField('Model.FDate', '日期', 'datetime', 'header'),
        TargetField('Model.FStockOrgId.FNumber', '发货组织', 'text', 'header'),
        TargetField('Model.FCustomerID.FNumber', '客户', 'text', 'header'),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header'),
        TargetField('Model.FDeliveryDeptID.FNumber', '发货部门', 'text', 'header'),
        TargetField('Model.FSaleDeptID.FNumber', '销售部门', 'text', 'header'),
        TargetField('Model.FSalesManID.FNumber', '销售员', 'text', 'header'),
        TargetField('Model.FOwnerTypeIdHead', '货主类型', 'text', 'header'),
        TargetField('Model.FOwnerIdHead.FNumber', '货主', 'text', 'header'),
        TargetField('Model.FNote', '单据备注', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FSettleOrgID.FNumber', '结算组织', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FSettleCurrID.FNumber', '结算币别', 'text', 'header'),
        TargetField('Model.SubHeadEntity.FSettleTypeID.FNumber', '结算方式', 'text', 'header'),
        TargetField('Model.FEntity[].FMaterialID.FNumber', '物料编码', 'text', 'detail'),
        TargetField('Model.FEntity[].FUnitID.FNumber', '库存单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FBaseUnitID.FNumber', '基本单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FRealQty', '实发数量', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FStockID.FNumber', '仓库', 'text', 'detail'),
        TargetField('Model.FEntity[].FStockStatusID.FNumber', '库存状态', 'text', 'detail'),
        TargetField('Model.FEntity[].FOwnerTypeID', '货主类型', 'text', 'detail'),
        TargetField('Model.FEntity[].FOwnerID.FNumber', '货主', 'text', 'detail'),
        TargetField('Model.FEntity[].FKeeperTypeID', '保管者类型', 'text', 'detail'),
        TargetField('Model.FEntity[].FKeeperID.FNumber', '保管者', 'text', 'detail'),
        TargetField('Model.FEntity[].FPriceUnitId.FNumber', '计价单位', 'text', 'detail'),
        TargetField('Model.FEntity[].FPriceUnitQty', '计价数量', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FPrice', '单价', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FTaxPrice', '含税单价', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FEntryTaxRate', '税率%', 'decimal', 'detail'),
        TargetField('Model.FEntity[].FSrcBillNo', '源单编号', 'text', 'detail'),
        TargetField('Model.FEntity[].FEntrynote', '行备注', 'text', 'detail'),
        TargetField('Model.FEntity[].FLot.FNumber', '批号', 'text', 'detail'),
    ),
}

# Fields observed through QueryBusinessInfo on 2026-10-31. Preview catalog only;
# neither write permission nor complete serial/auxiliary entity support is implied.
_YP_CATALOG: dict[str, tuple[TargetField, ...]] = {
    # Header contracts verified with BD_STOCK / BD_UNIT QueryBusinessInfo on
    # 2026-11-09. Runtime required flags/enums still come from the bound account.
    # Conversion subentities and warehouse locations are deliberately not inferred.
    "warehouse": (
        TargetField("Model.FNumber", "仓库编码", "text", required=True),
        TargetField("Model.FName", "仓库名称", "text", required=True),
        TargetField("Model.FDescription", "描述", "text"),
        # Organization requirements depend on the bound account form lifecycle.
        # Live MustInput still enforces editable organization fields; a locked
        # context field must not be a universal static payload requirement.
        TargetField("Model.FCreateOrgId.FNumber", "创建组织", "text"),
        TargetField("Model.FUseOrgId.FNumber", "使用组织", "text"),
        TargetField("Model.FStockProperty", "仓库属性", "text", required=True),
        TargetField("Model.FAllowMinusQty", "允许即时库存负库存", "boolean"),
        TargetField("Model.FIsOpenLocation", "启用仓位管理", "boolean"),
        TargetField("Model.FNotExpQty", "不参与可发量统计", "boolean"),
        TargetField("Model.FAvailableAlert", "参与预警", "boolean"),
        TargetField("Model.FStockStatusType", "库存状态类型", "text", required=True),
        TargetField("Model.FLocListFormatter", "仓位列表显示格式", "text", required=True),
        TargetField("Model.FDefStockStatusId.FNumber", "默认库存状态", "text"),
        TargetField("Model.FAddress", "仓库地址", "text"),
        TargetField("Model.FTel", "联系电话", "text"),
        TargetField("Model.FSupplierId.FNumber", "供应商", "text"),
        TargetField("Model.FCustomerId.FNumber", "客户", "text"),
    ),
    "unit": (
        TargetField("Model.FNumber", "单位编码", "text", required=True),
        TargetField("Model.FName", "单位名称", "text", required=True),
        TargetField("Model.FDescription", "描述", "text"),
        TargetField("Model.FUnitGroupId.FNumber", "所属组别", "text", required=True),
        TargetField("Model.FRoundType", "舍入类型", "text", required=True),
        TargetField("Model.FPrecision", "精度", "integer"),
        TargetField("Model.FIsBaseUnit", "基准计量单位", "boolean"),
        TargetField("Model.SubHeadEntity.FConvertType", "换算类型", "text", required=True),
        TargetField("Model.SubHeadEntity.FDestUnitId.FNumber", "目标基准单位", "text", required=True),
        TargetField("Model.SubHeadEntity.FCurrentUnitId.FNumber", "当前单位", "text", required=True),
        TargetField("Model.SubHeadEntity.FConvertDenominator", "换算分母", "decimal", required=True),
        TargetField("Model.SubHeadEntity.FConvertNumerator", "换算分子", "decimal", required=True),
    ),
    'supplier': (
        TargetField('Model.FName', '名称', 'text', 'header', True),
        TargetField('Model.FNumber', '编码', 'text', 'header', True),
        TargetField('Model.FCreateOrgId.FNumber', '创建组织', 'text', 'header', False),
        TargetField('Model.FUseOrgId.FNumber', '使用组织', 'text', 'header', False),
        TargetField('Model.FShortName', '简称', 'text', 'header', False),
        TargetField('Model.FBaseInfo.FAddress', '通讯地址', 'text', 'header', False),
        TargetField('Model.FFinanceInfo.FPayCurrencyId.FNumber', '结算币别', 'text', 'header', True),
        TargetField('Model.FFinanceInfo.FTaxRegisterCode', '税务登记号', 'text', 'header', False),
    ),
    'purchase_return': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', True),
        TargetField('Model.FStockOrgId.FNumber', '退料组织', 'text', 'header', True),
        TargetField('Model.FDate', '退料日期', 'date', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', True),
        TargetField('Model.FOwnerTypeIdHead', '货主类型', 'text', 'header', True),
        TargetField('Model.FOwnerIdHead.FNumber', '货主', 'text', 'header', True),
        TargetField('Model.FSupplierId.FNumber', '供应商', 'text', 'header', True),
        TargetField('Model.FPurchaseOrgId.FNumber', '采购组织', 'text', 'header', True),
        TargetField('Model.FMRTYPE', '退料类型', 'text', 'header', True),
        TargetField('Model.FMRMODE', '退料方式', 'text', 'header', True),
        TargetField('Model.FBusinessType', '业务类型', 'text', 'header', True),
        TargetField('Model.FRequireOrgId.FNumber', '需求组织', 'text', 'header', True),
        TargetField('Model.FPURMRBFIN.FSettleOrgId.FNumber', '结算组织', 'text', 'header', True),
        TargetField('Model.FPURMRBFIN.FSettleCurrId.FNumber', '结算币别', 'text', 'header', True),
        TargetField('Model.FPURMRBFIN.FPRICETIMEPOINT', '定价时点', 'text', 'header', True),
        TargetField('Model.FPURMRBENTRY[].FMATERIALID.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FSTOCKID.FNumber', '仓库', 'text', 'detail', False),
        TargetField('Model.FPURMRBENTRY[].FTAXPRICE', '含税单价', 'decimal', 'detail', False),
        TargetField('Model.FPURMRBENTRY[].FENTRYTAXRATE', '税率', 'decimal', 'detail', False),
        TargetField('Model.FPURMRBENTRY[].FOWNERTYPEID', '货主类型', 'text', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FOWNERID.FNumber', '货主', 'text', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FRMREALQTY', '实退数量', 'decimal', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FPRICEUNITID.FNumber', '计价单位', 'text', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FUnitID.FNumber', '库存单位', 'text', 'detail', True),
        TargetField('Model.FPURMRBENTRY[].FBASEUNITID.FNumber', '基本单位', 'text', 'detail', False),
        TargetField('Model.FPURMRBENTRY[].FPrice', '单价', 'decimal', 'detail', False),
        TargetField('Model.FPURMRBENTRY[].FCarryUnitId.FNumber', '采购单位', 'text', 'detail', False),
    ),
    'transfer': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', True),
        TargetField('Model.FStockOrgId.FNumber', '调入库存组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', True),
        TargetField('Model.FOwnerTypeIdHead', '调入货主类型', 'text', 'header', True),
        TargetField('Model.FTransferBizType', '调拨类型', 'text', 'header', True),
        TargetField('Model.FStockOutOrgId.FNumber', '调出库存组织', 'text', 'header', True),
        TargetField('Model.FOwnerTypeOutIdHead', '调出货主类型', 'text', 'header', True),
        TargetField('Model.FTransferDirect', '调拨方向', 'text', 'header', True),
        TargetField('Model.FBillEntry[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FSrcStockId.FNumber', '调出仓库', 'text', 'detail', False),
        TargetField('Model.FBillEntry[].FDestStockId.FNumber', '调入仓库', 'text', 'detail', False),
        TargetField('Model.FBillEntry[].FUnitID.FNumber', '单位', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FQty', '调拨数量', 'decimal', 'detail', True),
        TargetField('Model.FBillEntry[].FPrice', '成本价', 'decimal', 'detail', False),
        TargetField('Model.FBillEntry[].FBaseUnitId.FNumber', '基本单位', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerTypeId', '调入货主类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerId.FNumber', '调入货主', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerTypeOutId', '调出货主类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerOutId.FNumber', '调出货主', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperTypeId', '调入保管者类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperId.FNumber', '调入保管者', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperTypeOutId', '调出保管者类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperOutId.FNumber', '调出保管者', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FTaxPrice', '含税单价', 'decimal', 'detail', False),
        TargetField('Model.FBillEntry[].FTaxRate', '税率%', 'decimal', 'detail', False),
    ),
    'stock_count': (
        TargetField('Model.FBillNo', '单据编码', 'text', 'header', True),
        TargetField('Model.FStockOrgId.FNumber', '库存组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', False),
        TargetField('Model.FSource', '来源', 'text', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', True),
        TargetField('Model.FBillEntry[].FStockId.FNumber', '仓库编码', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FStockStatusId.FNumber', '库存状态', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FUnitID.FNumber', '单位', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FAcctQty', '账存数量', 'decimal', 'detail', False),
        TargetField('Model.FBillEntry[].FCountQty', '盘点数量', 'decimal', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerTypeId', '货主类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FOwnerId.FNumber', '货主', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperTypeId', '保管者类型', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FKeeperId.FNumber', '保管者', 'text', 'detail', True),
        TargetField('Model.FBillEntry[].FBaseUnitId.FNumber', '基本单位', 'text', 'detail', False),
    ),
    'production_return': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', True),
        TargetField('Model.FPrdOrgId.FNumber', '生产组织', 'text', 'header', True),
        TargetField('Model.FStockOrgId.FNumber', '收料组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', True),
        TargetField('Model.FBillType.FNumber', '单据类型', 'text', 'header', True),
        TargetField('Model.FEntity[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FEntity[].FUnitID.FNumber', '单位', 'text', 'detail', True),
        TargetField('Model.FEntity[].FQty', '实退数量', 'decimal', 'detail', True),
        TargetField('Model.FEntity[].FReturnType', '退料类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockId.FNumber', '仓库', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockStatusId.FNumber', '库存状态', 'text', 'detail', True),
        TargetField('Model.FEntity[].FKeeperTypeId', '保管者类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FKeeperId.FNumber', '保管者', 'text', 'detail', True),
        TargetField('Model.FEntity[].FPrice', '成本价', 'decimal', 'detail', False),
        TargetField('Model.FEntity[].FSrcBillType', '系统源单类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FBaseUnitId.FNumber', '基本单位', 'text', 'detail', False),
        TargetField('Model.FEntity[].FOwnerTypeId', '货主类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FOwnerId.FNumber', '货主', 'text', 'detail', True),
        TargetField('Model.FEntity[].FParentOwnerTypeId', '产品货主类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FParentOwnerId.FNumber', '产品货主', 'text', 'detail', True),
    ),
    # RTID=223 production return uses the physical STK_Miscellaneous bill.
    # Kept as a separate catalog key so old PRD_ReturnMtrl review snapshots remain readable.
    'production_return_misc': (
        TargetField('Model.FBillNo', '单据编号', 'text', 'header', False),
        TargetField('Model.FStockOrgId.FNumber', '库存组织', 'text', 'header', True),
        TargetField('Model.FDate', '日期', 'date', 'header', True),
        TargetField('Model.FBillTypeID.FNumber', '单据类型', 'text', 'header', True),
        TargetField('Model.FOwnerTypeIdHead', '货主类型', 'text', 'header', True),
        TargetField('Model.FDEPTID.FNumber', '部门', 'text', 'header', False),
        TargetField('Model.FStockDirect', '库存方向', 'text', 'header', True),
        TargetField('Model.FEntity[].FMaterialId.FNumber', '物料编码', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockId.FNumber', '仓库', 'text', 'detail', True),
        TargetField('Model.FEntity[].FQty', '实收数量', 'decimal', 'detail', True),
        TargetField('Model.FEntity[].FUnitID.FNumber', '单位', 'text', 'detail', True),
        TargetField('Model.FEntity[].FStockStatusId.FNumber', '库存状态', 'text', 'detail', True),
        TargetField('Model.FEntity[].FOwnerTypeId', '货主类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FOwnerId.FNumber', '货主', 'text', 'detail', True),
        TargetField('Model.FEntity[].FKeeperTypeId', '保管者类型', 'text', 'detail', True),
        TargetField('Model.FEntity[].FKeeperId.FNumber', '保管者', 'text', 'detail', True),
    ),
}
_CATALOG.update(_YP_CATALOG)

# NX supplies count results, not a Kingdee count worksheet. These hints are
# only for the unbound picker; the bound account owns the Save field catalog.
_COUNT_HEADER = (
    TargetField("Model.FBillNo", "单据编号", "text"),
    TargetField("Model.FBillTypeID.FNumber", "单据类型", "text"),
    TargetField("Model.FDate", "日期", "date"),
    TargetField("Model.FStockOrgId.FNumber", "库存组织", "text"),
    TargetField("Model.FSourceType", "来源", "text"),
    TargetField("Model.FOwnerTypeIdHead", "货主类型", "text"),
    TargetField("Model.FOwnerIdHead.FNumber", "货主", "text"),
)
_COUNT_LINES = tuple(
    TargetField(f"Model.FBillEntry[].{key}", label, kind, "detail")
    for key, label, kind in (
        ("FMaterialId.FNumber", "物料编码", "text"), ("FStockId.FNumber", "仓库", "text"),
        ("FUnitID.FNumber", "单位", "text"), ("FBaseUnitId.FNumber", "基本单位", "text"),
        ("FStockStatusId.FNumber", "库存状态", "text"), ("FOwnerTypeId", "货主类型", "text"),
        ("FOwnerid.FNumber", "货主", "text"), ("FKeeperTypeId", "保管者类型", "text"),
        ("FKeeperId.FNumber", "保管者", "text"), ("FAcctQty", "账存数量", "decimal"),
        ("FCountQty", "盘点数量", "decimal"),
    )
)
_CATALOG["stock_gain"] = (*_COUNT_HEADER, *_COUNT_LINES,
    TargetField("Model.FBillEntry[].FGainQty", "盘盈数量", "decimal", "detail"))
_CATALOG["stock_loss"] = (*_COUNT_HEADER, TargetField("Model.FBusinessType", "业务类型", "text"),
    *_COUNT_LINES, TargetField("Model.FBillEntry[].FLossQty", "盘亏数量", "decimal", "detail"))


_STANDARD_ACTION_CHAINS = (("Save",), ("Save", "Submit"), ("Save", "Submit", "Audit"))
_ACTION_CHAINS: dict[str, tuple[tuple[str, ...], ...]] = {
    kind: _STANDARD_ACTION_CHAINS for kind in _CATALOG
}
# Metadata-driven master: the YP regression verified Save → Submit → Audit.
# No static list of local department fields is needed.
_ACTION_CHAINS["department"] = _STANDARD_ACTION_CHAINS
# Protocol support, not an account grant. The bound operation list is checked separately.
_ACTION_CHAINS.update(dict.fromkeys(OBSERVED_TASK_FORMS, _STANDARD_ACTION_CHAINS))
# Material groups are QueryGroupInfo/GroupSave directory entries, not material
# documents. Never submit/audit BD_MATERIAL using a group ID: it could address
# a different material record with the same numeric ID.
_ACTION_CHAINS["material_group"] = (("Save",),)


def effective_target_type(target_type: str, options: dict | None = None) -> str:
    """Use the same confirmed physical form for wizard fields and action validation."""
    route = options.get("route_review", {}) if isinstance(options, dict) else {}
    if (target_type == "production_return" and isinstance(route, dict)
            and str(route.get("form_id", "")).casefold() == "stk_miscellaneous"):
        return "production_return_misc"
    return target_type


def target_fields(target_system: str, target_type: str) -> tuple[TargetField, ...]:
    if target_system != "kingdee":
        return ()
    return _CATALOG.get(target_type, ())


def target_field_paths(target_system: str, target_type: str) -> list[str]:
    return [field.path for field in target_fields(target_system, target_type)]


def target_action_chains(target_system: str, target_type: str) -> tuple[tuple[str, ...], ...]:
    """Return only action chains implemented by the selected target adapter."""
    if target_system != "kingdee":
        return ()
    return _ACTION_CHAINS.get(target_type, ())
