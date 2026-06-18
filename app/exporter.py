import io
from typing import List, Optional, Tuple, Dict, Any
from datetime import datetime
from sqlalchemy.orm import Session
import pandas as pd
from fastapi import HTTPException, status
from . import models


def _resolve_batch(db: Session, assignment_id: int, batch_id: Optional[int]) -> Tuple[models.GradingBatch, List[models.Grade]]:
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")

    if batch_id:
        batch = db.query(models.GradingBatch).filter(
            models.GradingBatch.id == batch_id,
            models.GradingBatch.assignment_id == assignment_id
        ).first()
        if not batch:
            raise HTTPException(status_code=404, detail="批改批次不存在")
        grades = db.query(models.Grade).filter(models.Grade.batch_id == batch_id).all()
    else:
        latest_batch = db.query(models.GradingBatch).filter(
            models.GradingBatch.assignment_id == assignment_id
        ).order_by(models.GradingBatch.created_at.desc()).first()
        if not latest_batch:
            raise HTTPException(status_code=400, detail="该作业尚无批改记录")
        grades = db.query(models.Grade).filter(models.Grade.batch_id == latest_batch.id).all()
        batch = latest_batch

    return batch, grades


def _build_meta_rows(
    assignment_title: str,
    batch_name: str,
    rubric_version: Optional[int],
    query_params: Dict[str, Any],
    record_count: int
) -> pd.DataFrame:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta = [
        {"项目": "作业名称", "值": assignment_title},
        {"项目": "批改批次", "值": batch_name},
        {"项目": "规则版本", "值": f"v{rubric_version}" if rubric_version else "未指定"},
        {"项目": "生成时间", "值": now_str},
        {"项目": "查询条件", "值": str(query_params) if query_params else "无"},
        {"项目": "记录数量", "值": record_count},
    ]
    return pd.DataFrame(meta)


def _autosize_columns(worksheet) -> None:
    for column in worksheet.columns:
        max_length = 0
        column_letter = column[0].column_letter
        for cell in column:
            try:
                if cell.value is not None and len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except Exception:
                pass
        adjusted_width = min(max_length + 2, 60)
        worksheet.column_dimensions[column_letter].width = adjusted_width


def export_grades_to_excel(
    db: Session,
    assignment_id: int,
    batch_id: Optional[int] = None,
    query_params: Optional[Dict[str, Any]] = None
) -> Tuple[bytes, int, Dict[str, Any]]:
    batch, grades = _resolve_batch(db, assignment_id, batch_id)
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    rubric_version = batch.rubric.version if batch.rubric else None

    if not grades:
        note = "当前批次无成绩记录"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{note}，无法导出空结果"
        )

    data = []
    for grade in grades:
        submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
        data.append({
            "学号": grade.student_id,
            "姓名": submission.student_name if submission else "",
            "自动评分": grade.auto_score,
            "人工评分": grade.manual_score if grade.manual_score is not None else "-",
            "最终成绩": grade.final_score,
            "自动评注": grade.auto_feedback if grade.auto_feedback else "",
            "教师评注": grade.manual_feedback if grade.manual_feedback else "",
            "合并评注": grade.combined_feedback if grade.combined_feedback else "",
            "提交版本": submission.version if submission else 0,
            "提交时间": submission.submitted_at.strftime("%Y-%m-%d %H:%M:%S") if submission and submission.submitted_at else "",
            "是否迟交": "是" if submission and submission.is_late else "否",
            "批改时间": grade.graded_at.strftime("%Y-%m-%d %H:%M:%S") if grade.graded_at else "",
            "备注": "",
        })

    df = pd.DataFrame(data)

    rule_details_rows = []
    for grade in grades:
        for detail in grade.rule_details:
            submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
            rule_details_rows.append({
                "学号": grade.student_id,
                "姓名": submission.student_name if submission else "",
                "规则名称": detail.rule_name,
                "规则满分": detail.rule_score,
                "是否命中": "是" if detail.matched else "否",
                "实际得分": detail.score_got,
                "扣分": detail.deducted,
                "说明": detail.reason if detail.reason else "",
            })
    df_rules = pd.DataFrame(rule_details_rows) if rule_details_rows else None

    meta_df = _build_meta_rows(
        assignment_title=assignment.title,
        batch_name=batch.name,
        rubric_version=rubric_version,
        query_params=query_params or {},
        record_count=len(data)
    )

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        meta_df.to_excel(writer, index=False, sheet_name="导出元信息")
        _autosize_columns(writer.sheets["导出元信息"])

        df.to_excel(writer, index=False, sheet_name=f"成绩表")
        _autosize_columns(writer.sheets["成绩表"])

        if df_rules is not None:
            df_rules.to_excel(writer, index=False, sheet_name="规则命中明细")
            _autosize_columns(writer.sheets["规则命中明细"])

    meta_info = {
        "assignment_title": assignment.title,
        "batch_name": batch.name,
        "batch_id": batch.id,
        "rubric_version": rubric_version,
        "record_count": len(data),
    }
    return output.getvalue(), len(data), meta_info


