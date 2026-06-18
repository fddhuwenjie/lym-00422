from pydantic import BaseModel, Field, field_validator
from datetime import datetime
from typing import Optional, List, Dict, Any


class UserCreate(BaseModel):
    username: str
    password: str
    role: str


class UserResponse(BaseModel):
    id: int
    username: str
    role: str
    created_at: datetime

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Optional[str] = None
    role: Optional[str] = None


class AssignmentCreate(BaseModel):
    title: str
    description: str
    deadline: datetime


class AssignmentResponse(BaseModel):
    id: int
    title: str
    description: str
    deadline: datetime
    creator_id: int
    created_at: datetime
    is_active: bool

    class Config:
        from_attributes = True


class RubricCreate(BaseModel):
    content: str


class RubricRuleItemCreate(BaseModel):
    name: str
    score: float = 0.0
    match_condition: Optional[str] = None
    deduct_condition: Optional[str] = None
    description: Optional[str] = None
    order_index: int = 0

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("规则名称不能为空")
        return v.strip()

    @field_validator("score")
    @classmethod
    def score_non_negative(cls, v: float) -> float:
        if v < 0:
            raise ValueError("规则分值不能为负数")
        return v


class RubricRuleItemUpdate(BaseModel):
    name: Optional[str] = None
    score: Optional[float] = None
    match_condition: Optional[str] = None
    deduct_condition: Optional[str] = None
    description: Optional[str] = None
    order_index: Optional[int] = None


class RubricRuleItemResponse(BaseModel):
    id: int
    rubric_id: int
    name: str
    score: float
    match_condition: Optional[str]
    deduct_condition: Optional[str]
    description: Optional[str]
    order_index: int
    created_at: datetime

    class Config:
        from_attributes = True


class RubricWithRulesResponse(BaseModel):
    id: int
    assignment_id: int
    version: int
    content: str
    created_at: datetime
    rule_items: List[RubricRuleItemResponse] = []
    total_score: float = 0.0

    class Config:
        from_attributes = True


class RubricResponse(BaseModel):
    id: int
    assignment_id: int
    version: int
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class BatchCreateRuleItems(BaseModel):
    rule_items: List[RubricRuleItemCreate]

    @field_validator("rule_items")
    @classmethod
    def validate_rule_items(cls, v: List[RubricRuleItemCreate]) -> List[RubricRuleItemCreate]:
        if not v:
            raise ValueError("规则项列表不能为空")
        names = [item.name for item in v]
        if len(names) != len(set(names)):
            dup_names = [n for n in names if names.count(n) > 1]
            raise ValueError(f"存在重复的规则名称: {', '.join(set(dup_names))}")
        total = sum(item.score for item in v)
        if total > 100:
            raise ValueError(f"所有规则项总分 ({total}) 不能超过 100 分")
        return v


class StudentImportItem(BaseModel):
    student_id: str
    student_name: str


class StudentImportResponse(BaseModel):
    success_count: int
    failed_count: int
    errors: List[str]


class StudentAssignmentResponse(BaseModel):
    id: int
    assignment_id: int
    student_id: str
    student_name: str
    imported_at: datetime

    class Config:
        from_attributes = True


class SubmissionCreate(BaseModel):
    content: Optional[str] = None


class SubmissionResponse(BaseModel):
    id: int
    assignment_id: int
    student_id: str
    student_name: str
    version: int
    content: Optional[str]
    attachment_path: Optional[str]
    submitted_at: datetime
    is_late: bool

    class Config:
        from_attributes = True


class GradeRuleDetailResponse(BaseModel):
    id: int
    grade_id: int
    rule_item_id: Optional[int]
    rule_name: str
    rule_score: float
    matched: bool
    score_got: float
    deducted: float
    reason: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class GradeDetailResponse(BaseModel):
    id: int
    submission_id: int
    batch_id: int
    student_id: str
    auto_score: float
    manual_score: Optional[float]
    final_score: float
    auto_feedback: Optional[str]
    manual_feedback: Optional[str]
    combined_feedback: Optional[str]
    graded_at: datetime
    graded_by: int
    rule_details: List[GradeRuleDetailResponse] = []

    class Config:
        from_attributes = True


class GradeResponse(BaseModel):
    id: int
    submission_id: int
    batch_id: int
    student_id: str
    auto_score: float
    manual_score: Optional[float]
    final_score: float
    auto_feedback: Optional[str]
    manual_feedback: Optional[str]
    combined_feedback: Optional[str]
    graded_at: datetime
    graded_by: int
    rule_details: List[GradeRuleDetailResponse] = []

    class Config:
        from_attributes = True


class GradingBatchCreate(BaseModel):
    name: str
    rubric_id: Optional[int] = None


class GradingBatchResponse(BaseModel):
    id: int
    assignment_id: int
    rubric_id: int
    name: str
    created_at: datetime
    created_by: int

    class Config:
        from_attributes = True


class ManualGradeUpdate(BaseModel):
    manual_score: float
    manual_feedback: Optional[str] = None


class AutoGradeResult(BaseModel):
    score: float
    feedback: str


class GradingLogResponse(BaseModel):
    id: int
    batch_id: int
    student_id: str
    student_name: str
    action: str
    details: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class ExportRecordResponse(BaseModel):
    id: int
    export_type: str
    assignment_id: int
    batch_id: Optional[int]
    rubric_version: Optional[int]
    query_params: Optional[Dict[str, Any]]
    generated_at: datetime
    generated_by: int
    filename: Optional[str]
    record_count: int
    note: Optional[str]

    class Config:
        from_attributes = True


class AutoGradeRuleResult(BaseModel):
    rule_name: str
    rule_score: float
    matched: bool
    score_got: float
    deducted: float
    reason: Optional[str]
