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


class AppealCreate(BaseModel):
    grade_id: int
    rule_detail_id: int
    appeal_reason: str
    supplementary_material: Optional[str] = None

    @field_validator("appeal_reason")
    @classmethod
    def reason_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("申诉理由不能为空")
        return v.strip()


class AppealHandle(BaseModel):
    action: str
    handle_opinion: str
    adjust_score_to: Optional[float] = None

    @field_validator("action")
    @classmethod
    def validate_action(cls, v: str) -> str:
        if v not in ("accept", "reject", "adjust"):
            raise ValueError("action 必须是 accept、reject 或 adjust")
        return v

    @field_validator("handle_opinion")
    @classmethod
    def opinion_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("处理意见不能为空")
        return v.strip()


class AppealResponse(BaseModel):
    id: int
    grade_id: int
    rule_detail_id: Optional[int]
    rule_item_id: Optional[int]
    rule_name: str
    current_score: float
    rule_max_score: float
    appeal_reason: str
    supplementary_material: Optional[str]
    student_id: str
    status: str
    created_at: datetime
    handled_at: Optional[datetime]
    handled_by: Optional[int]
    handle_opinion: Optional[str]
    adjust_score_to: Optional[float]

    class Config:
        from_attributes = True


class ScoreAdjustmentResponse(BaseModel):
    id: int
    grade_id: int
    appeal_id: Optional[int]
    rule_detail_id: Optional[int]
    rule_name: str
    original_score: float
    adjusted_score: float
    score_diff: float
    original_final: float
    adjusted_final: float
    final_diff: float
    reason: Optional[str]
    handled_by: Optional[int]
    created_at: datetime

    class Config:
        from_attributes = True


class ReviewCreate(BaseModel):
    grade_id: int
    result: str
    comment: Optional[str] = None

    @field_validator("result")
    @classmethod
    def validate_result(cls, v: str) -> str:
        if v not in ("passed", "needs_correction", "disputed"):
            raise ValueError("result 必须是 passed、needs_correction 或 disputed")
        return v


class ReviewResolve(BaseModel):
    resolve_note: str

    @field_validator("resolve_note")
    @classmethod
    def note_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("争议解决说明不能为空")
        return v.strip()


class ReviewResponse(BaseModel):
    id: int
    grade_id: int
    reviewer_id: int
    original_grader_id: Optional[int]
    result: str
    comment: Optional[str]
    created_at: datetime
    dispute_resolved: bool
    resolved_at: Optional[datetime]
    resolved_by: Optional[int]
    resolve_note: Optional[str]

    class Config:
        from_attributes = True


class GradeFullDetailResponse(BaseModel):
    id: int
    submission_id: int
    batch_id: int
    student_id: str
    auto_score: float
    manual_score: Optional[float]
    final_score: float
    original_final_score: float
    auto_feedback: Optional[str]
    manual_feedback: Optional[str]
    combined_feedback: Optional[str]
    graded_at: datetime
    graded_by: int
    archive_status: str
    archived_at: Optional[datetime]
    archived_by: Optional[int]
    review_status: str
    rule_details: List[GradeRuleDetailResponse] = []
    appeals: List[AppealResponse] = []
    reviews: List[ReviewResponse] = []
    adjustments: List[ScoreAdjustmentResponse] = []

    class Config:
        from_attributes = True


class ArchiveRequest(BaseModel):
    pass
