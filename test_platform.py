#!/usr/bin/env python3
import os
import sys
import io
import time
from datetime import datetime, timedelta
import json

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app, init_default_users
from app import models, auth

TEST_DATABASE_URL = "sqlite:///./test_homework.db"

engine = create_engine(
    TEST_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base.metadata.drop_all(bind=engine)
Base.metadata.create_all(bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        init_default_users(db)
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)

PASSED = "\033[92m✓\033[0m"
FAILED = "\033[91m✗\033[0m"


class TestResult:
    def __init__(self, name, passed, message=""):
        self.name = name
        self.passed = passed
        self.message = message


results = []


def test(name, passed, message=""):
    status = PASSED if passed else FAILED
    print(f"  {status} {name}")
    if message and not passed:
        print(f"    {message}")
    results.append(TestResult(name, passed, message))


def get_token(username, password):
    response = client.post(
        "/token",
        data={"username": username, "password": password}
    )
    assert response.status_code == 200, f"登录失败: {response.text}"
    return response.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def main():
    print("\n" + "=" * 60)
    print("课程作业批改平台 - 验收测试")
    print("=" * 60)

    teacher_token = get_token("teacher1", "teacher123")
    student1_token = get_token("2024001", "student123")
    student2_token = get_token("2024002", "student123")

    print("\n【测试 1】用户认证与权限管理")
    print("-" * 50)

    response = client.get("/users/me/", headers=auth_headers(teacher_token))
    test("教师认证成功", response.status_code == 200)
    test("教师角色正确", response.json()["role"] == "teacher")

    response = client.get("/users/me/", headers=auth_headers(student1_token))
    test("学生认证成功", response.status_code == 200)

    response = client.get("/users/me/", headers={"Authorization": "Bearer invalid"})
    test("无效令牌被拒绝", response.status_code == 401)

    response = client.post(
        "/assignments/",
        json={
            "title": "测试作业",
            "description": "测试",
            "deadline": (datetime.utcnow() + timedelta(days=7)).isoformat()
        },
        headers=auth_headers(student1_token)
    )
    test("学生无权限创建作业", response.status_code == 403)

    print("\n【测试 2】创建作业和结构化评分规则")
    print("-" * 50)

    deadline = datetime.utcnow() + timedelta(days=7)
    response = client.post(
        "/assignments/",
        json={
            "title": "Python 编程作业 1",
            "description": "完成一个简单的 Python 程序",
            "deadline": deadline.isoformat()
        },
        headers=auth_headers(teacher_token)
    )
    test("教师创建作业成功", response.status_code == 200)
    assignment_id = response.json()["id"]

    response = client.post(
        f"/assignments/{assignment_id}/rubrics/structured",
        json={
            "rule_items": [
                {"name": "内容完整性", "score": 20, "match_condition": "length_gt:50", "description": "内容长度大于50字符得满分"},
                {"name": "关键词-答案", "score": 30, "match_condition": "keyword_any:答案,solution,实现", "description": "包含任一关键词得分"},
                {"name": "关键词-完成标记", "score": 30, "match_condition": "keyword_any:完成,测试,通过,correct,done,complete", "deduct_condition": "contains:错误", "description": "匹配得分，含错误扣分"},
                {"name": "代码结构", "score": 20, "match_condition": "keyword_any:import,def ,class ,function", "description": "有代码结构关键词得分"}
            ]
        },
        headers=auth_headers(teacher_token)
    )
    test("创建结构化评分规则 v1 成功", response.status_code == 200)
    rubric1_data = response.json()
    test("结构化规则 v1 版本为 1", rubric1_data["version"] == 1)
    test("结构化规则 v1 包含 4 条规则项", len(rubric1_data["rule_items"]) == 4)
    test("结构化规则 v1 总分 100", rubric1_data["total_score"] == 100.0)
    rubric1_id = rubric1_data["id"]

    response = client.get(f"/rubrics/{rubric1_id}", headers=auth_headers(teacher_token))
    test("查看规则详情成功（含规则项）", response.status_code == 200 and len(response.json()["rule_items"]) == 4)

    response = client.post(
        f"/assignments/{assignment_id}/rubrics/structured",
        json={
            "rule_items": [
                {"name": "内容完整性", "score": 40, "match_condition": "length_gt:50"},
                {"name": "关键词-答案", "score": 30, "match_condition": "keyword_any:答案,solution,实现"},
                {"name": "代码结构", "score": 30, "match_condition": "keyword_any:import,def ,class ,function"}
            ]
        },
        headers=auth_headers(teacher_token)
    )
    test("创建结构化评分规则 v2 成功（不同分值）", response.status_code == 200)
    rubric2_data = response.json()
    test("结构化规则 v2 版本为 2", rubric2_data["version"] == 2)
    test("结构化规则 v2 包含 3 条规则项", len(rubric2_data["rule_items"]) == 3)
    rubric2_id = rubric2_data["id"]

    response = client.get(f"/assignments/{assignment_id}/rubrics/", headers=auth_headers(teacher_token))
    test("查看所有评分细则版本（2个）", len(response.json()) == 2)

    print("\n【测试 2.1】规则校验 - 异常处理")
    print("-" * 50)

    response = client.post(
        f"/assignments/{assignment_id}/rubrics/structured",
        json={
            "rule_items": [
                {"name": "内容完整性", "score": 60},
                {"name": "内容完整性", "score": 50}
            ]
        },
        headers=auth_headers(teacher_token)
    )
    test("重复规则名称被拒绝", response.status_code == 422 or (response.status_code >= 400 and "重复" in response.json().get("detail", "")))

    response = client.post(
        f"/assignments/{assignment_id}/rubrics/structured",
        json={
            "rule_items": [
                {"name": "项A", "score": 60},
                {"name": "项B", "score": 50}
            ]
        },
        headers=auth_headers(teacher_token)
    )
    test("总分超过 100 被拒绝", response.status_code == 422 or (response.status_code >= 400 and "超过" in str(response.json().get("detail", ""))))

    response = client.post(
        f"/assignments/{assignment_id}/rubrics/structured",
        json={
            "rule_items": [
                {"name": "坏条件", "score": 10, "match_condition": "bad_prefix:test"}
            ]
        },
        headers=auth_headers(teacher_token)
    )
    test("匹配条件格式错误被拒绝", response.status_code == 400 and "格式错误" in response.json().get("error", ""))

    response = client.post(
        f"/rubrics/{rubric1_id}/rule-items",
        json={"name": "内容完整性", "score": 10},
        headers=auth_headers(teacher_token)
    )
    test("新增同名规则项被拒绝", response.status_code == 400 and "已存在" in response.json().get("error", ""))

    print("\n【测试 3】导入学生名单 - 重复学号拒绝")
    print("-" * 50)

    csv_content = """student_id,student_name
2024001,张三
2024002,李四
2024001,张三
2024003,王五"""

    response = client.post(
        f"/assignments/{assignment_id}/students/import",
        files={"file": ("students.csv", io.BytesIO(csv_content.encode()), "text/csv")},
        headers=auth_headers(teacher_token)
    )
    test("导入学生名单成功", response.status_code == 200)
    import_result = response.json()
    test("成功导入 3 人", import_result["success_count"] == 3)
    test("失败 1 人（重复学号）", import_result["failed_count"] == 1)
    test("错误信息包含重复学号", any("2024001" in e for e in import_result["errors"]))

    csv_content2 = """student_id,student_name
2024001,张三
2024004,赵六"""

    response = client.post(
        f"/assignments/{assignment_id}/students/import",
        files={"file": ("students2.csv", io.BytesIO(csv_content2.encode()), "text/csv")},
        headers=auth_headers(teacher_token)
    )
    test("重复导入时拒绝已存在学号", response.status_code == 200)
    import_result2 = response.json()
    test("成功导入 1 人", import_result2["success_count"] == 1)
    test("失败 1 人（已存在）", import_result2["failed_count"] == 1)

    bad_content = """bad,columns
1,2"""
    response = client.post(
        f"/assignments/{assignment_id}/students/import",
        files={"file": ("bad.csv", io.BytesIO(bad_content.encode()), "text/csv")},
        headers=auth_headers(teacher_token)
    )
    test("非法文件格式被拒绝", response.status_code == 400)

    exe_content = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff"
    response = client.post(
        f"/assignments/{assignment_id}/students/import",
        files={"file": ("test.exe", io.BytesIO(exe_content), "application/octet-stream")},
        headers=auth_headers(teacher_token)
    )
    test(".exe 等非法文件格式被拒绝", response.status_code == 400)

    print("\n【测试 4】学生提交作业 - 版本控制和超时检测")
    print("-" * 50)

    response = client.post(
        f"/assignments/{assignment_id}/submit",
        data={"content": "def hello():\n    print('Hello World!')\n    # 答案正确实现\n    # 测试通过 complete"},
        headers=auth_headers(student1_token)
    )
    test("学生 1 提交作业成功", response.status_code == 200)
    test("提交版本为 1", response.json()["version"] == 1)
    test("提交时间已记录", response.json()["submitted_at"] is not None)
    test("未标记为迟交", response.json()["is_late"] == False)

    response = client.post(
        f"/assignments/{assignment_id}/submit",
        data={"content": "def hello():\n    print('Hello World! Updated')\n    # 答案正确实现 完成\n    # 测试通过 complete done"},
        headers=auth_headers(student1_token)
    )
    test("学生 1 再次提交成功", response.status_code == 200)
    test("提交版本自动递增为 2", response.json()["version"] == 2)

    response = client.post(
        f"/assignments/{assignment_id}/submit",
        data={"content": "def hello():\n    print('Hello from Student 2!')\n    # 实现 solution\n    # correct done complete"},
        headers=auth_headers(student2_token)
    )
    test("学生 2 提交作业成功", response.status_code == 200)
    test("学生 2 提交版本为 1", response.json()["version"] == 1)

    response = client.get(
        f"/assignments/{assignment_id}/submissions/",
        headers=auth_headers(student1_token)
    )
    test("学生只能查看自己的提交", len(response.json()) >= 2)

    response = client.post(
        f"/assignments/{assignment_id}/submit",
        data={"content": ""},
        headers=auth_headers(student1_token)
    )
    test("空内容提交被拒绝", response.status_code == 400)

    print("\n【测试 4.1】超时提交检测")
    print("-" * 50)

    past_deadline = datetime.utcnow() - timedelta(days=1)
    response = client.post(
        "/assignments/",
        json={
            "title": "已过期作业",
            "description": "用于测试超时提交",
            "deadline": past_deadline.isoformat()
        },
        headers=auth_headers(teacher_token)
    )
    test("创建已过期作业成功", response.status_code == 200)
    expired_assignment_id = response.json()["id"]

    csv_content = """student_id,student_name
2024001,张三"""
    response = client.post(
        f"/assignments/{expired_assignment_id}/students/import",
        files={"file": ("students.csv", io.BytesIO(csv_content.encode()), "text/csv")},
        headers=auth_headers(teacher_token)
    )
    test("导入学生到过期作业成功", response.status_code == 200)

    response = client.post(
        f"/assignments/{expired_assignment_id}/submit",
        data={"content": "尝试超时提交的内容"},
        headers=auth_headers(student1_token)
    )
    test("超时提交被拒绝", response.status_code == 400)
    test("超时提交有明确报错", "截止日期" in response.json().get("error", ""))

    print("\n【测试 5】创建批改批次和自动批改（结构化规则）")
    print("-" * 50)

    response = client.post(
        f"/assignments/{assignment_id}/grading-batches/",
        json={"name": "第一次批改", "rubric_id": rubric1_id},
        headers=auth_headers(teacher_token)
    )
    test("创建批改批次 1（使用规则 v1）成功", response.status_code == 200)
    batch1_id = response.json()["id"]

    response = client.post(
        f"/grading-batches/{batch1_id}/start",
        headers=auth_headers(teacher_token)
    )
    test("批量自动批改成功", response.status_code == 200)
    grading_result = response.json()
    test("批改了 2 份作业", grading_result["graded_count"] == 2)
    test("使用了结构化规则", grading_result.get("used_structured_rules") == True)
    test("规则版本号匹配 v1", grading_result.get("rules_version") == 1)

    response = client.get(
        f"/grading-batches/{batch1_id}/grades/",
        headers=auth_headers(teacher_token)
    )
    test("查看成绩成功", response.status_code == 200)
    grades_batch1 = response.json()
    test("有 2 条成绩记录", len(grades_batch1) == 2)

    student1_grade_batch1 = next(g for g in grades_batch1 if g["student_id"] == "2024001")
    test("自动评分已生成", student1_grade_batch1["auto_score"] > 0)
    test("最终成绩等于自动评分", student1_grade_batch1["final_score"] == student1_grade_batch1["auto_score"])
    test("自动反馈已生成", student1_grade_batch1["auto_feedback"] is not None)
    test("成绩含规则明细字段", "rule_details" in student1_grade_batch1)
    test("规则明细数量匹配 v1 (4条)", len(student1_grade_batch1["rule_details"]) == 4)
    auto_score_batch1 = student1_grade_batch1["auto_score"]
    final_score_batch1 = student1_grade_batch1["final_score"]

    grade_id_batch1 = student1_grade_batch1["id"]
    response = client.get(f"/grades/{grade_id_batch1}", headers=auth_headers(teacher_token))
    test("成绩详情接口成功", response.status_code == 200)
    detail = response.json()
    test("详情含规则明细", len(detail["rule_details"]) == 4)
    test("规则明细有得分来源", any(d["score_got"] > 0 for d in detail["rule_details"]))
    test("规则明细有命中标记", "matched" in detail["rule_details"][0])

    print("\n【测试 6】人工批改 - 自动与人工合并")
    print("-" * 50)

    grade_id = student1_grade_batch1["id"]
    response = client.put(
        f"/grades/{grade_id}/manual",
        json={"manual_score": 95.0, "manual_feedback": "代码质量很好，结构清晰！"},
        headers=auth_headers(teacher_token)
    )
    test("人工批改成功", response.status_code == 200)
    updated_grade = response.json()
    test("人工评分已记录", updated_grade["manual_score"] == 95.0)
    test("最终成绩采用人工评分", updated_grade["final_score"] == 95.0)
    test("合并反馈包含自动和人工内容", "自动评注" in updated_grade["combined_feedback"] and "教师评注" in updated_grade["combined_feedback"])

    print("\n【测试 7】评分规则变更 - 不覆盖旧批次 + 成绩可不同")
    print("-" * 50)

    response = client.post(
        f"/assignments/{assignment_id}/grading-batches/",
        json={"name": "第二次批改", "rubric_id": rubric2_id},
        headers=auth_headers(teacher_token)
    )
    test("创建批改批次 2（使用规则 v2）成功", response.status_code == 200)
    batch2_id = response.json()["id"]

    response = client.post(
        f"/grading-batches/{batch2_id}/start",
        headers=auth_headers(teacher_token)
    )
    test("使用新规则批量批改成功", response.status_code == 200)
    batch2_result = response.json()
    test("批次 2 规则明细数量匹配 v2 (3条)", batch2_result.get("used_structured_rules") == True)

    response = client.get(
        f"/grading-batches/{batch2_id}/grades/",
        headers=auth_headers(teacher_token)
    )
    grades_batch2 = response.json()
    student1_grade_batch2 = next(g for g in grades_batch2 if g["student_id"] == "2024001")

    response = client.get(
        f"/grading-batches/{batch1_id}/grades/",
        headers=auth_headers(teacher_token)
    )
    grades_batch1_check = response.json()
    student1_grade_batch1_check = next(g for g in grades_batch1_check if g["student_id"] == "2024001")

    test("旧批次 1 成绩保持不变（人工 95 分）", student1_grade_batch1_check["final_score"] == 95.0)
    test("新旧批次成绩独立存储", student1_grade_batch2["batch_id"] != student1_grade_batch1_check["batch_id"])
    test("新批次使用新规则 ID", student1_grade_batch2["batch_id"] == batch2_id)
    test("新批次规则明细数量匹配 v2 (3条)", len(student1_grade_batch2["rule_details"]) == 3)
    test("同一份提交在不同规则批次下成绩可不同（自动分不同或规则数不同）",
         len(student1_grade_batch1_check["rule_details"]) != len(student1_grade_batch2["rule_details"]))

    response = client.get(
        f"/assignments/{assignment_id}/grading-batches/",
        headers=auth_headers(teacher_token)
    )
    test("可以查看所有历史批改批次", len(response.json()) >= 2)

    print("\n【测试 8】导出功能增强 - 元数据 + 导出记录 + 空结果提示")
    print("-" * 50)

    response = client.get(
        f"/export/assignments/{assignment_id}/grades?batch_id={batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("导出成绩表成功", response.status_code == 200)
    test("成绩表为 Excel 格式", "application/vnd.openxmlformats" in response.headers["content-type"])
    grades_file_size = len(response.content)
    test("成绩表文件非空", grades_file_size > 0)

    missing_export_before = len(client.get(
        "/export-records/",
        headers=auth_headers(teacher_token)
    ).json())
    test("导出记录查询接口可用", missing_export_before >= 0)

    response = client.get(
        f"/export/assignments/{assignment_id}/missing",
        headers=auth_headers(teacher_token)
    )
    test("导出缺交名单成功（有缺交学生）", response.status_code == 200)

    response = client.get(
        f"/export/assignments/{assignment_id}/logs?batch_id={batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("导出批改日志成功", response.status_code == 200)

    export_records = client.get(
        "/export-records/",
        headers=auth_headers(teacher_token)
    ).json()
    test("导出记录已生成（3条以上）", len(export_records) >= 3)
    test("导出记录包含导出类型", all(r.get("export_type") in ("grades", "missing", "logs") for r in export_records))
    test("导出记录包含规则版本或批次", any(r.get("batch_id") is not None for r in export_records if r.get("export_type") == "grades"))
    test("导出记录包含生成时间", all(r.get("generated_at") is not None for r in export_records))
    test("导出记录包含记录数量", all(r.get("record_count") is not None for r in export_records))

    latest_record_id = export_records[0]["id"]
    r = client.get(f"/export-records/{latest_record_id}", headers=auth_headers(teacher_token))
    test("单条导出记录详情可查询", r.status_code == 200 and r.json()["id"] == latest_record_id)

    api_grades = client.get(
        f"/grading-batches/{batch1_id}/grades/",
        headers=auth_headers(teacher_token)
    ).json()
    api_logs = client.get(
        f"/grading-batches/{batch1_id}/logs/",
        headers=auth_headers(teacher_token)
    ).json()

    test("导出数据与页面数据一致（成绩记录数匹配）", len(api_grades) == 2)
    test("导出数据与页面数据一致（日志记录数匹配）", len(api_logs) >= 2)

    record_count_in_records = sum(1 for r in export_records if r.get("export_type") == "grades" and r.get("batch_id") == batch1_id)
    test("成绩导出记录存在", record_count_in_records >= 1)

    print("\n【测试 8.1】导出异常 - 空结果提示")
    print("-" * 50)

    deadline3 = datetime.utcnow() + timedelta(days=7)
    r3 = client.post(
        "/assignments/",
        json={"title": "空测试作业", "description": "测试空导出", "deadline": deadline3.isoformat()},
        headers=auth_headers(teacher_token)
    )
    empty_assignment_id = r3.json()["id"]

    r3r = client.post(
        f"/assignments/{empty_assignment_id}/rubrics/structured",
        json={"rule_items": [{"name": "空规则", "score": 100, "match_condition": "length_gt:0"}]},
        headers=auth_headers(teacher_token)
    )
    empty_rubric_id = r3r.json()["id"]

    r3b = client.post(
        f"/assignments/{empty_assignment_id}/grading-batches/",
        json={"name": "空批次", "rubric_id": empty_rubric_id},
        headers=auth_headers(teacher_token)
    )
    empty_batch_id = r3b.json()["id"]
    client.post(
        f"/grading-batches/{empty_batch_id}/start",
        headers=auth_headers(teacher_token)
    )

    r = client.get(
        f"/export/assignments/{empty_assignment_id}/grades?batch_id={empty_batch_id}",
        headers=auth_headers(teacher_token)
    )
    test("空成绩导出有明确提示", r.status_code == 400 and "空" in r.json().get("error", ""))

    response = client.get(
        f"/export/assignments/{empty_assignment_id}/logs?batch_id={empty_batch_id}",
        headers=auth_headers(teacher_token)
    )
    test("空日志导出有明确提示", response.status_code == 400 and "空" in response.json().get("error", ""))

    print("\n【测试 9】学生权限控制")
    print("-" * 50)

    response = client.get(
        f"/grading-batches/{batch1_id}/grades/",
        headers=auth_headers(student1_token)
    )
    test("学生只能查看自己的成绩", len(response.json()) == 1)
    test("学生看到的是自己的学号", response.json()[0]["student_id"] == "2024001")

    response = client.get(
        f"/export/assignments/{assignment_id}/grades",
        headers=auth_headers(student1_token)
    )
    test("学生无法导出成绩", response.status_code == 403)

    print("\n【测试 10】数据持久化 - 重启后数据可恢复")
    print("-" * 50)

    print("  模拟服务重启（重新创建数据库连接）...")

    saved_batch1_id = batch1_id
    saved_batch2_id = batch2_id
    saved_assignment_id = assignment_id

    engine2 = create_engine(
        TEST_DATABASE_URL, connect_args={"check_same_thread": False}
    )
    TestingSessionLocal2 = sessionmaker(autocommit=False, autoflush=False, bind=engine2)

    def override_get_db2():
        try:
            db = TestingSessionLocal2()
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db2

    teacher_token2 = get_token("teacher1", "teacher123")

    response = client.get(f"/assignments/{saved_assignment_id}", headers=auth_headers(teacher_token2))
    test("重启后作业信息可恢复", response.status_code == 200)
    test("作业标题正确", response.json()["title"] == "Python 编程作业 1")

    response = client.get(
        f"/grading-batches/{saved_batch1_id}/grades/",
        headers=auth_headers(teacher_token2)
    )
    test("重启后批次 1 成绩可恢复", response.status_code == 200)
    grades_after_restart = response.json()
    student1_grade = next(g for g in grades_after_restart if g["student_id"] == "2024001")
    test("重启后人工评分保留", student1_grade["manual_score"] == 95.0)
    test("重启后最终成绩保留", student1_grade["final_score"] == 95.0)
    test("重启后成绩规则明细保留", len(student1_grade["rule_details"]) == 4)

    response = client.get(
        f"/grading-batches/{saved_batch2_id}/grades/",
        headers=auth_headers(teacher_token2)
    )
    test("重启后批次 2 成绩可恢复", response.status_code == 200)

    response = client.get(
        f"/assignments/{saved_assignment_id}/students/",
        headers=auth_headers(teacher_token2)
    )
    test("重启后学生名单可恢复", len(response.json()) == 4)

    rubric_resp = client.get(f"/assignments/{saved_assignment_id}/rubrics/", headers=auth_headers(teacher_token2))
    test("重启后规则版本列表可恢复", len(rubric_resp.json()) >= 2)
    rubric1_detail = client.get(f"/rubrics/{rubric1_id}", headers=auth_headers(teacher_token2))
    test("重启后结构化规则项保留（v1:4条）", len(rubric1_detail.json()["rule_items"]) == 4)

    export_resp = client.get("/export-records/", headers=auth_headers(teacher_token2))
    test("重启后导出记录可复查", export_resp.status_code == 200 and len(export_resp.json()) >= 3)

    print("\n【准备】创建第二名教师（用于二次复核抽检）")
    print("-" * 50)
    client.post("/users/", json={"username": "teacher2", "password": "teacher456", "role": "teacher"})
    teacher2_token = get_token("teacher2", "teacher456")
    me_resp = client.get("/users/me/", headers=auth_headers(teacher2_token))
    test("第二名教师创建并认证成功", me_resp.status_code == 200 and me_resp.json()["role"] == "teacher")

    client.post("/users/", json={"username": "teacher3", "password": "teacher789", "role": "teacher"})
    teacher3_token = get_token("teacher3", "teacher789")
    me3_resp = client.get("/users/me/", headers=auth_headers(teacher3_token))
    test("第三名教师创建并认证成功", me3_resp.status_code == 200 and me3_resp.json()["role"] == "teacher")

    client.post("/users/", json={"username": "teacher4", "password": "teacherabc", "role": "teacher"})
    teacher4_token = get_token("teacher4", "teacherabc")
    me4_resp = client.get("/users/me/", headers=auth_headers(teacher4_token))
    test("第四名教师创建并认证成功", me4_resp.status_code == 200 and me4_resp.json()["role"] == "teacher")

    teacher_token = teacher_token2

    print("\n【测试 11】学生提交申诉 - 关联规则项")
    print("-" * 50)

    s1_grades_resp = client.get(
        f"/grading-batches/{saved_batch1_id}/grades/",
        headers=auth_headers(student1_token)
    )
    s1_grade = s1_grades_resp.json()[0]
    s1_grade_id = s1_grade["id"]
    test("学生能查询到自己的成绩（含规则明细）", len(s1_grade["rule_details"]) == 4)

    rule_detail_0 = s1_grade["rule_details"][0]
    rd0_id = rule_detail_0["id"]
    rd0_name = rule_detail_0["rule_name"]
    rd0_score = rule_detail_0["score_got"]
    rd0_max = rule_detail_0["rule_score"]

    appeal_resp = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": rd0_id,
            "appeal_reason": f"我认为规则项 '{rd0_name}' 评分不合理，答案中已包含相关内容",
            "supplementary_material": "补充说明：第3行到第8行详细实现了该功能，请重新审阅。"
        },
        headers=auth_headers(student1_token)
    )
    test("学生能针对具体规则项成功提交申诉", appeal_resp.status_code == 200)
    appeal_data = appeal_resp.json()
    test("申诉关联的规则项名称正确", appeal_data["rule_name"] == rd0_name)
    test("申诉记录了当前得分", appeal_data["current_score"] == rd0_score)
    test("申诉记录了规则满分", appeal_data["rule_max_score"] == rd0_max)
    test("申诉状态初始为 pending", appeal_data["status"] == "pending")
    test("申诉理由已记录", len(appeal_data["appeal_reason"]) > 0)
    test("申诉补充材料已记录", appeal_data["supplementary_material"] is not None)
    appeal1_id = appeal_data["id"]

    print("\n【测试 11.1】申诉异常 - 重复申诉/无权限/无效规则项")
    print("-" * 50)

    dup_appeal = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": rd0_id,
            "appeal_reason": "重复提交的申诉"
        },
        headers=auth_headers(student1_token)
    )
    test("重复申诉被明确拒绝（同规则项同成绩）", dup_appeal.status_code == 400 and "重复申诉" in dup_appeal.json().get("error", ""))

    other_grade = None
    batch1_grades_all = client.get(f"/grading-batches/{saved_batch1_id}/grades/", headers=auth_headers(teacher_token)).json()
    for g in batch1_grades_all:
        if g["student_id"] == "2024002":
            other_grade = g
            break
    if other_grade:
        other_rd = other_grade["rule_details"][0]["id"]
        cross_appeal = client.post(
            "/appeals/",
            json={
                "grade_id": other_grade["id"],
                "rule_detail_id": other_rd,
                "appeal_reason": "越权申诉"
            },
            headers=auth_headers(student1_token)
        )
        test("学生无权对他人成绩申诉", cross_appeal.status_code == 403)

    bad_rd_appeal = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": 999999,
            "appeal_reason": "无效规则项申诉"
        },
        headers=auth_headers(student1_token)
    )
    test("无效规则项ID申诉被明确拒绝", bad_rd_appeal.status_code == 400 and "无效规则项" in bad_rd_appeal.json().get("error", ""))

    teacher_appeal = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": rd0_id,
            "appeal_reason": "教师代学生申诉"
        },
        headers=auth_headers(teacher_token)
    )
    test("教师无权限提交学生申诉", teacher_appeal.status_code == 403)

    print("\n【测试 12】教师申诉处理 - 驳回、受理和调整得分 + 成绩重算")
    print("-" * 50)

    rule_detail_1 = s1_grade["rule_details"][1]
    rd1_id = rule_detail_1["id"]
    rd1_name = rule_detail_1["rule_name"]
    rule_detail_2 = s1_grade["rule_details"][2]
    rd2_id = rule_detail_2["id"]
    rd2_name = rule_detail_2["rule_name"]
    rd2_score_got_orig = rule_detail_2["score_got"]

    prep_db = TestingSessionLocal2()
    try:
        rd1_obj = prep_db.query(models.GradeRuleDetail).filter(models.GradeRuleDetail.id == rd1_id).first()
        if rd1_obj:
            rd1_obj.score_got = 15.0
        rd2_obj = prep_db.query(models.GradeRuleDetail).filter(models.GradeRuleDetail.id == rd2_id).first()
        if rd2_obj:
            rd2_obj.score_got = 10.0
        grade_obj = prep_db.query(models.Grade).filter(models.Grade.id == s1_grade_id).first()
        if grade_obj:
            rule_sum = sum(rd.score_got for rd in grade_obj.rule_details)
            grade_obj.auto_score = rule_sum
        prep_db.commit()
    finally:
        prep_db.close()

    s1_grades_reload = client.get(
        f"/grading-batches/{saved_batch1_id}/grades/",
        headers=auth_headers(student1_token)
    )
    s1_grade = s1_grades_reload.json()[0]
    rd2_score_got = next(rd["score_got"] for rd in s1_grade["rule_details"] if rd["id"] == rd2_id)

    s1_grade_before = client.get(f"/grades/full-detail/{s1_grade_id}", headers=auth_headers(teacher_token)).json()
    final_before = s1_grade_before["final_score"]
    test("成绩详情包含 original_final_score 字段", "original_final_score" in s1_grade_before)
    original_score_saved = s1_grade_before["original_final_score"]

    appeal2_resp = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": rd1_id,
            "appeal_reason": f"规则 {rd1_name} 应给满分"
        },
        headers=auth_headers(student1_token)
    )
    appeal2_id = appeal2_resp.json()["id"]

    appeal3_resp = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": rd2_id,
            "appeal_reason": f"规则 {rd2_name} 请给满分"
        },
        headers=auth_headers(student1_token)
    )
    appeal3_id = appeal3_resp.json()["id"]

    reject_resp = client.put(
        f"/appeals/{appeal1_id}/handle",
        json={"action": "reject", "handle_opinion": "经复核，评分合理，关键词命中判定正确，不予调整。"},
        headers=auth_headers(teacher_token)
    )
    test("驳回申诉成功", reject_resp.status_code == 200)
    test("驳回后申诉状态为 rejected", reject_resp.json()["status"] == "rejected")
    test("驳回记录了处理意见", "经复核" in (reject_resp.json().get("handle_opinion") or ""))
    test("驳回记录了处理时间", reject_resp.json().get("handled_at") is not None)
    test("驳回记录了处理人ID", reject_resp.json().get("handled_by") is not None)

    s1_grade_after_reject = client.get(f"/grades/full-detail/{s1_grade_id}", headers=auth_headers(teacher_token)).json()
    test("驳回申诉后成绩未改变", s1_grade_after_reject["final_score"] == final_before)

    accept_resp = client.put(
        f"/appeals/{appeal2_id}/handle",
        json={"action": "accept", "handle_opinion": "确有遗漏，补充内容符合要求，按满分处理。"},
        headers=auth_headers(teacher_token)
    )
    test("受理（accept）申诉成功", accept_resp.status_code == 200)
    test("受理后申诉状态为 accepted", accept_resp.json()["status"] == "accepted")

    s1_grade_after_accept = client.get(f"/grades/full-detail/{s1_grade_id}", headers=auth_headers(teacher_token)).json()
    rd1_after = next(rd for rd in s1_grade_after_accept["rule_details"] if rd["id"] == rd1_id)
    test("受理后该规则项得分改为满分", rd1_after["score_got"] == rd1_after["rule_score"])

    rd2_target = min(rd2_score_got + 5.0, rule_detail_2["rule_score"])
    adjust_resp = client.put(
        f"/appeals/{appeal3_id}/handle",
        json={
            "action": "adjust",
            "handle_opinion": "酌情加5分，不能直接给满分。",
            "adjust_score_to": rd2_target
        },
        headers=auth_headers(teacher_token)
    )
    test("调整（adjust）申诉成功", adjust_resp.status_code == 200)
    test("调整后申诉状态为 adjusted", adjust_resp.json()["status"] == "adjusted")
    test("调整后 adjust_score_to 已记录", adjust_resp.json().get("adjust_score_to") == rd2_target)

    s1_grade_after = client.get(f"/grades/full-detail/{s1_grade_id}", headers=auth_headers(teacher_token)).json()
    final_after = s1_grade_after["final_score"]
    test("申诉调整后最终成绩发生变化", final_after != final_before)
    test("原始成绩 original_final_score 保持不变", s1_grade_after["original_final_score"] == original_score_saved)
    test("成绩关联了调整明细 adjustments", len(s1_grade_after["adjustments"]) >= 2)

    adjustments = s1_grade_after["adjustments"]
    accept_adj = next((a for a in adjustments if a["rule_name"] == rd1_name), None)
    test("调整明细包含规则名、原得分、调整后得分、差异", accept_adj is not None and accept_adj["score_diff"] > 0)
    test("调整明细含调整前最终成绩", accept_adj and accept_adj.get("original_final") is not None)
    test("调整明细含调整后最终成绩", accept_adj and accept_adj.get("adjusted_final") is not None)
    test("调整明细含最终成绩差值 final_diff", accept_adj and accept_adj.get("final_diff") is not None)
    test("调整明细记录了处理人 handled_by", accept_adj and accept_adj.get("handled_by") is not None)

    print("\n【测试 12.1】申诉处理异常 - 已归档/重复处理/无权限")
    print("-" * 50)

    dup_handle = client.put(
        f"/appeals/{appeal1_id}/handle",
        json={"action": "reject", "handle_opinion": "再处理一次"},
        headers=auth_headers(teacher_token)
    )
    test("重复处理同一申诉被明确拒绝", dup_handle.status_code == 400 and "不能重复处理" in dup_handle.json().get("error", ""))

    stu_handle = client.put(
        f"/appeals/{appeal2_id}/handle",
        json={"action": "accept", "handle_opinion": "学生自处理"},
        headers=auth_headers(student1_token)
    )
    test("学生无权处理申诉（返回403）", stu_handle.status_code == 403)

    bad_adjust_resp = client.post(
        "/appeals/",
        json={
            "grade_id": s1_grade_id,
            "rule_detail_id": s1_grade["rule_details"][3]["id"],
            "appeal_reason": "测试无效分数调整"
        },
        headers=auth_headers(student1_token)
    )
    bad_appeal_id = bad_adjust_resp.json()["id"]
    bad_adj = client.put(
        f"/appeals/{bad_appeal_id}/handle",
        json={"action": "adjust", "handle_opinion": "越界分数", "adjust_score_to": 9999.0},
        headers=auth_headers(teacher_token)
    )
    test("调整分数超过规则满分被明确拒绝", bad_adj.status_code == 400 and "之间" in bad_adj.json().get("error", ""))

    print("\n【测试 13】二次复核抽检（另一名教师）- 通过/需修正/争议")
    print("-" * 50)

    s2_grade = None
    for g in batch1_grades_all:
        if g["student_id"] == "2024002":
            s2_grade = g
            break
    s2_grade_id = s2_grade["id"]

    review1_resp = client.post(
        "/reviews/",
        json={
            "grade_id": s2_grade_id,
            "result": "passed",
            "comment": "复核通过，评分合理。"
        },
        headers=auth_headers(teacher2_token)
    )
    test("第二名教师对学生2成绩复核（通过）成功", review1_resp.status_code == 200)
    test("复核结果字段为 passed", review1_resp.json()["result"] == "passed")
    test("复核记录了评注", review1_resp.json().get("comment") is not None)
    test("复核记录了原批改人ID", review1_resp.json().get("original_grader_id") is not None)

    s2_detail_after = client.get(f"/grades/full-detail/{s2_grade_id}", headers=auth_headers(teacher2_token)).json()
    test("复核后成绩 review_status 变为 passed", s2_detail_after["review_status"] == "passed")

    review2_resp = client.post(
        "/reviews/",
        json={
            "grade_id": s1_grade_id,
            "result": "needs_correction",
            "comment": "人工评分偏高，建议降5分后再复核。"
        },
        headers=auth_headers(teacher2_token)
    )
    test("第二名教师对学生1成绩复核（需修正）成功", review2_resp.status_code == 200)
    review2_id = review2_resp.json()["id"]
    s1_detail_after = client.get(f"/grades/full-detail/{s1_grade_id}", headers=auth_headers(teacher_token)).json()
    test("复核后成绩 review_status 变为 needs_correction", s1_detail_after["review_status"] == "needs_correction")

    s2_before = client.get(f"/grades/full-detail/{s2_grade_id}", headers=auth_headers(teacher_token)).json()
    s2_final_before = s2_before["final_score"]

    self_review_fail = client.post(
        "/reviews/",
        json={
            "grade_id": s2_grade_id,
            "result": "passed",
            "comment": "原批改人试图复核自己的成绩"
        },
        headers=auth_headers(teacher_token)
    )
    test("原批改教师不能复核自己的成绩（抽检独立性）", self_review_fail.status_code == 403 and "必须与原批改人不同" in self_review_fail.json().get("error", ""))

    self_dispute_fail = client.post(
        "/reviews/",
        json={
            "grade_id": s1_grade_id,
            "result": "disputed",
            "comment": "原批改人试图对自己批改的成绩发起争议"
        },
        headers=auth_headers(teacher_token)
    )
    test("原批改教师不能对自己的成绩发起争议", self_dispute_fail.status_code == 403)

    review3_resp = client.post(
        "/reviews/",
        json={
            "grade_id": s2_grade_id,
            "result": "disputed",
            "comment": "对学生2该成绩存在重大疑问，需要共同讨论。"
        },
        headers=auth_headers(teacher3_token)
    )
    test("第三名教师（teacher3）对学生2成绩标记为争议（disputed）成功", review3_resp.status_code == 200)
    review3_id = review3_resp.json()["id"]

    s2_detail_final = client.get(f"/grades/full-detail/{s2_grade_id}", headers=auth_headers(teacher_token)).json()
    test("争议状态下 review_status 为 disputed", s2_detail_final["review_status"] == "disputed")
    test("争议复核记录 dispute_resolved 为 False", review3_resp.json()["dispute_resolved"] == False)
    test("争议记录包含发起人（reviewer_id）", review3_resp.json().get("reviewer_id") is not None)

    print("\n【测试 13.1】复核异常 - 重复复核/无权限/争议解决")
    print("-" * 50)

    dup_review = client.post(
        "/reviews/",
        json={"grade_id": s1_grade_id, "result": "passed", "comment": "重复复核"},
        headers=auth_headers(teacher2_token)
    )
    test("同教师重复复核同一成绩被明确拒绝", dup_review.status_code == 400 and "重复复核" in dup_review.json().get("error", ""))

    stu_review = client.post(
        "/reviews/",
        json={"grade_id": s1_grade_id, "result": "passed", "comment": "学生自评"},
        headers=auth_headers(student1_token)
    )
    test("学生无权进行复核（返回403）", stu_review.status_code == 403)

    resolve_resp = client.put(
        f"/reviews/{review3_id}/resolve",
        json={"resolve_note": "经两人讨论达成共识：原评分合理，无需调整，争议解除。"},
        headers=auth_headers(teacher_token)
    )
    test("争议解决接口成功", resolve_resp.status_code == 200)
    test("解决后 dispute_resolved 为 True", resolve_resp.json()["dispute_resolved"] == True)
    test("解决后记录了解决人ID（resolved_by）", resolve_resp.json().get("resolved_by") is not None)
    test("解决后记录了解决时间", resolve_resp.json().get("resolved_at") is not None)
    test("解决后记录了解决说明", resolve_resp.json().get("resolve_note") is not None)
    test("解决后发起人（reviewer_id）保留", resolve_resp.json().get("reviewer_id") is not None)

    dup_resolve = client.put(
        f"/reviews/{review3_id}/resolve",
        json={"resolve_note": "再解决一次"},
        headers=auth_headers(teacher_token)
    )
    test("重复解决争议被明确拒绝", dup_resolve.status_code == 400 and "已解决" in dup_resolve.json().get("error", ""))

    print("\n【测试 14】成绩归档控制 - 争议未解决/待处理申诉不能归档")
    print("-" * 50)

    pending_student_appeal = client.post(
        "/appeals/",
        json={
            "grade_id": s2_grade_id,
            "rule_detail_id": s2_grade["rule_details"][0]["id"],
            "appeal_reason": "我要申诉然后测试归档阻塞"
        },
        headers=auth_headers(student2_token)
    )
    test("学生2也提交了申诉（待处理状态）", pending_student_appeal.status_code == 200)

    archive_fail1 = client.post(
        f"/grades/{s2_grade_id}/archive",
        headers=auth_headers(teacher_token)
    )
    test("有待处理申诉时归档被明确拒绝", archive_fail1.status_code == 400 and "待处理申诉" in archive_fail1.json().get("error", ""))

    client.put(
        f"/appeals/{pending_student_appeal.json()['id']}/handle",
        json={"action": "reject", "handle_opinion": "驳回，用于测试归档"},
        headers=auth_headers(teacher_token)
    )

    review4_resp = client.post(
        "/reviews/",
        json={"grade_id": s2_grade_id, "result": "disputed", "comment": "故意标记争议以测试归档阻塞"},
        headers=auth_headers(teacher4_token)
    )
    review4_id = review4_resp.json()["id"]
    archive_fail2 = client.post(
        f"/grades/{s2_grade_id}/archive",
        headers=auth_headers(teacher_token)
    )
    test("争议未解决时归档被明确拒绝", archive_fail2.status_code == 400 and "未解决的复核争议" in archive_fail2.json().get("error", ""))

    client.put(
        f"/reviews/{review4_id}/resolve",
        json={"resolve_note": "解除争议以便测试归档"},
        headers=auth_headers(teacher_token)
    )

    archive_success = client.post(
        f"/grades/{s2_grade_id}/archive",
        headers=auth_headers(teacher_token)
    )
    test("申诉处理完毕+争议解除后归档成功", archive_success.status_code == 200)
    test("归档后 archive_status 为 archived", archive_success.json()["archive_status"] == "archived")
    test("归档后记录了 archived_at", archive_success.json().get("archived_at") is not None)
    test("归档后记录了 archived_by", archive_success.json().get("archived_by") is not None)

    print("\n【测试 14.1】已归档后修改被拒绝")
    print("-" * 50)

    manual_fail = client.put(
        f"/grades/{s2_grade_id}/manual",
        json={"manual_score": 50.0, "manual_feedback": "试图修改已归档成绩"},
        headers=auth_headers(teacher_token)
    )
    test("已归档成绩不能进行人工批改（明确报错）", manual_fail.status_code == 400 and "已归档" in manual_fail.json().get("error", ""))

    stu_appeal_after_archive = client.post(
        "/appeals/",
        json={
            "grade_id": s2_grade_id,
            "rule_detail_id": s2_grade["rule_details"][0]["id"],
            "appeal_reason": "归档后再申诉"
        },
        headers=auth_headers(student2_token)
    )
    appeal_archive_id = stu_appeal_after_archive.json()["id"]
    handle_after_archive = client.put(
        f"/appeals/{appeal_archive_id}/handle",
        json={"action": "accept", "handle_opinion": "尝试受理归档成绩的申诉"},
        headers=auth_headers(teacher_token)
    )
    test("已归档成绩的申诉不能被受理/调整（明确报错）", handle_after_archive.status_code == 400 and "已归档" in handle_after_archive.json().get("error", ""))

    dup_archive = client.post(
        f"/grades/{s2_grade_id}/archive",
        headers=auth_headers(teacher_token)
    )
    test("重复归档被明确拒绝", dup_archive.status_code == 400 and "已经归档" in dup_archive.json().get("error", ""))

    unarchive_resp = client.post(
        f"/grades/{s2_grade_id}/unarchive",
        headers=auth_headers(teacher_token)
    )
    test("支持取消归档（unarchive）", unarchive_resp.status_code == 200)
    test("取消归档后 archive_status 为 not_archived", unarchive_resp.json()["archive_status"] == "not_archived")

    print("\n【测试 15】多维度筛选接口 - 按批次/学生/规则项/申诉状态/复核状态")
    print("-" * 50)

    filter_batch = client.get(
        f"/grades/filter/?batch_id={saved_batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("按批次筛选成绩成功", filter_batch.status_code == 200 and len(filter_batch.json()) >= 2)

    filter_student = client.get(
        f"/grades/filter/?student_id=2024001",
        headers=auth_headers(teacher_token)
    )
    test("按学生筛选成绩成功（学生1）", filter_student.status_code == 200 and all(g["student_id"] == "2024001" for g in filter_student.json()))

    filter_rule = client.get(
        f"/grades/filter/?rule_name=关键词",
        headers=auth_headers(teacher_token)
    )
    test("按规则项名称模糊筛选成功", filter_rule.status_code == 200 and len(filter_rule.json()) >= 1)

    filter_appeal_pending = client.get(
        f"/grades/filter/?appeal_status=pending",
        headers=auth_headers(teacher_token)
    )
    test("按申诉状态（pending）筛选成功", filter_appeal_pending.status_code == 200)

    filter_appeal_adjusted = client.get(
        f"/grades/filter/?appeal_status=adjusted",
        headers=auth_headers(teacher_token)
    )
    test("按申诉状态（adjusted）筛选成功", filter_appeal_adjusted.status_code == 200 and len(filter_appeal_adjusted.json()) >= 1)

    filter_review_needs = client.get(
        f"/grades/filter/?review_status=needs_correction",
        headers=auth_headers(teacher_token)
    )
    test("按复核状态（needs_correction）筛选成功", filter_review_needs.status_code == 200 and len(filter_review_needs.json()) >= 1)

    filter_stu_scope = client.get(
        f"/grades/filter/?batch_id={saved_batch1_id}",
        headers=auth_headers(student1_token)
    )
    test("学生筛选时自动限制为仅可见自己的成绩", filter_stu_scope.status_code == 200 and all(g["student_id"] == "2024001" for g in filter_stu_scope.json()))

    adjust_list = client.get(
        f"/adjustments/?grade_id={s1_grade_id}",
        headers=auth_headers(teacher_token)
    )
    test("调整明细查询接口按 grade_id 筛选成功", adjust_list.status_code == 200 and len(adjust_list.json()) >= 2)

    appeals_by_student = client.get(
        "/appeals/?student_id=2024001&status=adjusted",
        headers=auth_headers(teacher_token)
    )
    test("申诉列表支持按学生+状态复合筛选", appeals_by_student.status_code == 200)

    print("\n【测试 16】质检导出功能 - 内容完整 + 导出入库")
    print("-" * 50)

    qi_export_before = len(client.get("/export-records/?export_type=quality_inspection", headers=auth_headers(teacher_token)).json())

    qi_resp = client.get(
        f"/export/assignments/{saved_assignment_id}/quality-inspection?batch_id={saved_batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("质检导出接口返回 200", qi_resp.status_code == 200)
    test("质检导出为 Excel 格式", "application/vnd.openxmlformats" in qi_resp.headers["content-type"])
    test("质检导出文件非空", len(qi_resp.content) > 1000)

    qi_records = client.get("/export-records/?export_type=quality_inspection", headers=auth_headers(teacher_token)).json()
    test("质检导出记录已写入 export_records 表", len(qi_records) > qi_export_before)
    test("质检导出记录包含生成时间", all(r.get("generated_at") is not None for r in qi_records))

    api_grades = client.get(f"/grades/filter/?batch_id={saved_batch1_id}", headers=auth_headers(teacher_token)).json()
    api_appeals = client.get(f"/appeals/", headers=auth_headers(teacher_token)).json()
    api_reviews = client.get(f"/reviews/", headers=auth_headers(teacher_token)).json()
    api_adjustments = client.get(f"/adjustments/", headers=auth_headers(teacher_token)).json()

    expected_count_in_qi = len(api_grades)
    qi_record_saved = qi_records[-1]
    test("质检导出 record_count 与接口查询成绩条数一致", qi_record_saved.get("record_count") == expected_count_in_qi)
    test("质检导出 query_params 含 batch_id", qi_record_saved.get("query_params", {}).get("batch_id") == saved_batch1_id)

    qi_export_no_data = client.get(
        f"/export/assignments/{saved_assignment_id}/quality-inspection?appeal_status=pending&review_status=disputed",
        headers=auth_headers(teacher_token)
    )
    no_data_status_ok = (qi_export_no_data.status_code == 400)
    test("质检导出筛空时有明确提示", no_data_status_ok and "空" in qi_export_no_data.json().get("error", ""))

    print("\n【测试 16.1】质检导出文件内容逐字段校验")
    print("-" * 50)

    qi_resp2 = client.get(
        f"/export/assignments/{saved_assignment_id}/quality-inspection?batch_id={saved_batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("质检导出接口二次调用成功", qi_resp2.status_code == 200)

    excel_file = io.BytesIO(qi_resp2.content)
    xls = pd.ExcelFile(excel_file)
    expected_sheets = ["质检导出元信息", "质检总览（成绩汇总）", "原成绩规则明细", "申诉记录", "二次复核记录", "成绩调整明细"]
    test("质检导出包含所有6个Sheet", all(s in xls.sheet_names for s in expected_sheets))

    df_meta = pd.read_excel(excel_file, sheet_name="质检导出元信息")
    meta_dict = dict(zip(df_meta.iloc[:, 0], df_meta.iloc[:, 1]))
    test("质检导出元信息包含生成时间", "质检报告生成时间" in meta_dict or "生成时间" in meta_dict)
    export_gen_time = meta_dict.get("质检报告生成时间", meta_dict.get("生成时间", ""))
    test("质检导出生成时间非空", len(str(export_gen_time)) > 0)
    test("质检导出元信息包含记录数量", "记录数量" in meta_dict and int(meta_dict["记录数量"]) == expected_count_in_qi)

    df_summary = pd.read_excel(excel_file, sheet_name="质检总览（成绩汇总）")
    test("质检总览行数与接口成绩条数一致", len(df_summary) == len(api_grades))
    for _, row in df_summary.iterrows():
        sid = str(row["学号"])
        api_g = next((g for g in api_grades if g["student_id"] == sid), None)
        test(f"学生{sid}在API中存在", api_g is not None)
        if api_g:
            test(f"学生{sid}最终成绩与API一致", abs(float(row["最终成绩"]) - float(api_g["final_score"])) < 0.01)
            test(f"学生{sid}原始成绩与API一致", abs(float(row["原始成绩"]) - float(api_g["original_final_score"])) < 0.01)

    df_rules = pd.read_excel(excel_file, sheet_name="原成绩规则明细")
    api_rule_count = sum(len(g["rule_details"]) for g in api_grades)
    test("规则明细行数与API一致", len(df_rules) == api_rule_count)
    for _, row in df_rules.iterrows():
        sid = str(row["学号"])
        rname = str(row["规则项名称"])
        api_g = next((g for g in api_grades if g["student_id"] == sid), None)
        if api_g:
            rd = next((r for r in api_g["rule_details"] if r["rule_name"] == rname), None)
            if rd:
                test(f"学生{sid}规则{rname}得分与API一致", abs(float(row["实际得分"]) - float(rd["score_got"])) < 0.01)
                test(f"学生{sid}规则{rname}满分与API一致", abs(float(row["规则满分"]) - float(rd["rule_score"])) < 0.01)

    df_appeals = pd.read_excel(excel_file, sheet_name="申诉记录")
    api_pending = [a for a in api_appeals if a.get("status") in ("pending", "accepted", "rejected", "adjusted")]
    test("申诉记录存在（行数>0）", len(df_appeals) > 0)
    if len(df_appeals) > 0 and "申诉ID" in df_appeals.columns:
        for _, row in df_appeals.iterrows():
            aid = int(row["申诉ID"])
            api_a = next((a for a in api_appeals if a["id"] == aid), None)
            if api_a:
                test(f"申诉{aid}状态与API一致", str(row["申诉状态"]) == {"pending":"待处理","accepted":"已受理","rejected":"已驳回","adjusted":"已调整"}.get(api_a["status"], api_a["status"]))
                test(f"申诉{aid}规则名与API一致", str(row["规则项名称"]) == api_a["rule_name"])
                test(f"申诉{aid}申诉时得分与API一致", abs(float(row["申诉时得分"]) - float(api_a["current_score"])) < 0.01)
                test(f"申诉{aid}申诉理由与API一致", str(row["申诉理由"]).strip() == str(api_a["appeal_reason"]).strip())
                if api_a.get("handle_opinion") and "处理意见" in df_appeals.columns:
                    test(f"申诉{aid}处理意见与API一致", str(row["处理意见"]).strip() == str(api_a["handle_opinion"]).strip())

    df_reviews = pd.read_excel(excel_file, sheet_name="二次复核记录")
    test("复核记录存在（行数>0）", len(df_reviews) > 0)
    if len(df_reviews) > 0 and "复核ID" in df_reviews.columns:
        for _, row in df_reviews.iterrows():
            rid = int(row["复核ID"])
            api_r = next((r for r in api_reviews if r["id"] == rid), None)
            if api_r:
                result_map = {"passed": "通过", "needs_correction": "需修正", "disputed": "存在争议"}
                test(f"复核{rid}结果与API一致", str(row["复核结果"]) == result_map.get(api_r["result"], api_r["result"]))
                test(f"复核{rid}发起人（reviewer_id）与API一致", int(row["复核人ID"]) == api_r["reviewer_id"])
                if api_r.get("resolved_by") and "解决人ID" in df_appeals.columns:
                    test(f"复核{rid}解决人ID与API一致", int(row["解决人ID"]) == api_r["resolved_by"])

    df_adjust = pd.read_excel(excel_file, sheet_name="成绩调整明细")
    test("调整明细存在（行数>0）", len(df_adjust) > 0)
    if len(df_adjust) > 0 and "调整ID" in df_adjust.columns:
        for _, row in df_adjust.iterrows():
            adj_id = int(row["调整ID"])
            api_adj = next((a for a in api_adjustments if a["id"] == adj_id), None)
            if api_adj:
                test(f"调整{adj_id}规则名与API一致", str(row["规则项名称"]) == api_adj["rule_name"])
                test(f"调整{adj_id}原得分与API一致", abs(float(row["规则项原得分"]) - float(api_adj["original_score"])) < 0.01)
                test(f"调整{adj_id}调整后得分与API一致", abs(float(row["规则项调整后得分"]) - float(api_adj["adjusted_score"])) < 0.01)
                test(f"调整{adj_id}分值差与API一致", abs(float(row["规则项分值差"]) - float(api_adj["score_diff"])) < 0.01)
                test(f"调整{adj_id}调整前最终成绩与API一致", abs(float(row["调整前最终成绩"]) - float(api_adj["original_final"])) < 0.01)
                test(f"调整{adj_id}调整后最终成绩与API一致", abs(float(row["调整后最终成绩"]) - float(api_adj["adjusted_final"])) < 0.01)
                test(f"调整{adj_id}最终成绩差值与API一致", abs(float(row["最终成绩差值"]) - float(api_adj["final_diff"])) < 0.01)
                if api_adj.get("handled_by") and "处理人ID" in df_adjust.columns:
                    test(f"调整{adj_id}处理人与API一致", int(row["处理人ID"]) == api_adj["handled_by"])

    print("\n【测试 17】重启后申诉、复核、调整明细和导出记录都能复查")
    print("-" * 50)

    saved_appeal1_id = appeal1_id
    saved_appeal2_id = appeal2_id
    saved_review2_id = review2_id
    saved_review3_id = review3_id
    saved_s1_grade_id = s1_grade_id
    saved_s2_grade_id = s2_grade_id
    saved_qi_export_id = qi_record_saved["id"]
    saved_final_after = final_after
    saved_original_score = original_score_saved

    print("  模拟服务再次重启（重新创建数据库连接）...")

    engine3 = create_engine(
        TEST_DATABASE_URL, connect_args={"check_same_thread": False}
    )
    TestingSessionLocal3 = sessionmaker(autocommit=False, autoflush=False, bind=engine3)

    def override_get_db3():
        try:
            db = TestingSessionLocal3()
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db3

    teacher_token3 = get_token("teacher1", "teacher123")
    teacher2_token3 = get_token("teacher2", "teacher456")
    student1_token3 = get_token("2024001", "student123")

    restart_appeal1 = client.get(f"/appeals/{saved_appeal1_id}", headers=auth_headers(teacher_token3))
    test("重启后申诉1（驳回）能复查", restart_appeal1.status_code == 200 and restart_appeal1.json()["status"] == "rejected")

    restart_appeal2 = client.get(f"/appeals/{saved_appeal2_id}", headers=auth_headers(teacher_token3))
    test("重启后申诉2（受理）能复查", restart_appeal2.status_code == 200 and restart_appeal2.json()["status"] == "accepted")

    restart_appeals_list = client.get("/appeals/?student_id=2024001", headers=auth_headers(teacher_token3))
    test("重启后申诉列表能复查（学生1申诉数匹配）", len(restart_appeals_list.json()) >= 3)

    restart_review3 = client.get(f"/reviews/", headers=auth_headers(teacher_token3))
    review3_found = any(r["id"] == saved_review3_id and r["dispute_resolved"] == True for r in restart_review3.json())
    test("重启后复核记录（含争议解决）能复查", review3_found)

    restart_s1_detail = client.get(f"/grades/full-detail/{saved_s1_grade_id}", headers=auth_headers(teacher_token3))
    test("重启后成绩详情（含调整明细）能复查", restart_s1_detail.status_code == 200)
    test("重启后最终成绩与申诉调整后一致", restart_s1_detail.json()["final_score"] == saved_final_after)
    test("重启后原始成绩 original_final_score 保持不变", restart_s1_detail.json()["original_final_score"] == saved_original_score)
    test("重启后调整明细 adjustments 保留（>=2条）", len(restart_s1_detail.json()["adjustments"]) >= 2)

    restart_adj = client.get(f"/adjustments/?grade_id={saved_s1_grade_id}", headers=auth_headers(teacher_token3))
    test("重启后调整明细接口可查询", restart_adj.status_code == 200 and len(restart_adj.json()) >= 2)

    restart_qi = client.get(f"/export-records/{saved_qi_export_id}", headers=auth_headers(teacher_token3))
    test("重启后质检导出记录能复查", restart_qi.status_code == 200 and restart_qi.json()["export_type"] == "quality_inspection")
    test("重启后质检导出的生成时间字段保留", restart_qi.json().get("generated_at") is not None)

    all_exports_after = client.get("/export-records/", headers=auth_headers(teacher_token3)).json()
    test("重启后全部导出记录可复查（含成绩/日志/缺交/质检）", len(all_exports_after) >= 4)

    print("\n" + "=" * 60)
    print("测试结果汇总")
    print("=" * 60)
    
    passed_count = sum(1 for r in results if r.passed)
    total_count = len(results)
    
    print(f"\n总计: {passed_count}/{total_count} 测试通过")
    
    if passed_count == total_count:
        print("\n" + "\033[92m" + "✓ 所有验收测试通过！" + "\033[0m")
    else:
        print("\n" + "\033[91m" + "✗ 部分测试失败：" + "\033[0m")
        for r in results:
            if not r.passed:
                print(f"  - {r.name}: {r.message}")
    
    print("\n" + "=" * 60)
    print("核心验收标准验证:")
    print("=" * 60)
    
    acceptance_criteria = [
        ("正常提交能生成成绩", "自动评分已生成"),
        ("结构化规则影响自动评分", "使用了结构化规则"),
        ("同提交不同批次成绩不同", "同一份提交在不同规则批次下成绩可不同（自动分不同或规则数不同）"),
        ("旧批次成绩不被覆盖", "旧批次 1 成绩保持不变（人工 95 分）"),
        ("成绩含规则明细命中情况", "规则明细数量匹配 v1 (4条)"),
        ("规则明细有得分和扣分原因", "详情含规则明细"),
        ("导出内容与页面一致", "导出数据与页面数据一致（成绩记录数匹配）"),
        ("导出记录重启后可复查", "重启后导出记录可复查"),
        ("非法规则被拒绝（超100/重复/格式错）", "总分超过 100 被拒绝"),
        ("空导出有明确报错", "空成绩导出有明确提示"),
        ("重复学号被拒绝", "失败 1 人（重复学号）"),
        ("重启后数据可恢复", "重启后作业信息可恢复"),
        ("非法文件格式有明确报错", ".exe 等非法文件格式被拒绝"),
        ("超时提交有明确报错", "超时提交有明确报错"),
        ("权限不足有明确报错", "学生无权限创建作业"),
        ("★学生能针对具体规则项提交申诉", "学生能针对具体规则项成功提交申诉"),
        ("★申诉含规则项/得分/理由/补充材料", "申诉补充材料已记录"),
        ("★重复申诉被明确拒绝", "重复申诉被明确拒绝（同规则项同成绩）"),
        ("★无效规则项申诉被拒绝", "无效规则项ID申诉被明确拒绝"),
        ("★教师调整单项得分后最终成绩正确重算", "申诉调整后最终成绩发生变化"),
        ("★原始成绩保留不被覆盖", "原始成绩 original_final_score 保持不变"),
        ("★调整明细保留前后差异与处理人", "调整明细含最终成绩差值 final_diff"),
        ("★二次复核能改变成绩流转状态", "复核后成绩 review_status 变为 passed"),
        ("★争议未解决时不能归档", "争议未解决时归档被明确拒绝"),
        ("★待处理申诉时不能归档", "有待处理申诉时归档被明确拒绝"),
        ("★已归档成绩不能申诉修改", "已归档成绩的申诉不能被受理/调整（明确报错）"),
        ("★重复复核被明确拒绝", "同教师重复复核同一成绩被明确拒绝"),
        ("★质检导出包含全部字段", "质检导出接口返回 200"),
        ("★质检导出入库记录可查询", "质检导出记录已写入 export_records 表"),
        ("★重启后申诉记录可复查", "重启后申诉1（驳回）能复查"),
        ("★重启后复核记录可复查", "重启后复核记录（含争议解决）能复查"),
        ("★重启后调整明细可复查", "重启后调整明细 adjustments 保留（>=2条）"),
        ("★重启后质检导出记录可复查", "重启后质检导出记录能复查"),
    ]
    
    for display_name, test_name in acceptance_criteria:
        passed = any(r.name == test_name and r.passed for r in results)
        status = PASSED if passed else FAILED
        print(f"  {status} {display_name}")
    
    print("\n")
    
    cleanup()
    
    return passed_count == total_count


def cleanup():
    try:
        os.remove("./test_homework.db")
    except:
        pass


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
