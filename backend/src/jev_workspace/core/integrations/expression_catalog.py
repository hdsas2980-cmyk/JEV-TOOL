"""Trusted expression metadata shared by parsing and every workbench editor.

Adding an executable function still requires a reviewed type rule and evaluator;
user configuration cannot register scripts or broaden the language at runtime.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class FunctionSpec:
    name: str
    minimum: int
    maximum: int
    result_type: str
    signature: str
    description: str
    example: str
    aliases: tuple[str, ...] = ()
    visible: bool = True


FUNCTIONS = (
    FunctionSpec("目标单位编码", 3, 3, "text", "目标单位编码(物料编码, 来源单位, 使用组织编码)",
                 "使用绑定账套的只读目录；同名单位按物料基本/库存/采购单位消歧，仍不唯一则拒绝，不换算数量。",
                 "目标单位编码(IOD.mID, IOD.mUn, '100')", ("金蝶单位编码",)),
    FunctionSpec("条件取值", 3, 3, "branches", "条件取值(条件, 真值, 假值)",
                 "条件必须为布尔；两个返回分支类型一致；只计算选中分支。", "条件取值(真, 'OK', 'NO')", ("判断", "如果", "IF")),
    FunctionSpec("并且", 2, 20, "boolean", "并且(条件1, 条件2, …)", "所有条件为真；遇假短路。", "并且(真, 假)"),
    FunctionSpec("或者", 2, 20, "boolean", "或者(条件1, 条件2, …)", "任一条件为真；遇真短路。", "或者(真, 假)"),
    FunctionSpec("非", 1, 1, "boolean", "非(条件)", "反转布尔值。", "非(假)"),
    FunctionSpec("组织包含", 2, 2, "boolean", "组织包含(组织列表, 组织名称)",
                 "按中英文逗号分隔，去除首尾空白后精确匹配单个组织；空值、空白或名称含逗号均不匹配。",
                 "组织包含(MMPO.org, '合丰优品')", ("org_contains", "ORG_CONTAINS")),
    FunctionSpec("去空格", 1, 1, "text", "去空格(文本)", "去除首尾空白；不隐式转换数字。", "去空格(' 示例 ')"),
    FunctionSpec("拼接", 1, 20, "text", "拼接(文本1, 文本2, …)", "仅接受文本，按顺序连接。", "拼接('A', 'B')"),
    FunctionSpec("空值取代", 2, 20, "coalesce", "空值取代(值1, 值2, …)",
                 "返回首个非空值；候选类型一致；空字符串不是空值。", "空值取代(空, '默认')"),
    FunctionSpec("日期", 1, 1, "date", "日期(文本或日期时间)",
                 "文本严格使用 YYYY-MM-DD；日期时间取日期部分。", "日期('2026-10-01')"),
    FunctionSpec("日期加减", 3, 3, "first", "日期加减(日期, 整数增量, 单位)",
                 "单位：年/月/天/小时/分钟/秒；日/时/分为别名。月末截取；小时以下需日期时间。", "日期加减(当前日期, 1, '天')"),
    FunctionSpec("日期间隔", 3, 3, "number", "日期间隔(开始, 结束, 单位)",
                 "两端类型一致；单位：天/小时/分钟/秒（或日/时/分）；结果向零取整。", "日期间隔(当前日期, 日期加减(当前日期, 1, '天'), '天')"),
    FunctionSpec("日期格式化", 2, 2, "text", "日期格式化(日期, 格式)",
                 "格式：YYYY-MM-DD、YYYYMMDD、YYYY-MM-DD HH:mm:ss；兼容 yyyy-MM-dd 等同义格式。", "日期格式化(当前日期, 'YYYY-MM-DD')"),
    FunctionSpec("四舍五入", 2, 2, "number", "四舍五入(数值, 小数位)",
                 "十进制四舍五入；位数为 -12~12 的整数；不接受文本数字。", "四舍五入(12.345, 2)"),
    FunctionSpec("取整", 1, 1, "number", "取整(数值)", "向零截断，不是向下取整。", "取整(-12.8)"),
    FunctionSpec("绝对值", 1, 1, "number", "绝对值(数值)", "返回数值绝对值。", "绝对值(-12.8)"),
    FunctionSpec("当前日期", 0, 0, "date", "当前日期()", "读取本次执行的固定日期快照。", "当前日期()"),
    FunctionSpec("当前日期时间", 0, 0, "datetime", "当前日期时间()", "读取本次执行的固定日期时间快照。", "当前日期时间()"),
    *(FunctionSpec(name, count, count, "number", "", "", "", visible=False)
      for name, count in (("add", 2), ("sub", 2), ("mul", 2), ("div", 2), ("取负", 1))),
)
FUNCTION_BY_NAME = MappingProxyType({item.name: item for item in FUNCTIONS})
FUNCTION_ALIASES = MappingProxyType({alias: item.name for item in FUNCTIONS if item.visible
                                   for alias in (item.name, *item.aliases)})


@dataclass(frozen=True)
class VariableSpec:
    name: str
    value_type: str
    description: str


VARIABLES = (
    VariableSpec("当前日期", "date", "本次预览会话或批次固定的日期。"),
    VariableSpec("当前日期时间", "datetime", "本次预览会话或批次固定的日期时间。"),
    VariableSpec("当前时间", "time", "固定时钟的时间部分；不等同日期或文本。"),
    VariableSpec("当前执行批次号", "text", "普通预览为 preview，冻结预检为 prepared-…；不代表已投递。"),
    VariableSpec("当前配置编号", "text", "当前配置 ID。"),
    VariableSpec("上次成功执行时间", "datetime", "最近成功投递时间；当前尚未正式执行时为 空。"),
)
VARIABLE_TYPES = MappingProxyType({item.name: item.value_type for item in VARIABLES})
DATE_UNITS = MappingProxyType({"日": "天", "时": "小时", "分": "分钟"})
DATE_FORMATS = MappingProxyType({
    "YYYY-MM-DD": "%Y-%m-%d", "YYYYMMDD": "%Y%m%d", "YYYY-MM-DD HH:mm:ss": "%Y-%m-%d %H:%M:%S",
    "yyyy-MM-dd": "%Y-%m-%d", "yyyyMMdd": "%Y%m%d", "yyyy-MM-dd HH:mm:ss": "%Y-%m-%d %H:%M:%S",
})
SQL_FIELD_TYPES = MappingProxyType({
    **dict.fromkeys(("int", "bigint", "smallint", "tinyint", "numeric", "decimal", "money", "smallmoney", "float", "real"), "number"),
    **dict.fromkeys(("varchar", "nvarchar", "char", "nchar", "text", "ntext", "uniqueidentifier"), "text"),
    **dict.fromkeys(("datetime", "datetime2", "smalldatetime", "datetimeoffset"), "datetime"),
    "bit": "boolean", "date": "date", "time": "time",
})
