import os
import re
import shutil
from datetime import datetime
from typing import List, Tuple, Dict, Any, Optional
from fastapi import HTTPException, status, UploadFile
import pandas as pd
import io

from . import models, schemas

ALLOWED_EXTENSIONS = {".txt", ".pdf", ".doc", ".docx", ".xlsx", ".xls", ".csv", ".zip", ".py", ".java", ".cpp", ".c", ".h", ".js", ".ts", ".json", ".xml", ".md"}
ALLOWED_STUDENT_EXTENSIONS = {".xlsx", ".xls", ".csv"}

UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./uploads")


def ensure_upload_dir():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(os.path.join(UPLOAD_DIR, "submissions"), exist_ok=True)
    os.makedirs(os.path.join(UPLOAD_DIR, "rubrics"), exist_ok=True)


def validate_file_extension(filename: str, allowed_extensions: set) -> bool:
    ext = os.path.splitext(filename)[1].lower()
    return ext in allowed_extensions


def save_uploaded_file(file: UploadFile, subdir: str, student_id: str, assignment_id: int) -> str:
    ensure_upload_dir()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    ext = os.path.splitext(file.filename)[1].lower()
    new_filename = f"{student_id}_{assignment_id}_{timestamp}{ext}"
    file_path = os.path.join(UPLOAD_DIR, subdir, new_filename)
    
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    
    return file_path


def parse_student_list(file: UploadFile) -> List[Tuple[str, str]]:
    if not validate_file_extension(file.filename, ALLOWED_STUDENT_EXTENSIONS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"非法文件格式。仅支持: {', '.join(ALLOWED_STUDENT_EXTENSIONS)}"
        )
    
    content = file.file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    
    try:
        if ext == ".csv":
            df = pd.read_csv(io.BytesIO(content))
        else:
            df = pd.read_excel(io.BytesIO(content))
        
        df.columns = [str(col).strip().lower() for col in df.columns]
        
        if "student_id" not in df.columns or "student_name" not in df.columns:
            if "学号" in df.columns and "姓名" in df.columns:
                df = df.rename(columns={"学号": "student_id", "姓名": "student_name"})
            elif "id" in df.columns and "name" in df.columns:
                df = df.rename(columns={"id": "student_id", "name": "student_name"})
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="文件格式错误。必须包含 'student_id' 和 'student_name' 列（或 '学号'、'姓名'）"
                )
        
        students = []
        for _, row in df.iterrows():
            student_id = str(row["student_id"]).strip()
            student_name = str(row["student_name"]).strip()
            if student_id and student_name and student_id != "nan" and student_name != "nan":
                students.append((student_id, student_name))
        
        return students
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"文件解析失败: {str(e)}"
        )


def auto_grade_submission(content: str, rubric_content: str) -> Tuple[float, str]:
    score = 0.0
    feedback = []
    
    if not content or len(content.strip()) == 0:
        return 0.0, "提交内容为空"
    
    content_lower = content.lower()
    
    if len(content) > 50:
        score += 20
        feedback.append("内容完整性: +20分")
    elif len(content) > 20:
        score += 10
        feedback.append("内容完整性: +10分")
    else:
        feedback.append("内容完整性: 0分（内容过短）")
    
    if "答案" in content_lower or "solution" in content_lower or "实现" in content_lower:
        score += 30
        feedback.append("关键内容: +30分")
    
    if "错误" in content_lower or "error" in content_lower or "bug" in content_lower:
        score -= 10
        feedback.append("存在错误标识: -10分")
    
    keywords = ["完成", "实现", "测试", "通过", "correct", "done", "complete"]
    keyword_count = sum(1 for kw in keywords if kw in content_lower)
    keyword_score = min(keyword_count * 10, 30)
    if keyword_score > 0:
        feedback.append(f"关键词匹配: +{keyword_score}分")
    
    if "import" in content_lower or "def " in content_lower or "class " in content_lower or "function" in content_lower:
        score += 20
        feedback.append("代码结构: +20分")
    
    score = max(0.0, min(100.0, score))
    feedback_str = "\n".join(feedback) if feedback else "无自动评分反馈"
    
    return score, feedback_str


def combine_feedback(auto_feedback: str, manual_feedback: str) -> str:
    parts = []
    if auto_feedback:
        parts.append(f"【自动评注】\n{auto_feedback}")
    if manual_feedback:
        parts.append(f"【教师评注】\n{manual_feedback}")
    return "\n\n".join(parts) if parts else ""


def calculate_final_score(auto_score: float, manual_score: float = None) -> float:
    if manual_score is not None:
        return manual_score
    return auto_score


def validate_condition_format(condition: str, field_name: str = "匹配条件") -> None:
    if not condition or not condition.strip():
        return
    cond = condition.strip()
    valid_prefixes = ("contains:", "not_contains:", "regex:", "length_gt:", "length_lt:", "length_eq:", "keyword_any:", "keyword_all:")
    if not cond.startswith(valid_prefixes):
        valid_str = ", ".join(valid_prefixes)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name}格式错误: '{cond[:30]}...'。有效格式前缀: {valid_str}"
        )
    prefix = cond.split(":", 1)[0] + ":"
    value = cond[len(prefix):]
    if not value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name}格式错误: '{prefix}' 后缺少内容值"
        )
    if prefix == "regex:":
        try:
            re.compile(value)
        except re.error as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{field_name}正则表达式错误: {str(e)}"
            )
    if prefix in ("length_gt:", "length_lt:", "length_eq:"):
        try:
            int(value)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{field_name}格式错误: '{prefix}' 后必须是整数"
            )


