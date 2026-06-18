from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text, Boolean, JSON
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    role = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

    assignments_created = relationship("Assignment", back_populates="creator")


class Assignment(Base):
    __tablename__ = "assignments"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True)
    description = Column(Text)
    deadline = Column(DateTime)
    creator_id = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime, default=datetime.utcnow)
    is_active = Column(Boolean, default=True)

    creator = relationship("User", back_populates="assignments_created")
    rubrics = relationship("Rubric", back_populates="assignment", order_by="Rubric.version.desc()")
    students = relationship("StudentAssignment", back_populates="assignment")
    submissions = relationship("Submission", back_populates="assignment")
    grading_batches = relationship("GradingBatch", back_populates="assignment", order_by="GradingBatch.created_at.desc()")


class Rubric(Base):
    __tablename__ = "rubrics"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"))
    version = Column(Integer, default=1)
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    assignment = relationship("Assignment", back_populates="rubrics")
    rule_items = relationship("RubricRuleItem", back_populates="rubric", cascade="all, delete-orphan", order_by="RubricRuleItem.order_index")


class RubricRuleItem(Base):
    __tablename__ = "rubric_rule_items"

    id = Column(Integer, primary_key=True, index=True)
    rubric_id = Column(Integer, ForeignKey("rubrics.id"), nullable=False)
    name = Column(String(200), nullable=False)
    score = Column(Float, nullable=False, default=0.0)
    match_condition = Column(Text, nullable=True)
    deduct_condition = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    order_index = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    rubric = relationship("Rubric", back_populates="rule_items")


class GradeRuleDetail(Base):
    __tablename__ = "grade_rule_details"

    id = Column(Integer, primary_key=True, index=True)
    grade_id = Column(Integer, ForeignKey("grades.id"), nullable=False)
    rule_item_id = Column(Integer, ForeignKey("rubric_rule_items.id"), nullable=True)
    rule_name = Column(String(200), nullable=False)
    rule_score = Column(Float, nullable=False, default=0.0)
    matched = Column(Boolean, default=False)
    score_got = Column(Float, default=0.0)
    deducted = Column(Float, default=0.0)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    grade = relationship("Grade", back_populates="rule_details")
    rule_item = relationship("RubricRuleItem")


class StudentAssignment(Base):
    __tablename__ = "student_assignments"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"))
    student_id = Column(String, index=True)
    student_name = Column(String)
    imported_at = Column(DateTime, default=datetime.utcnow)

    assignment = relationship("Assignment", back_populates="students")


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"))
    student_id = Column(String, index=True)
    student_name = Column(String)
    version = Column(Integer, default=1)
    content = Column(Text)
    attachment_path = Column(String)
    submitted_at = Column(DateTime, default=datetime.utcnow)
    is_late = Column(Boolean, default=False)

    assignment = relationship("Assignment", back_populates="submissions")
    grades = relationship("Grade", back_populates="submission")


class GradingBatch(Base):
    __tablename__ = "grading_batches"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"))
    rubric_id = Column(Integer, ForeignKey("rubrics.id"))
    name = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"))

    assignment = relationship("Assignment", back_populates="grading_batches")
    rubric = relationship("Rubric")
    grades = relationship("Grade", back_populates="batch")
    logs = relationship("GradingLog", back_populates="batch")


class Grade(Base):
    __tablename__ = "grades"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"))
    batch_id = Column(Integer, ForeignKey("grading_batches.id"))
    student_id = Column(String, index=True)
    auto_score = Column(Float, default=0.0)
    manual_score = Column(Float)
    final_score = Column(Float, default=0.0)
    auto_feedback = Column(Text)
    manual_feedback = Column(Text)
    combined_feedback = Column(Text)
    graded_at = Column(DateTime, default=datetime.utcnow)
    graded_by = Column(Integer, ForeignKey("users.id"))

    submission = relationship("Submission", back_populates="grades")
    batch = relationship("GradingBatch", back_populates="grades")
    rule_details = relationship("GradeRuleDetail", back_populates="grade", cascade="all, delete-orphan")


class GradingLog(Base):
    __tablename__ = "grading_logs"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("grading_batches.id"))
    student_id = Column(String, index=True)
    student_name = Column(String)
    action = Column(String)
    details = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"))

    batch = relationship("GradingBatch", back_populates="logs")


class ExportRecord(Base):
    __tablename__ = "export_records"

    id = Column(Integer, primary_key=True, index=True)
    export_type = Column(String(50), nullable=False)
    assignment_id = Column(Integer, ForeignKey("assignments.id"), nullable=False)
    batch_id = Column(Integer, ForeignKey("grading_batches.id"), nullable=True)
    rubric_version = Column(Integer, nullable=True)
    query_params = Column(JSON, nullable=True)
    generated_at = Column(DateTime, default=datetime.utcnow)
    generated_by = Column(Integer, ForeignKey("users.id"))
    filename = Column(String(500))
    record_count = Column(Integer, default=0)
    note = Column(Text, nullable=True)
