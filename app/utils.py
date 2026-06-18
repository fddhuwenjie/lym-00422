import os
import shutil
from datetime import datetime
from typing import List, Tuple
from fastapi import HTTPException, status, UploadFile
import pandas as pd
import io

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