def export_missing_to_excel(
    db: Session,
    assignment_id: int,
    query_params: Optional[Dict[str, Any]] = None
) -> Tuple[bytes, int, Dict[str, Any]]:
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")

    enrolled_students = db.query(models.StudentAssignment).filter(
        models.StudentAssignment.assignment_id == assignment_id
    ).all()

    submitted_student_ids = {s.student_id for s in db.query(models.Submission).filter(
        models.Submission.assignment_id == assignment_id
    ).all()}

    missing_students = []
    for sa in enrolled_students:
        if sa.student_id not in submitted_student_ids:
            missing_students.append({
                "学号": sa.student_id,
                "姓名": sa.student_name,
                "导入时间": sa.imported_at.strftime("%Y-%m-%d %H:%M:%S") if sa.imported_at else "",
                "是否缺交": "是",
                "备注": "",
            })

    if not missing_students:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="缺交名单为空，无法导出空结果（所有学生均已提交）"
        )

    df = pd.DataFrame(missing_students)
    meta_df = _build_meta_rows(
        assignment_title=assignment.title,
        batch_name="缺交名单（全部批次）",
        rubric_version=None,
        query_params=query_params or {},
        record_count=len(missing_students)
    )

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        meta_df.to_excel(writer, index=False, sheet_name="导出元信息")
        _autosize_columns(writer.sheets["导出元信息"])

        df.to_excel(writer, index=False, sheet_name="缺交名单")
        _autosize_columns(writer.sheets["缺交名单"])

    meta_info = {
        "assignment_title": assignment.title,
        "batch_name": None,
        "batch_id": None,
        "rubric_version": None,
        "record_count": len(missing_students),
    }
    return output.getvalue(), len(missing_students), meta_info


def export_grading_logs_to_excel(
    db: Session,
    assignment_id: int,
    batch_id: Optional[int] = None,
    query_params: Optional[Dict[str, Any]] = None
) -> Tuple[bytes, int, Dict[str, Any]]:
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")

    if batch_id:
        batch = db.query(models.GradingBatch).filter(
            models.GradingBatch.id == batch_id,
            models.GradingBatch.assignment_id == assignment_id
        ).first()
        if not batch:
            raise HTTPException(status_code=404, detail="批改批次不存在")
        logs = db.query(models.GradingLog).filter(
            models.GradingLog.batch_id == batch_id
        ).order_by(models.GradingLog.created_at).all()
        batch_name = batch.name
        rubric_version = batch.rubric.version if batch.rubric else None
    else:
        batch_ids = [b.id for b in db.query(models.GradingBatch).filter(
            models.GradingBatch.assignment_id == assignment_id
        ).all()]
        logs = db.query(models.GradingLog).filter(
            models.GradingLog.batch_id.in_(batch_ids) if batch_ids else (1 == 0)
        ).order_by(models.GradingLog.created_at).all() if batch_ids else []
        batch_name = "所有批次"
        rubric_version = None
        batch = None

    if not logs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="批改日志为空，无法导出空结果"
        )

    data = []
    for log in logs:
        b = db.query(models.GradingBatch).filter(models.GradingBatch.id == log.batch_id).first()
        data.append({
            "批改批次": b.name if b else "",
            "学号": log.student_id,
            "姓名": log.student_name,
            "操作类型": log.action,
            "详细信息": log.details if log.details else "",
            "操作时间": log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "",
            "备注": "",
        })

    df = pd.DataFrame(data)
    meta_df = _build_meta_rows(
        assignment_title=assignment.title,
        batch_name=batch_name,
        rubric_version=rubric_version,
        query_params=query_params or {},
        record_count=len(data)
    )

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        meta_df.to_excel(writer, index=False, sheet_name="导出元信息")
        _autosize_columns(writer.sheets["导出元信息"])

        df.to_excel(writer, index=False, sheet_name="批改日志")
        _autosize_columns(writer.sheets["批改日志"])

    meta_info = {
        "assignment_title": assignment.title,
        "batch_name": batch.name if batch else None,
        "batch_id": batch.id if batch else None,
        "rubric_version": rubric_version,
        "record_count": len(data),
    }
    return output.getvalue(), len(data), meta_info
