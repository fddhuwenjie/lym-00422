import io
from typing import List
from sqlalchemy.orm import Session
import pandas as pd
from fastapi import HTTPException, status
from . import models


def export_grades_to_excel(db: Session, assignment_id: int, batch_id: int = None) -> bytes:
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
            "批改时间": grade.graded_at.strftime("%Y-%m-%d %H:%M:%S") if grade.graded_at else ""
        })

    df = pd.DataFrame(data)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name=f"成绩表_{batch.name}")
        
        workbook = writer.book
        worksheet = writer.sheets[f"成绩表_{batch.name}"]
        
        for column in worksheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column_letter].width = adjusted_width
    
    return output.getvalue()


def export_missing_to_excel(db: Session, assignment_id: int) -> bytes:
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
                "导入时间": sa.imported_at.strftime("%Y-%m-%d %H:%M:%S") if sa.imported_at else ""
            })

    df = pd.DataFrame(missing_students)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name="缺交名单")
        
        workbook = writer.book
        worksheet = writer.sheets["缺交名单"]
        
        for column in worksheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column_letter].width = adjusted_width
    
    return output.getvalue()


def export_grading_logs_to_excel(db: Session, assignment_id: int, batch_id: int = None) -> bytes:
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
        logs = db.query(models.GradingLog).filter(models.GradingLog.batch_id == batch_id).order_by(models.GradingLog.created_at).all()
    else:
        batch_ids = [b.id for b in db.query(models.GradingBatch).filter(
            models.GradingBatch.assignment_id == assignment_id
        ).all()]
        logs = db.query(models.GradingLog).filter(
            models.GradingLog.batch_id.in_(batch_ids)
        ).order_by(models.GradingLog.created_at).all()

    data = []
    for log in logs:
        batch = db.query(models.GradingBatch).filter(models.GradingBatch.id == log.batch_id).first()
        data.append({
            "批改批次": batch.name if batch else "",
            "学号": log.student_id,
            "姓名": log.student_name,
            "操作类型": log.action,
            "详细信息": log.details if log.details else "",
            "操作时间": log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else ""
        })

    df = pd.DataFrame(data)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name="批改日志")
        
        workbook = writer.book
        worksheet = writer.sheets["批改日志"]
        
        for column in worksheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column_letter].width = adjusted_width
    
    return output.getvalue()
