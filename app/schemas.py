from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List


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


class RubricResponse(BaseModel):
    id: int
    assignment_id: int
    version: int
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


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
