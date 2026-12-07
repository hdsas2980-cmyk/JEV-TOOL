"""Create-only policy using target-owned primary key descriptors."""
from .inspection import _identifier
from .metadata import normalize_business_info


def validate_new_identity(data, metadata, form_id):
    if str(metadata.get("Id") or "").casefold() != form_id.casefold():
        raise ValueError("新建预检查的目标元数据与操作对象不一致。")
    primary = _identifier(metadata.get("PkFieldName"))
    observation = normalize_business_info(metadata)
    paths = ["Model." + primary]
    if metadata.get("MasterPKFieldName"):
        paths.append("Model." + _identifier(metadata["MasterPKFieldName"]))
    for entity in observation["entities"]:
        key = entity["primary_key"]["key"]
        if key:
            if not entity["path"]:
                raise ValueError("目标主键实体路径不明确，不能确认新建报文。")
            paths.append(entity["path"] + "." + _identifier(key))
    for path in paths:
        values = [data]
        for segment in path.split("."):
            repeated = segment.endswith("[]")
            name = segment[:-2] if repeated else segment
            next_values = []
            for container in values:
                if not isinstance(container, dict):
                    raise ValueError("目标主键所在实体不是对象，不能确认新建报文。")  # noqa: TRY004 - configuration boundary
                matches = [value for key, value in container.items() if key.casefold() == name.casefold()]
                if len(matches) > 1:
                    raise ValueError("目标主键路径存在大小写重复属性。")
                if not matches:
                    continue
                if repeated:
                    if not isinstance(matches[0], list):
                        raise ValueError("目标主键所在分录不是数组。")
                    next_values.extend(matches[0])
                else:
                    next_values.extend(matches)
            values = next_values
        if any(isinstance(value, bool) or value not in (None, "", 0, "0") for value in values):
            raise ValueError("自动触发仅允许新建；已有目标内码必须走人工差异核对。")
