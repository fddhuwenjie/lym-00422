from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, Depends, HTTPException, status, UploadFile, File, Form
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
import io

from .database import engine, get_db, Base
from . import models, schemas, auth, utils, exporter

Base.metadata.create_all(bind=engine)

app = FastAPI(title="课程作业批改平台", version="1.0.0")


def init_default_users(db: Session):
    teacher = db.query(models.User).filter(models.User.username == "teacher1").first()
    if not teacher:
        hashed_pw = auth.get_password_hash("teacher123")
        db.add(models.User(username="teacher1", hashed_password=hashed_pw, role="teacher"))
    
    student1 = db.query(models.User).filter(models.User.username == "2024001").first()
    if not student1:
        hashed_pw = auth.get_password_hash("student123")
        db.add(models.User(username="2024001", hashed_password=hashed_pw, role="student"))
    
    student2 = db.query(models.User).filter(models.User.username == "2024002").first()
    if not student2:
        hashed_pw = auth.get_password_hash("student123")
        db.add(models.User(username="2024002", hashed_password=hashed_pw, role="student"))
    
    db.commit()


with next(get_db()) as db:
    init_default_users(db)


@app.post("/token", response_model=schemas.Token, tags=["认证"])
async def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    user = auth.authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token_expires = timedelta(minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = auth.create_access_token(
        data={"sub": user.username, "role": user.role},
        expires_delta=access_token_expires
    )
    return {"access_token": access_token, "token_type": "bearer"}


@app.post("/users/", response_model=schemas.UserResponse, tags=["用户管理"])
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(models.User).filter(models.User.username == user.username).first()
    if db_user:
        raise HTTPException(status_code=400, detail="用户名已被注册")
    if user.role not in ["teacher", "student", "admin"]:
        raise HTTPException(status_code=400, detail="角色必须是 teacher、student 或 admin")
    hashed_password = auth.get_password_hash(user.password)
    db_user = models.User(
        username=user.username,
        hashed_password=hashed_password,
        role=user.role
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@app.get("/users/me/", response_model=schemas.UserResponse, tags=["用户管理"])
async def read_users_me(current_user: models.User = Depends(auth.get_current_user)):
    return current_user


@app.post("/assignments/", response_model=schemas.AssignmentResponse, tags=["教师接口"])
def create_assignment(
    assignment: schemas.AssignmentCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    db_assignment = models.Assignment(
        title=assignment.title,
        description=assignment.description,
        deadline=assignment.deadline,
        creator_id=current_user.id
    )
    db.add(db_assignment)
    db.commit()
    db.refresh(db_assignment)
    return db_assignment


@app.get("/assignments/", response_model=List[schemas.AssignmentResponse], tags=["作业管理"])
def list_assignments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignments = db.query(models.Assignment).filter(
        models.Assignment.is_active == True
    ).offset(skip).limit(limit).all()
    return assignments


@app.get("/assignments/{assignment_id}", response_model=schemas.AssignmentResponse, tags=["作业管理"])
def get_assignment(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    return assignment


@app.post("/assignments/{assignment_id}/rubrics/", response_model=schemas.RubricResponse, tags=["教师接口"])
def upload_rubric(
    assignment_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    if not utils.validate_file_extension(file.filename, {".txt", ".md", ".pdf", ".docx", ".xlsx"}):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="非法文件格式。评分细则仅支持 .txt, .md, .pdf, .docx, .xlsx 格式"
        )
    
    content = file.file.read().decode("utf-8", errors="ignore")
    
    latest_rubric = db.query(models.Rubric).filter(
        models.Rubric.assignment_id == assignment_id
    ).order_by(models.Rubric.version.desc()).first()
    new_version = latest_rubric.version + 1 if latest_rubric else 1
    
    db_rubric = models.Rubric(
        assignment_id=assignment_id,
        version=new_version,
        content=content
    )
    db.add(db_rubric)
    db.commit()
    db.refresh(db_rubric)
    return db_rubric


@app.get("/assignments/{assignment_id}/rubrics/", response_model=List[schemas.RubricResponse], tags=["评分规则"])
def list_rubrics(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    rubrics = db.query(models.Rubric).filter(
        models.Rubric.assignment_id == assignment_id
    ).order_by(models.Rubric.version.desc()).all()
    return rubrics


@app.get("/rubrics/{rubric_id}", response_model=schemas.RubricWithRulesResponse, tags=["评分规则"])
def get_rubric_detail(
    rubric_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    rubric = db.query(models.Rubric).filter(models.Rubric.id == rubric_id).first()
    if not rubric:
        raise HTTPException(status_code=404, detail="评分规则不存在")
    resp = schemas.RubricWithRulesResponse.model_validate(rubric)
    resp.total_score = sum(float(item.score or 0.0) for item in rubric.rule_items)
    return resp


@app.post("/assignments/{assignment_id}/rubrics/structured", response_model=schemas.RubricWithRulesResponse, tags=["评分规则"])
def create_structured_rubric(
    assignment_id: int,
    rubric_data: schemas.BatchCreateRuleItems,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")

    for item in rubric_data.rule_items:
        if item.match_condition:
            utils.validate_condition_format(item.match_condition, f"规则 '{item.name}' 的匹配条件")
        if item.deduct_condition:
            utils.validate_condition_format(item.deduct_condition, f"规则 '{item.name}' 的扣分条件")

    names = [item.name for item in rubric_data.rule_items]
    if len(names) != len(set(names)):
        dup_names = list(set([n for n in names if names.count(n) > 1]))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"存在重复的规则名称: {', '.join(dup_names)}"
        )

    total = sum(item.score for item in rubric_data.rule_items)
    if total > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"所有规则项总分 ({total}) 不能超过 100 分"
        )

    latest_rubric = db.query(models.Rubric).filter(
        models.Rubric.assignment_id == assignment_id
    ).order_by(models.Rubric.version.desc()).first()
    new_version = latest_rubric.version + 1 if latest_rubric else 1

    content = utils.build_rubric_text_snapshot(rubric_data.rule_items)

    db_rubric = models.Rubric(
        assignment_id=assignment_id,
        version=new_version,
        content=content
    )
    db.add(db_rubric)
    db.flush()

    for idx, item in enumerate(rubric_data.rule_items):
        db_item = models.RubricRuleItem(
            rubric_id=db_rubric.id,
            name=item.name,
            score=item.score,
            match_condition=item.match_condition,
            deduct_condition=item.deduct_condition,
            description=item.description,
            order_index=item.order_index if item.order_index != 0 else idx
        )
        db.add(db_item)

    db.commit()
    db.refresh(db_rubric)

    resp = schemas.RubricWithRulesResponse.model_validate(db_rubric)
    resp.total_score = total
    return resp


@app.post("/rubrics/{rubric_id}/rule-items", response_model=schemas.RubricRuleItemResponse, tags=["评分规则"])
def add_rule_item(
    rubric_id: int,
    item_data: schemas.RubricRuleItemCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    rubric = db.query(models.Rubric).filter(models.Rubric.id == rubric_id).first()
    if not rubric:
        raise HTTPException(status_code=404, detail="评分规则不存在")

    existing = db.query(models.RubricRuleItem).filter(
        models.RubricRuleItem.rubric_id == rubric_id,
        models.RubricRuleItem.name == item_data.name
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"规则名称 '{item_data.name}' 已存在于当前评分规则中"
        )

    current_total = sum(float(i.score or 0.0) for i in rubric.rule_items)
    if current_total + item_data.score > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"新增后规则总分 ({current_total + item_data.score}) 将超过 100 分"
        )

    if item_data.match_condition:
        utils.validate_condition_format(item_data.match_condition, "匹配条件")
    if item_data.deduct_condition:
        utils.validate_condition_format(item_data.deduct_condition, "扣分条件")

    max_idx = max((i.order_index for i in rubric.rule_items), default=-1)
    db_item = models.RubricRuleItem(
        rubric_id=rubric_id,
        name=item_data.name,
        score=item_data.score,
        match_condition=item_data.match_condition,
        deduct_condition=item_data.deduct_condition,
        description=item_data.description,
        order_index=item_data.order_index if item_data.order_index != 0 else max_idx + 1
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item


@app.put("/rule-items/{item_id}", response_model=schemas.RubricRuleItemResponse, tags=["评分规则"])
def update_rule_item(
    item_id: int,
    item_data: schemas.RubricRuleItemUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    item = db.query(models.RubricRuleItem).filter(models.RubricRuleItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="规则项不存在")

    if item_data.name is not None:
        if not item_data.name.strip():
            raise HTTPException(status_code=400, detail="规则名称不能为空")
        dup = db.query(models.RubricRuleItem).filter(
            models.RubricRuleItem.rubric_id == item.rubric_id,
            models.RubricRuleItem.name == item_data.name.strip(),
            models.RubricRuleItem.id != item_id
        ).first()
        if dup:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"规则名称 '{item_data.name}' 已存在"
            )
        item.name = item_data.name.strip()

    if item_data.score is not None:
        if item_data.score < 0:
            raise HTTPException(status_code=400, detail="规则分值不能为负数")
        other_total = sum(float(i.score or 0.0) for i in item.rubric.rule_items if i.id != item_id)
        if other_total + item_data.score > 100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"修改后规则总分 ({other_total + item_data.score}) 将超过 100 分"
            )
        item.score = item_data.score

    if item_data.match_condition is not None:
        utils.validate_condition_format(item_data.match_condition, "匹配条件")
        item.match_condition = item_data.match_condition

    if item_data.deduct_condition is not None:
        utils.validate_condition_format(item_data.deduct_condition, "扣分条件")
        item.deduct_condition = item_data.deduct_condition

    if item_data.description is not None:
        item.description = item_data.description

    if item_data.order_index is not None:
        item.order_index = item_data.order_index

    db.commit()
    db.refresh(item)
    return item


@app.delete("/rule-items/{item_id}", tags=["评分规则"])
def delete_rule_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    item = db.query(models.RubricRuleItem).filter(models.RubricRuleItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="规则项不存在")
    db.delete(item)
    db.commit()
    return {"message": "规则项已删除"}


@app.post("/assignments/{assignment_id}/students/import", response_model=schemas.StudentImportResponse, tags=["教师接口"])
def import_students(
    assignment_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    students = utils.parse_student_list(file)
    
    existing_student_ids = {sa.student_id for sa in db.query(models.StudentAssignment).filter(
        models.StudentAssignment.assignment_id == assignment_id
    ).all()}
    
    success_count = 0
    failed_count = 0
    errors = []
    
    seen_ids = set()
    for student_id, student_name in students:
        if student_id in seen_ids:
            failed_count += 1
            errors.append(f"重复学号: {student_id} - {student_name} (文件内重复)")
            continue
        seen_ids.add(student_id)
        
        if student_id in existing_student_ids:
            failed_count += 1
            errors.append(f"重复学号: {student_id} - {student_name} (已存在于作业名单中)")
            continue
        
        db_student = models.StudentAssignment(
            assignment_id=assignment_id,
            student_id=student_id,
            student_name=student_name
        )
        db.add(db_student)
        success_count += 1
    
    db.commit()
    
    return schemas.StudentImportResponse(
        success_count=success_count,
        failed_count=failed_count,
        errors=errors
    )


@app.get("/assignments/{assignment_id}/students/", response_model=List[schemas.StudentAssignmentResponse], tags=["学生管理"])
def list_assignment_students(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    students = db.query(models.StudentAssignment).filter(
        models.StudentAssignment.assignment_id == assignment_id
    ).all()
    return students


@app.post("/assignments/{assignment_id}/submit", response_model=schemas.SubmissionResponse, tags=["学生接口"])
def submit_assignment(
    assignment_id: int,
    content: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["student"]))
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    enrolled = db.query(models.StudentAssignment).filter(
        models.StudentAssignment.assignment_id == assignment_id,
        models.StudentAssignment.student_id == current_user.username
    ).first()
    
    if not enrolled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="您不在该作业的学生名单中，无法提交"
        )
    
    if file and not utils.validate_file_extension(file.filename, utils.ALLOWED_EXTENSIONS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"非法文件格式。仅支持: {', '.join(utils.ALLOWED_EXTENSIONS)}"
        )
    
    is_late = datetime.utcnow() > assignment.deadline
    if is_late:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="提交时间已过截止日期，不允许提交"
        )
    
    if not content and not file:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请提供提交内容或附件"
        )
    
    existing_submission = db.query(models.Submission).filter(
        models.Submission.assignment_id == assignment_id,
        models.Submission.student_id == current_user.username
    ).order_by(models.Submission.version.desc()).first()
    
    new_version = existing_submission.version + 1 if existing_submission else 1
    
    attachment_path = None
    if file:
        attachment_path = utils.save_uploaded_file(file, "submissions", current_user.username, assignment_id)
    
    db_submission = models.Submission(
        assignment_id=assignment_id,
        student_id=current_user.username,
        student_name=enrolled.student_name,
        version=new_version,
        content=content,
        attachment_path=attachment_path,
        is_late=is_late
    )
    db.add(db_submission)
    db.commit()
    db.refresh(db_submission)
    
    return db_submission


@app.get("/assignments/{assignment_id}/submissions/", response_model=List[schemas.SubmissionResponse], tags=["提交管理"])
def list_submissions(
    assignment_id: int,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    query = db.query(models.Submission).filter(models.Submission.assignment_id == assignment_id)
    
    if current_user.role == "student":
        query = query.filter(models.Submission.student_id == current_user.username)
    elif student_id:
        query = query.filter(models.Submission.student_id == student_id)
    
    submissions = query.order_by(models.Submission.submitted_at.desc()).all()
    return submissions


@app.get("/submissions/{submission_id}", response_model=schemas.SubmissionResponse, tags=["提交管理"])
def get_submission(
    submission_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    submission = db.query(models.Submission).filter(models.Submission.id == submission_id).first()
    if not submission:
        raise HTTPException(status_code=404, detail="提交不存在")
    
    if current_user.role == "student" and submission.student_id != current_user.username:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="您无权查看他人的提交"
        )
    
    return submission


@app.post("/assignments/{assignment_id}/grading-batches/", response_model=schemas.GradingBatchResponse, tags=["教师接口"])
def create_grading_batch(
    assignment_id: int,
    batch_data: schemas.GradingBatchCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    rubric_id = batch_data.rubric_id
    if not rubric_id:
        latest_rubric = db.query(models.Rubric).filter(
            models.Rubric.assignment_id == assignment_id
        ).order_by(models.Rubric.version.desc()).first()
        if not latest_rubric:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请先上传评分细则"
            )
        rubric_id = latest_rubric.id
    else:
        rubric = db.query(models.Rubric).filter(
            models.Rubric.id == rubric_id,
            models.Rubric.assignment_id == assignment_id
        ).first()
        if not rubric:
            raise HTTPException(status_code=404, detail="评分规则不存在")
    
    db_batch = models.GradingBatch(
        assignment_id=assignment_id,
        rubric_id=rubric_id,
        name=batch_data.name,
        created_by=current_user.id
    )
    db.add(db_batch)
    db.commit()
    db.refresh(db_batch)
    
    return db_batch


@app.post("/grading-batches/{batch_id}/start", tags=["教师接口"])
def start_grading(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    batch = db.query(models.GradingBatch).filter(models.GradingBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="批改批次不存在")

    rubric = db.query(models.Rubric).filter(models.Rubric.id == batch.rubric_id).first()
    if not rubric:
        raise HTTPException(status_code=404, detail="评分规则不存在")

    rule_items = db.query(models.RubricRuleItem).filter(
        models.RubricRuleItem.rubric_id == rubric.id
    ).order_by(models.RubricRuleItem.order_index).all()

    all_submissions = db.query(models.Submission).filter(
        models.Submission.assignment_id == batch.assignment_id
    ).order_by(models.Submission.version.desc()).all()

    latest_submissions = {}
    for sub in all_submissions:
        if sub.student_id not in latest_submissions:
            latest_submissions[sub.student_id] = sub
    submissions = list(latest_submissions.values())

    graded_count = 0
    skipped_count = 0
    logs = []
    has_structured_rules = len(rule_items) > 0

    for submission in submissions:
        existing_grade = db.query(models.Grade).filter(
            models.Grade.batch_id == batch_id,
            models.Grade.submission_id == submission.id
        ).first()

        if existing_grade:
            skipped_count += 1
            logs.append({
                "student_id": submission.student_id,
                "student_name": submission.student_name,
                "action": "跳过",
                "details": "该提交已在此批次中批改过"
            })
            continue

        if has_structured_rules:
            auto_score, auto_feedback, rule_results = utils.auto_grade_by_rules(
                submission.content or "",
                rule_items
            )
        else:
            auto_score, auto_feedback = utils.auto_grade_submission(
                submission.content or "",
                rubric.content
            )
            rule_results = []

        final_score = utils.calculate_final_score(auto_score)
        combined_feedback = utils.combine_feedback(auto_feedback, "")

        db_grade = models.Grade(
            submission_id=submission.id,
            batch_id=batch_id,
            student_id=submission.student_id,
            auto_score=auto_score,
            manual_score=None,
            final_score=final_score,
            original_final_score=final_score,
            auto_feedback=auto_feedback,
            manual_feedback=None,
            combined_feedback=combined_feedback,
            graded_by=current_user.id,
            archive_status="not_archived",
            review_status="not_reviewed"
        )
        db.add(db_grade)
        db.flush()

        if has_structured_rules and rule_results:
            rule_item_map = {item.name: item.id for item in rule_items}
            for rr in rule_results:
                db_detail = models.GradeRuleDetail(
                    grade_id=db_grade.id,
                    rule_item_id=rule_item_map.get(rr.rule_name),
                    rule_name=rr.rule_name,
                    rule_score=rr.rule_score,
                    matched=rr.matched,
                    score_got=rr.score_got,
                    deducted=rr.deducted,
                    reason=rr.reason
                )
                db.add(db_detail)

        rule_summary = ", ".join([f"{rr.rule_name}:{rr.score_got:.0f}" for rr in rule_results]) if rule_results else ""
        detail_msg = f"自动评分: {auto_score}分"
        if rule_summary:
            detail_msg += f" ({rule_summary})"

        db_log = models.GradingLog(
            batch_id=batch_id,
            student_id=submission.student_id,
            student_name=submission.student_name,
            action="自动批改",
            details=detail_msg,
            created_by=current_user.id
        )
        db.add(db_log)

        graded_count += 1
        logs.append({
            "student_id": submission.student_id,
            "student_name": submission.student_name,
            "action": "自动批改完成",
            "details": detail_msg,
            "rule_details": [rr.model_dump() for rr in rule_results]
        })

    db.commit()

    return {
        "message": f"批量批改完成",
        "graded_count": graded_count,
        "skipped_count": skipped_count,
        "total_count": len(submissions),
        "used_structured_rules": has_structured_rules,
        "rules_version": rubric.version,
        "logs": logs
    }


@app.get("/grades/{grade_id}", response_model=schemas.GradeDetailResponse, tags=["成绩查询"])
def get_grade_detail(
    grade_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    grade = db.query(models.Grade).filter(models.Grade.id == grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="评分记录不存在")

    if current_user.role == "student" and grade.student_id != current_user.username:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="您无权查看他人的成绩"
        )

    return grade


@app.put("/grades/{grade_id}/manual", response_model=schemas.GradeResponse, tags=["教师接口"])
def update_manual_grade(
    grade_id: int,
    grade_data: schemas.ManualGradeUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    grade = db.query(models.Grade).filter(models.Grade.id == grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="评分记录不存在")

    if grade.archive_status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该成绩已归档，不允许修改。如需修改请先取消归档。"
        )
    
    if grade_data.manual_score < 0 or grade_data.manual_score > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="分数必须在 0-100 之间"
        )
    
    grade.manual_score = grade_data.manual_score
    grade.manual_feedback = grade_data.manual_feedback
    old_final = grade.final_score
    new_final = utils.calculate_final_score(grade.auto_score, grade_data.manual_score)
    grade.final_score = new_final
    if grade.original_final_score == 0.0 and old_final == grade.auto_score:
        grade.original_final_score = old_final
    grade.combined_feedback = utils.combine_feedback(grade.auto_feedback, grade_data.manual_feedback)
    grade.graded_at = datetime.utcnow()
    grade.graded_by = current_user.id
    
    if old_final != new_final:
        submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
        db_adj = models.ScoreAdjustment(
            grade_id=grade.id,
            appeal_id=None,
            rule_detail_id=None,
            rule_name="[整体人工批改调整]",
            original_score=old_final,
            adjusted_score=new_final,
            score_diff=new_final - old_final,
            original_final=old_final,
            adjusted_final=new_final,
            final_diff=new_final - old_final,
            reason=f"人工批改整体调整，评注: {grade_data.manual_feedback or '无'}",
            handled_by=current_user.id
        )
        db.add(db_adj)
    
    db_log = models.GradingLog(
        batch_id=grade.batch_id,
        student_id=grade.student_id,
        student_name=db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first().student_name,
        action="人工批改",
        details=f"人工评分: {grade_data.manual_score}分",
        created_by=current_user.id
    )
    db.add(db_log)
    
    db.commit()
    db.refresh(grade)
    
    return grade


@app.get("/grading-batches/{batch_id}/grades/", response_model=List[schemas.GradeResponse], tags=["成绩查询"])
def list_grades(
    batch_id: int,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    batch = db.query(models.GradingBatch).filter(models.GradingBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="批改批次不存在")
    
    query = db.query(models.Grade).filter(models.Grade.batch_id == batch_id)
    
    if current_user.role == "student":
        query = query.filter(models.Grade.student_id == current_user.username)
    elif student_id:
        query = query.filter(models.Grade.student_id == student_id)
    
    grades = query.all()
    return grades


@app.get("/grading-batches/{batch_id}/logs/", response_model=List[schemas.GradingLogResponse], tags=["批改日志"])
def list_grading_logs(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    batch = db.query(models.GradingBatch).filter(models.GradingBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="批改批次不存在")
    
    logs = db.query(models.GradingLog).filter(
        models.GradingLog.batch_id == batch_id
    ).order_by(models.GradingLog.created_at).all()
    
    return logs


@app.get("/assignments/{assignment_id}/grading-batches/", response_model=List[schemas.GradingBatchResponse], tags=["批改批次"])
def list_grading_batches(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    assignment = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    
    batches = db.query(models.GradingBatch).filter(
        models.GradingBatch.assignment_id == assignment_id
    ).order_by(models.GradingBatch.created_at.desc()).all()
    
    return batches


def _save_export_record(
    db: Session,
    export_type: str,
    assignment_id: int,
    batch_id: Optional[int],
    rubric_version: Optional[int],
    query_params: Dict[str, Any],
    generated_by: int,
    filename: str,
    record_count: int,
    note: Optional[str] = None
) -> models.ExportRecord:
    rec = models.ExportRecord(
        export_type=export_type,
        assignment_id=assignment_id,
        batch_id=batch_id,
        rubric_version=rubric_version,
        query_params=query_params,
        generated_by=generated_by,
        filename=filename,
        record_count=record_count,
        note=note
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


@app.get("/export/assignments/{assignment_id}/grades", tags=["导出功能"])
def export_grades(
    assignment_id: int,
    batch_id: Optional[int] = None,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    qp = {"batch_id": batch_id, "student_id": student_id}
    excel_data, record_count, meta_info = exporter.export_grades_to_excel(db, assignment_id, batch_id, query_params=qp)

    from urllib.parse import quote
    filename = f"成绩表_{meta_info['batch_name']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    _save_export_record(
        db=db,
        export_type="grades",
        assignment_id=assignment_id,
        batch_id=meta_info.get("batch_id"),
        rubric_version=meta_info.get("rubric_version"),
        query_params=qp,
        generated_by=current_user.id,
        filename=filename,
        record_count=record_count,
        note=f"作业: {meta_info['assignment_title']}, 批次: {meta_info['batch_name']}"
    )

    return StreamingResponse(
        io.BytesIO(excel_data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        }
    )


@app.get("/export/assignments/{assignment_id}/missing", tags=["导出功能"])
def export_missing_students(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    qp: Dict[str, Any] = {}
    excel_data, record_count, meta_info = exporter.export_missing_to_excel(db, assignment_id, query_params=qp)

    from urllib.parse import quote
    filename = f"缺交名单_作业{assignment_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    _save_export_record(
        db=db,
        export_type="missing",
        assignment_id=assignment_id,
        batch_id=None,
        rubric_version=None,
        query_params=qp,
        generated_by=current_user.id,
        filename=filename,
        record_count=record_count,
        note=f"作业: {meta_info['assignment_title']}"
    )

    return StreamingResponse(
        io.BytesIO(excel_data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        }
    )


@app.get("/export/assignments/{assignment_id}/logs", tags=["导出功能"])
def export_grading_logs(
    assignment_id: int,
    batch_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    qp = {"batch_id": batch_id}
    excel_data, record_count, meta_info = exporter.export_grading_logs_to_excel(db, assignment_id, batch_id, query_params=qp)

    from urllib.parse import quote
    filename = f"批改日志_作业{assignment_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    _save_export_record(
        db=db,
        export_type="logs",
        assignment_id=assignment_id,
        batch_id=meta_info.get("batch_id"),
        rubric_version=meta_info.get("rubric_version"),
        query_params=qp,
        generated_by=current_user.id,
        filename=filename,
        record_count=record_count,
        note=f"作业: {meta_info['assignment_title']}"
    )

    return StreamingResponse(
        io.BytesIO(excel_data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        }
    )


@app.get("/export-records/", response_model=List[schemas.ExportRecordResponse], tags=["导出记录"])
def list_export_records(
    assignment_id: Optional[int] = None,
    export_type: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    query = db.query(models.ExportRecord)
    if assignment_id:
        query = query.filter(models.ExportRecord.assignment_id == assignment_id)
    if export_type:
        query = query.filter(models.ExportRecord.export_type == export_type)
    records = query.order_by(models.ExportRecord.generated_at.desc()).offset(skip).limit(limit).all()
    return records


@app.get("/export-records/{record_id}", response_model=schemas.ExportRecordResponse, tags=["导出记录"])
def get_export_record(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    rec = db.query(models.ExportRecord).filter(models.ExportRecord.id == record_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="导出记录不存在")
    return rec


@app.post("/appeals/", response_model=schemas.AppealResponse, tags=["申诉与复核"])
def create_appeal(
    appeal_data: schemas.AppealCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["student"]))
):
    grade = db.query(models.Grade).filter(models.Grade.id == appeal_data.grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="成绩记录不存在")

    if grade.student_id != current_user.username:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权限：只能对自己的成绩提交申诉"
        )

    rule_detail = db.query(models.GradeRuleDetail).filter(
        models.GradeRuleDetail.id == appeal_data.rule_detail_id,
        models.GradeRuleDetail.grade_id == appeal_data.grade_id
    ).first()
    if not rule_detail:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"无效规则项：规则明细 ID {appeal_data.rule_detail_id} 不存在或不属于该成绩"
        )

    existing_pending = db.query(models.Appeal).filter(
        models.Appeal.grade_id == appeal_data.grade_id,
        models.Appeal.rule_detail_id == appeal_data.rule_detail_id,
        models.Appeal.status.in_(["pending", "accepted"])
    ).first()
    if existing_pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"重复申诉：该规则项（{rule_detail.rule_name}）已有待处理或已通过的申诉，请等待处理完毕后再提交新申诉"
        )

    db_appeal = models.Appeal(
        grade_id=appeal_data.grade_id,
        rule_detail_id=appeal_data.rule_detail_id,
        rule_item_id=rule_detail.rule_item_id,
        rule_name=rule_detail.rule_name,
        current_score=rule_detail.score_got,
        rule_max_score=rule_detail.rule_score,
        appeal_reason=appeal_data.appeal_reason,
        supplementary_material=appeal_data.supplementary_material,
        student_id=current_user.username,
        status="pending"
    )
    db.add(db_appeal)
    db.commit()
    db.refresh(db_appeal)
    return db_appeal


@app.get("/appeals/", response_model=List[schemas.AppealResponse], tags=["申诉与复核"])
def list_appeals(
    grade_id: Optional[int] = None,
    student_id: Optional[str] = None,
    status: Optional[str] = None,
    rule_name: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    query = db.query(models.Appeal)
    if current_user.role == "student":
        query = query.filter(models.Appeal.student_id == current_user.username)
    elif student_id:
        query = query.filter(models.Appeal.student_id == student_id)
    if grade_id:
        query = query.filter(models.Appeal.grade_id == grade_id)
    if status:
        query = query.filter(models.Appeal.status == status)
    if rule_name:
        query = query.filter(models.Appeal.rule_name.like(f"%{rule_name}%"))
    appeals = query.order_by(models.Appeal.created_at.desc()).offset(skip).limit(limit).all()
    return appeals


@app.get("/appeals/{appeal_id}", response_model=schemas.AppealResponse, tags=["申诉与复核"])
def get_appeal_detail(
    appeal_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    appeal = db.query(models.Appeal).filter(models.Appeal.id == appeal_id).first()
    if not appeal:
        raise HTTPException(status_code=404, detail="申诉记录不存在")
    if current_user.role == "student" and appeal.student_id != current_user.username:
        raise HTTPException(status_code=403, detail="无权限查看他人申诉")
    return appeal


@app.put("/appeals/{appeal_id}/handle", response_model=schemas.AppealResponse, tags=["申诉与复核"])
def handle_appeal(
    appeal_id: int,
    handle_data: schemas.AppealHandle,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    appeal = db.query(models.Appeal).filter(models.Appeal.id == appeal_id).first()
    if not appeal:
        raise HTTPException(status_code=404, detail="申诉记录不存在")
    if appeal.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"申诉已处于 {appeal.status} 状态，不能重复处理"
        )

    grade = db.query(models.Grade).filter(models.Grade.id == appeal.grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="关联成绩不存在")

    if grade.archive_status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该成绩已归档，不允许通过申诉进行修改。如需修改请先取消归档。"
        )

    rule_detail = db.query(models.GradeRuleDetail).filter(
        models.GradeRuleDetail.id == appeal.rule_detail_id
    ).first()
    if not rule_detail:
        raise HTTPException(status_code=400, detail="关联规则明细不存在（无效规则项）")

    old_final = grade.final_score
    old_rule_score = rule_detail.score_got
    manual_was_set = (grade.manual_score is not None)

    if handle_data.action == "adjust":
        if handle_data.adjust_score_to is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="调整得分时必须提供 adjust_score_to 参数"
            )
        if handle_data.adjust_score_to < 0 or handle_data.adjust_score_to > appeal.rule_max_score:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"调整分数必须在 0 ~ {appeal.rule_max_score} 之间（该规则项满分）"
            )

        rule_detail.score_got = handle_data.adjust_score_to
        appeal.status = "adjusted"
        appeal.adjust_score_to = handle_data.adjust_score_to

        rule_total = sum(rd.score_got for rd in grade.rule_details)
        rule_total = max(0.0, min(100.0, rule_total))
        grade.manual_score = None
        new_final = rule_total
        grade.auto_score = rule_total
        grade.final_score = new_final

        db_adj = models.ScoreAdjustment(
            grade_id=grade.id,
            appeal_id=appeal.id,
            rule_detail_id=rule_detail.id,
            rule_name=rule_detail.rule_name,
            original_score=old_rule_score,
            adjusted_score=handle_data.adjust_score_to,
            score_diff=handle_data.adjust_score_to - old_rule_score,
            original_final=old_final,
            adjusted_final=new_final,
            final_diff=new_final - old_final,
            reason=f"申诉调整：{handle_data.handle_opinion}",
            handled_by=current_user.id
        )
        db.add(db_adj)

        grade.graded_at = datetime.utcnow()
        grade.graded_by = current_user.id

    elif handle_data.action == "accept":
        appeal.status = "accepted"
        appeal.adjust_score_to = appeal.rule_max_score
        if old_rule_score < appeal.rule_max_score:
            rule_detail.score_got = appeal.rule_max_score
            rule_total = sum(rd.score_got for rd in grade.rule_details)
            rule_total = max(0.0, min(100.0, rule_total))
            grade.manual_score = None
            new_final = rule_total
            grade.auto_score = rule_total
            grade.final_score = new_final

            db_adj = models.ScoreAdjustment(
                grade_id=grade.id,
                appeal_id=appeal.id,
                rule_detail_id=rule_detail.id,
                rule_name=rule_detail.rule_name,
                original_score=old_rule_score,
                adjusted_score=appeal.rule_max_score,
                score_diff=appeal.rule_max_score - old_rule_score,
                original_final=old_final,
                adjusted_final=new_final,
                final_diff=new_final - old_final,
                reason=f"申诉受理（满分）：{handle_data.handle_opinion}",
                handled_by=current_user.id
            )
            db.add(db_adj)
            grade.graded_at = datetime.utcnow()
            grade.graded_by = current_user.id
        else:
            new_final = old_final

    elif handle_data.action == "reject":
        appeal.status = "rejected"
        new_final = old_final

    appeal.handled_at = datetime.utcnow()
    appeal.handled_by = current_user.id
    appeal.handle_opinion = handle_data.handle_opinion

    submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
    db_log = models.GradingLog(
        batch_id=grade.batch_id,
        student_id=grade.student_id,
        student_name=submission.student_name if submission else "",
        action=f"申诉{appeal.status}",
        details=f"规则项：{appeal.rule_name}，处理意见：{handle_data.handle_opinion}",
        created_by=current_user.id
    )
    db.add(db_log)

    db.commit()
    db.refresh(appeal)
    return appeal


@app.post("/reviews/", response_model=schemas.ReviewResponse, tags=["申诉与复核"])
def create_review(
    review_data: schemas.ReviewCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    grade = db.query(models.Grade).filter(models.Grade.id == review_data.grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="成绩记录不存在")

    if grade.graded_by == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="复核人必须与原批改人不同，不能复核您自己批改的成绩（抽检独立性要求）"
        )

    existing_review = db.query(models.Review).filter(
        models.Review.grade_id == review_data.grade_id,
        models.Review.reviewer_id == current_user.id
    ).first()
    if existing_review:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"重复复核：您已对该成绩进行过复核（复核ID: {existing_review.id}，结果: {existing_review.result}）"
        )

    db_review = models.Review(
        grade_id=review_data.grade_id,
        reviewer_id=current_user.id,
        original_grader_id=grade.graded_by,
        result=review_data.result,
        comment=review_data.comment,
        dispute_resolved=(review_data.result != "disputed")
    )
    db.add(db_review)
    db.flush()

    if review_data.result == "passed":
        if grade.review_status not in ("disputed", "needs_correction"):
            grade.review_status = "passed"
    elif review_data.result == "needs_correction":
        grade.review_status = "needs_correction"
    elif review_data.result == "disputed":
        grade.review_status = "disputed"

    submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
    result_text = {"passed": "通过", "needs_correction": "需修正", "disputed": "存在争议"}
    db_log = models.GradingLog(
        batch_id=grade.batch_id,
        student_id=grade.student_id,
        student_name=submission.student_name if submission else "",
        action=f"二次复核（抽检）",
        details=f"复核结果：{result_text.get(review_data.result, review_data.result)}，评注：{review_data.comment or '无'}",
        created_by=current_user.id
    )
    db.add(db_log)

    db.commit()
    db.refresh(db_review)
    return db_review


@app.get("/reviews/", response_model=List[schemas.ReviewResponse], tags=["申诉与复核"])
def list_reviews(
    grade_id: Optional[int] = None,
    reviewer_id: Optional[int] = None,
    result: Optional[str] = None,
    dispute_resolved: Optional[bool] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    query = db.query(models.Review)
    if grade_id:
        query = query.filter(models.Review.grade_id == grade_id)
    if reviewer_id:
        query = query.filter(models.Review.reviewer_id == reviewer_id)
    if result:
        query = query.filter(models.Review.result == result)
    if dispute_resolved is not None:
        query = query.filter(models.Review.dispute_resolved == dispute_resolved)
    reviews = query.order_by(models.Review.created_at.desc()).offset(skip).limit(limit).all()
    return reviews


@app.put("/reviews/{review_id}/resolve", response_model=schemas.ReviewResponse, tags=["申诉与复核"])
def resolve_review_dispute(
    review_id: int,
    resolve_data: schemas.ReviewResolve,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    review = db.query(models.Review).filter(models.Review.id == review_id).first()
    if not review:
        raise HTTPException(status_code=404, detail="复核记录不存在")
    if review.result != "disputed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该复核结果不是争议状态，无需解决"
        )
    if review.dispute_resolved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该争议已解决，无需重复处理"
        )

    review.dispute_resolved = True
    review.resolved_at = datetime.utcnow()
    review.resolved_by = current_user.id
    review.resolve_note = resolve_data.resolve_note

    grade = db.query(models.Grade).filter(models.Grade.id == review.grade_id).first()
    if grade:
        other_disputed = db.query(models.Review).filter(
            models.Review.grade_id == grade.id,
            models.Review.result == "disputed",
            models.Review.dispute_resolved == False,
            models.Review.id != review.id
        ).count()
        if other_disputed == 0:
            if grade.review_status == "disputed":
                grade.review_status = "passed"

    db.commit()
    db.refresh(review)
    return review


@app.post("/grades/{grade_id}/archive", response_model=schemas.GradeFullDetailResponse, tags=["申诉与复核"])
def archive_grade(
    grade_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    grade = db.query(models.Grade).filter(models.Grade.id == grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="成绩记录不存在")
    if grade.archive_status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该成绩已经归档，无需重复操作"
        )

    pending_appeals = db.query(models.Appeal).filter(
        models.Appeal.grade_id == grade_id,
        models.Appeal.status == "pending"
    ).count()
    if pending_appeals > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"归档被拒绝：该成绩仍有 {pending_appeals} 条待处理申诉，申诉全部处理完毕后方可归档"
        )

    disputed_reviews = db.query(models.Review).filter(
        models.Review.grade_id == grade_id,
        models.Review.result == "disputed",
        models.Review.dispute_resolved == False
    ).count()
    if disputed_reviews > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"归档被拒绝：该成绩存在 {disputed_reviews} 项未解决的复核争议，请先解决所有争议后再归档"
        )

    grade.archive_status = "archived"
    grade.archived_at = datetime.utcnow()
    grade.archived_by = current_user.id

    submission = db.query(models.Submission).filter(models.Submission.id == grade.submission_id).first()
    db_log = models.GradingLog(
        batch_id=grade.batch_id,
        student_id=grade.student_id,
        student_name=submission.student_name if submission else "",
        action="成绩归档",
        details=f"最终成绩：{grade.final_score}分",
        created_by=current_user.id
    )
    db.add(db_log)

    db.commit()
    db.refresh(grade)
    return grade


@app.post("/grades/{grade_id}/unarchive", response_model=schemas.GradeFullDetailResponse, tags=["申诉与复核"])
def unarchive_grade(
    grade_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    grade = db.query(models.Grade).filter(models.Grade.id == grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="成绩记录不存在")
    if grade.archive_status != "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该成绩未归档，无需取消归档"
        )
    grade.archive_status = "not_archived"
    grade.archived_at = None
    grade.archived_by = None

    db.commit()
    db.refresh(grade)
    return grade


@app.get("/grades/full-detail/{grade_id}", response_model=schemas.GradeFullDetailResponse, tags=["成绩查询"])
def get_grade_full_detail(
    grade_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    grade = db.query(models.Grade).filter(models.Grade.id == grade_id).first()
    if not grade:
        raise HTTPException(status_code=404, detail="评分记录不存在")
    if current_user.role == "student" and grade.student_id != current_user.username:
        raise HTTPException(status_code=403, detail="您无权查看他人的成绩")
    return grade


@app.get("/grades/filter/", response_model=List[schemas.GradeFullDetailResponse], tags=["成绩查询"])
def filter_grades(
    batch_id: Optional[int] = None,
    student_id: Optional[str] = None,
    rule_name: Optional[str] = None,
    appeal_status: Optional[str] = None,
    review_status: Optional[str] = None,
    archive_status: Optional[str] = None,
    min_final: Optional[float] = None,
    max_final: Optional[float] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    query = db.query(models.Grade)

    if current_user.role == "student":
        query = query.filter(models.Grade.student_id == current_user.username)
    elif student_id:
        query = query.filter(models.Grade.student_id == student_id)

    if batch_id:
        query = query.filter(models.Grade.batch_id == batch_id)
    if review_status:
        query = query.filter(models.Grade.review_status == review_status)
    if archive_status:
        query = query.filter(models.Grade.archive_status == archive_status)
    if min_final is not None:
        query = query.filter(models.Grade.final_score >= min_final)
    if max_final is not None:
        query = query.filter(models.Grade.final_score <= max_final)

    grades = query.order_by(models.Grade.graded_at.desc()).offset(skip).limit(limit).all()
    result = []
    for g in grades:
        match_rule = True
        if rule_name:
            match_rule = any(rule_name in rd.rule_name for rd in g.rule_details)
        match_appeal = True
        if appeal_status:
            if appeal_status == "none":
                match_appeal = len(g.appeals) == 0
            else:
                match_appeal = any(a.status == appeal_status for a in g.appeals)
        if match_rule and match_appeal:
            result.append(g)
    return result


@app.get("/adjustments/", response_model=List[schemas.ScoreAdjustmentResponse], tags=["申诉与复核"])
def list_adjustments(
    grade_id: Optional[int] = None,
    appeal_id: Optional[int] = None,
    rule_name: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    query = db.query(models.ScoreAdjustment)
    if grade_id:
        query = query.filter(models.ScoreAdjustment.grade_id == grade_id)
    if appeal_id:
        query = query.filter(models.ScoreAdjustment.appeal_id == appeal_id)
    if rule_name:
        query = query.filter(models.ScoreAdjustment.rule_name.like(f"%{rule_name}%"))
    adjustments = query.order_by(models.ScoreAdjustment.created_at.desc()).offset(skip).limit(limit).all()
    return adjustments


@app.get("/export/assignments/{assignment_id}/quality-inspection", tags=["导出功能"])
def export_quality_inspection(
    assignment_id: int,
    batch_id: Optional[int] = None,
    student_id: Optional[str] = None,
    appeal_status: Optional[str] = None,
    review_status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_role(["teacher"]))
):
    qp = {
        "batch_id": batch_id,
        "student_id": student_id,
        "appeal_status": appeal_status,
        "review_status": review_status
    }
    excel_data, record_count, meta_info = exporter.export_quality_inspection_to_excel(
        db, assignment_id, batch_id=batch_id, student_id=student_id,
        appeal_status=appeal_status, review_status=review_status, query_params=qp
    )
    from urllib.parse import quote
    filename = f"质检报告_作业{assignment_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    _save_export_record(
        db=db,
        export_type="quality_inspection",
        assignment_id=assignment_id,
        batch_id=meta_info.get("batch_id"),
        rubric_version=meta_info.get("rubric_version"),
        query_params=qp,
        generated_by=current_user.id,
        filename=filename,
        record_count=record_count,
        note=f"作业: {meta_info['assignment_title']}, 质检导出"
    )

    return StreamingResponse(
        io.BytesIO(excel_data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        }
    )


@app.get("/", tags=["根路径"])
async def root():
    return {
        "message": "课程作业批改平台 API",
        "version": "1.1.0",
        "docs": "/docs",
        "default_accounts": {
            "teacher": {"username": "teacher1", "password": "teacher123"},
            "students": [
                {"username": "2024001", "password": "student123"},
                {"username": "2024002", "password": "student123"}
            ]
        },
        "new_features": [
            "复核申诉与批改质检",
            "学生针对规则项提交申诉",
            "教师受理/驳回/调整得分+自动重算",
            "二次复核抽检（通过/需修正/争议）",
            "成绩归档控制（争议未解决不能归档）",
            "多维度筛选与质检导出"
        ]
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail}
    )