def _eval_condition(cond: Optional[str], content: str, content_lower: str) -> Tuple[bool, Optional[str]]:
    if not cond or not cond.strip():
        return True, None
    cond_str = cond.strip()
    prefix = cond_str.split(":", 1)[0] + ":"
    value = cond_str[len(prefix):]

    if prefix == "contains:":
        kw = value.lower()
        if kw in content_lower:
            return True, f"包含关键词 '{value}'"
        return False, f"未包含关键词 '{value}'"

    if prefix == "not_contains:":
        kw = value.lower()
        if kw not in content_lower:
            return True, f"不包含关键词 '{value}'"
        return False, f"包含了禁止的关键词 '{value}'"

    if prefix == "regex:":
        try:
            if re.search(value, content, re.IGNORECASE):
                return True, f"匹配正则表达式 /{value}/"
            return False, f"不匹配正则表达式 /{value}/"
        except re.error:
            return False, "正则表达式编译错误"

    if prefix == "length_gt:":
        n = int(value)
        if len(content) > n:
            return True, f"内容长度 ({len(content)}) > {n}"
        return False, f"内容长度 ({len(content)}) <= {n}"

    if prefix == "length_lt:":
        n = int(value)
        if len(content) < n:
            return True, f"内容长度 ({len(content)}) < {n}"
        return False, f"内容长度 ({len(content)}) >= {n}"

    if prefix == "length_eq:":
        n = int(value)
        if len(content) == n:
            return True, f"内容长度等于 {n}"
        return False, f"内容长度 ({len(content)}) != {n}"

    if prefix == "keyword_any:":
        keywords = [k.strip().lower() for k in value.split(",") if k.strip()]
        matched = [k for k in keywords if k in content_lower]
        if matched:
            return True, f"匹配任一关键词: {', '.join(matched)}"
        return False, f"未匹配任何关键词 ({', '.join(keywords)})"

    if prefix == "keyword_all:":
        keywords = [k.strip().lower() for k in value.split(",") if k.strip()]
        missed = [k for k in keywords if k not in content_lower]
        if not missed:
            return True, f"匹配所有关键词"
        return False, f"缺少关键词: {', '.join(missed)}"

    return False, f"未知条件前缀: {prefix}"


def auto_grade_by_rules(
    content: str,
    rule_items: List[models.RubricRuleItem]
) -> Tuple[float, str, List[schemas.AutoGradeRuleResult]]:
    rule_results: List[schemas.AutoGradeRuleResult] = []
    feedback_lines: List[str] = []
    total_score = 0.0

    if not content or len(content.strip()) == 0:
        for item in rule_items:
            rule_results.append(schemas.AutoGradeRuleResult(
                rule_name=item.name,
                rule_score=item.score,
                matched=False,
                score_got=0.0,
                deducted=0.0,
                reason="提交内容为空"
            ))
            feedback_lines.append(f"{item.name}: 0分 (提交内容为空)")
        return 0.0, "提交内容为空\n" + "\n".join(feedback_lines), rule_results

    content_lower = content.lower()

    for item in rule_items:
        item_max = float(item.score or 0.0)
        matched_ok, match_reason = _eval_condition(item.match_condition, content, content_lower)

        score_got = 0.0
        deducted = 0.0
        matched = False
        reason_parts = []

        if matched_ok:
            matched = True
            score_got = item_max
            if match_reason:
                reason_parts.append(match_reason)

            deduct_ok, deduct_reason = _eval_condition(item.deduct_condition, content, content_lower)
            if deduct_ok and item.deduct_condition:
                deduct_amount = min(score_got, item_max)
                deducted = deduct_amount
                score_got = max(0.0, score_got - deduct_amount)
                reason_parts.append(f"触发扣分条件: {deduct_reason} (-{deduct_amount}分)")
        else:
            if match_reason:
                reason_parts.append(match_reason)

        total_score += score_got
        rule_results.append(schemas.AutoGradeRuleResult(
            rule_name=item.name,
            rule_score=item_max,
            matched=matched,
            score_got=score_got,
            deducted=deducted,
            reason="; ".join(reason_parts) if reason_parts else None
        ))

        sign = "+" if score_got > 0 else ""
        fb = f"{item.name}: {sign}{score_got:.1f}分 (满分{item_max:.1f}"
        if deducted > 0:
            fb += f", 扣{deducted:.1f}分"
        fb += ")"
        if reason_parts:
            fb += f" - {'; '.join(reason_parts)}"
        feedback_lines.append(fb)

    total_score = max(0.0, min(100.0, total_score))
    feedback_str = f"规则自动评分明细（共{len(rule_items)}条规则）:\n" + "\n".join(feedback_lines)
    feedback_str += f"\n自动评分合计: {total_score:.1f}/100"

    return total_score, feedback_str, rule_results


def build_rubric_text_snapshot(rule_items: List[schemas.RubricRuleItemCreate]) -> str:
    lines = ["结构化评分规则快照", "=" * 40]
    total = sum(item.score for item in rule_items)
    lines.append(f"规则项数: {len(rule_items)}, 规则总分: {total}")
    lines.append("")
    for i, item in enumerate(sorted(rule_items, key=lambda x: x.order_index), 1):
        lines.append(f"[{i}] 规则名称: {item.name}")
        lines.append(f"    分值: {item.score}")
        if item.match_condition:
            lines.append(f"    匹配条件: {item.match_condition}")
        if item.deduct_condition:
            lines.append(f"    扣分条件: {item.deduct_condition}")
        if item.description:
            lines.append(f"    说明: {item.description}")
        lines.append("")
    return "\n".join(lines)
