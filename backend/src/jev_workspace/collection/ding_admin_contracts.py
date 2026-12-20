"""Closed NX contracts. Never forward an arbitrary field or provider method."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import Ref

DepartmentId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,17}$")]
UserId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[^\s,，\x00-\x1f\x7f]+$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Application(Strict):
    application_ref: Ref


class Department(Application):
    department_id: DepartmentId


class User(Application):
    user_id: UserId


class Page(Application):
    cursor: int = Field(default=0, ge=0, le=2**63 - 1)
    size: int = Field(default=50, ge=1, le=50)


class Members(Page):
    department_id: DepartmentId


class DepartmentChanges(Strict):
    parent_id: DepartmentId | None = None
    name: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[^,，\-\x00-\x1f\x7f]+$")


class UserChanges(Strict):
    department_ids: list[DepartmentId] | None = Field(default=None, min_length=1, max_length=100)
    name: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=200)
    job_number: str | None = Field(default=None, max_length=50)


class Row(Strict):
    row_id: Ref

    @model_validator(mode="after")
    def nonempty(self):
        changes = self.changes.model_dump(exclude_unset=True)
        ids = changes.pop("department_ids", [])
        if ids is None or len(set(ids)) != len(ids):
            raise ValueError("必须提供非空且互不重复的完整部门列表。")
        if (not changes and not ids) or any(not v or v != v.strip() or not v.isprintable() for v in changes.values()):
            raise ValueError("修改值不能为空或包含控制字符。")
        return self


class EditDepartment(Row):
    action: Literal["department.update"]
    department_id: DepartmentId
    changes: DepartmentChanges


class EditUser(Row):
    action: Literal["user.update"]
    user_id: UserId
    changes: UserChanges


class Status(Application):
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,80}$")


class Preview(Status):
    rows: list[Annotated[EditDepartment | EditUser, Field(discriminator="action")]] = Field(min_length=1, max_length=20)

    @property
    def changes_structure(self):
        return any({"department_ids", "parent_id"} & row.changes.model_fields_set for row in self.rows)

    @model_validator(mode="after")
    def unique_rows(self):
        targets = {(r.action, r.department_id if isinstance(r, EditDepartment) else r.user_id) for r in self.rows}
        if len(targets) != len(self.rows) or len({r.row_id for r in self.rows}) != len(self.rows):
            raise ValueError("行号和修改对象均不能重复。")
        return self


class Confirm(Preview):
    preview_token: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: bool

    @model_validator(mode="after")
    def explicit(self):
        if not self.confirm:
            raise ValueError("必须明确确认。")
        return self


REQUESTS = {
    "organization": Application, "departments/list": Department, "departments/get": Department,
    "users/list": Members, "users/get": User, "employment/onjob": Page, "employment/dismissed": Page,
    "batch/preview": Preview, "batch/confirm": Confirm, "batch/status": Status,
}
