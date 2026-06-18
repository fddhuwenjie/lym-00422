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


def export_quality_inspection_to_excel(
    db: Session,
    assignment_id: int,
    batch_id: Optional[int] = None,
    student_id: Optional[str] = None,
    appeal_status: Optional[str] = None,
    review_status: Optional[str] = None,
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
        grade_query = db.query(models.Grade).filter(models.Grade.batch_id == batch_id)
        batch_name = batch.name
        rubric_version = batch.rubric.version if batch.rubric else None
    else:
        batch_ids = [b.id for b in db.query(models.GradingBatch).filter(
            models.GradingBatch.assignment_id == assignment_id
        ).all()]
        grade_query = db.query(models.Grade).filter(
            models.Grade.batch_id.in_(batch_ids) if batch_ids else (1 == 0)
        ) if batch_ids else db.query(models.Grade).filter(models.Grade.id == -1)
        batch_name = "所有批次"
        batch = None
        rubric_version = None

    if student_id:
        grade_query = grade_query.filter(models.Grade.student_id == student_id)
    if review_status:
        grade_query = grade_query.filter(models.Grade.review_status == review_status)

    all_grades = grade_query.order_by(models.Grade.student_id).all()

    filtered_grades = []
    for g in all_grades:
        match = True
        if appeal_status:
            if appeal_status == "none":
                match = len(g.appeals) == 0
            else:
                match = any(a.status == appeal_status for a in g.appeals)
        if match:
            filtered_grades.append(g)

    if not filtered_grades:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="质检导出结果为空，无符合筛选条件的记录"
        )

    summary_rows = []
    for g in filtered_grades:
        submission = db.query(models.Submission).filter(models.Submission.id == g.submission_id).first()
        appeal_count = len(g.appeals)
        pending_appeals = sum(1 for a in g.appeals if a.status == "pending")
        review_count = len(g.reviews)
        disputed_reviews = sum(1 for r in g.reviews if r.result == "disputed" and not r.dispute_resolved)
        adjustment_count = len(g.adjustments)
        total_adjust_diff = sum(adj.final_diff for adj in g.adjustments)

        appeal_status_text = "无申诉"
        if appeal_count > 0:
            statuses = set(a.status for a in g.appeals)
            if "pending" in statuses:
                appeal_status_text = "有待处理申诉"
            elif "adjusted" in statuses or "accepted" in statuses:
                appeal_status_text = "申诉已处理(有调整)"
            elif "rejected" in statuses:
                appeal_status_text = "申诉已驳回"

        review_status_display = {
            "not_reviewed": "未复核",
            "passed": "复核通过",
            "needs_correction": "需修正",
            "disputed": "存在争议"
        }.get(g.review_status, g.review_status)

        summary_rows.append({
            "学号": g.student_id,
            "姓名": submission.student_name if submission else "",
            "批次ID": g.batch_id,
            "自动评分": g.auto_score,
            "人工评分": g.manual_score if g.manual_score is not None else "-",
            "原始成绩": g.original_final_score,
            "最终成绩": g.final_score,
            "成绩调整差值": total_adjust_diff,
            "申诉条数": appeal_count,
            "待处理申诉数": pending_appeals,
            "申诉状态": appeal_status_text,
            "复核条数": review_count,
            "未解决争议数": disputed_reviews,
            "复核状态": review_status_display,
            "调整明细条数": adjustment_count,
            "归档状态": "已归档" if g.archive_status == "archived" else "未归档",
            "归档时间": g.archived_at.strftime("%Y-%m-%d %H:%M:%S") if g.archived_at else "",
            "批改时间": g.graded_at.strftime("%Y-%m-%d %H:%M:%S") if g.graded_at else "",
        })
    df_summary = pd.DataFrame(summary_rows)

    appeal_rows = []
    for g in filtered_grades:
        submission = db.query(models.Submission).filter(models.Submission.id == g.submission_id).first()
        for appeal in g.appeals:
            status_map = {"pending": "待处理", "accepted": "已受理", "rejected": "已驳回", "adjusted": "已调整"}
            appeal_rows.append({
                "学号": g.student_id,
                "姓名": submission.student_name if submission else "",
                "成绩ID": g.id,
                "申诉ID": appeal.id,
                "规则项名称": appeal.rule_name,
                "申诉时得分": appeal.current_score,
                "规则满分": appeal.rule_max_score,
                "申诉理由": appeal.appeal_reason,
                "补充材料": appeal.supplementary_material if appeal.supplementary_material else "",
                "申诉状态": status_map.get(appeal.status, appeal.status),
                "申诉提交时间": appeal.created_at.strftime("%Y-%m-%d %H:%M:%S") if appeal.created_at else "",
                "处理人ID": appeal.handled_by if appeal.handled_by else "",
                "处理时间": appeal.handled_at.strftime("%Y-%m-%d %H:%M:%S") if appeal.handled_at else "",
                "处理意见": appeal.handle_opinion if appeal.handle_opinion else "",
                "调整后得分": appeal.adjust_score_to if appeal.adjust_score_to is not None else "",
            })
    df_appeals = pd.DataFrame(appeal_rows) if appeal_rows else pd.DataFrame([{"提示": "无申诉记录"}])

    review_rows = []
    for g in filtered_grades:
        submission = db.query(models.Submission).filter(models.Submission.id == g.submission_id).first()
        for review in g.reviews:
            result_map = {"passed": "通过", "needs_correction": "需修正", "disputed": "存在争议"}
            reviewer = db.query(models.User).filter(models.User.id == review.reviewer_id).first()
            review_rows.append({
                "学号": g.student_id,
                "姓名": submission.student_name if submission else "",
                "成绩ID": g.id,
                "复核ID": review.id,
                "复核人ID": review.reviewer_id,
                "复核人账号": reviewer.username if reviewer else "",
                "原批改人ID": review.original_grader_id if review.original_grader_id else "",
                "复核结果": result_map.get(review.result, review.result),
                "复核评注": review.comment if review.comment else "",
                "复核时间": review.created_at.strftime("%Y-%m-%d %H:%M:%S") if review.created_at else "",
                "争议是否解决": "是" if review.dispute_resolved else "否",
                "争议解决说明": review.resolve_note if review.resolve_note else "",
                "解决时间": review.resolved_at.strftime("%Y-%m-%d %H:%M:%S") if review.resolved_at else "",
                "解决人ID": review.resolved_by if review.resolved_by else "",
            })
    df_reviews = pd.DataFrame(review_rows) if review_rows else pd.DataFrame([{"提示": "无复核记录"}])

    adjust_rows = []
    for g in filtered_grades:
        submission = db.query(models.Submission).filter(models.Submission.id == g.submission_id).first()
        for adj in g.adjustments:
            adjust_rows.append({
                "学号": g.student_id,
                "姓名": submission.student_name if submission else "",
                "成绩ID": g.id,
                "调整ID": adj.id,
                "关联申诉ID": adj.appeal_id if adj.appeal_id else "（无，人工批改直接调整）",
                "规则项名称": adj.rule_name,
                "规则项原得分": adj.original_score,
                "规则项调整后得分": adj.adjusted_score,
                "规则项分值差": adj.score_diff,
                "调整前最终成绩": adj.original_final,
                "调整后最终成绩": adj.adjusted_final,
                "最终成绩差值": adj.final_diff,
                "调整原因": adj.reason if adj.reason else "",
                "处理人ID": adj.handled_by if adj.handled_by else "",
                "调整时间": adj.created_at.strftime("%Y-%m-%d %H:%M:%S") if adj.created_at else "",
            })
    df_adjust = pd.DataFrame(adjust_rows) if adjust_rows else pd.DataFrame([{"提示": "无调整明细记录"}])

    rule_detail_rows = []
    for g in filtered_grades:
        submission = db.query(models.Submission).filter(models.Submission.id == g.submission_id).first()
        for rd in g.rule_details:
            rule_detail_rows.append({
                "学号": g.student_id,
                "姓名": submission.student_name if submission else "",
                "成绩ID": g.id,
                "规则项名称": rd.rule_name,
                "规则满分": rd.rule_score,
                "是否命中": "是" if rd.matched else "否",
                "实际得分": rd.score_got,
                "扣分": rd.deducted,
                "得分说明": rd.reason if rd.reason else "",
                "最终成绩": g.final_score,
                "归档状态": "已归档" if g.archive_status == "archived" else "未归档",
            })
    df_rules = pd.DataFrame(rule_detail_rows) if rule_detail_rows else pd.DataFrame([{"提示": "无规则明细"}])

    meta_df = _build_meta_rows(
        assignment_title=assignment.title,
        batch_name=batch_name,
        rubric_version=rubric_version,
        query_params=query_params or {},
        record_count=len(summary_rows)
    )
    now_row = pd.DataFrame([{"项目": "质检报告生成时间", "值": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}])
    extra_row = pd.DataFrame([{"项目": "申诉条数", "值": len(appeal_rows)},
                              {"项目": "复核条数", "值": len(review_rows)},
                              {"项目": "调整明细条数", "值": len(adjust_rows)}])
    meta_df = pd.concat([meta_df, now_row, extra_row], ignore_index=True)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        meta_df.to_excel(writer, index=False, sheet_name="质检导出元信息")
        _autosize_columns(writer.sheets["质检导出元信息"])

        df_summary.to_excel(writer, index=False, sheet_name="质检总览（成绩汇总）")
        _autosize_columns(writer.sheets["质检总览（成绩汇总）"])

        df_rules.to_excel(writer, index=False, sheet_name="原成绩规则明细")
        _autosize_columns(writer.sheets["原成绩规则明细"])

        df_appeals.to_excel(writer, index=False, sheet_name="申诉记录")
        _autosize_columns(writer.sheets["申诉记录"])

        df_reviews.to_excel(writer, index=False, sheet_name="二次复核记录")
        _autosize_columns(writer.sheets["二次复核记录"])

        df_adjust.to_excel(writer, index=False, sheet_name="成绩调整明细")
        _autosize_columns(writer.sheets["成绩调整明细"])

    meta_info = {
        "assignment_title": assignment.title,
        "batch_name": batch.name if batch else None,
        "batch_id": batch.id if batch else None,
        "rubric_version": rubric_version,
        "record_count": len(summary_rows),
    }
    return output.getvalue(), len(summary_rows), meta_info
