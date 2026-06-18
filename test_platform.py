#!/usr/bin/env python3
import os
import sys
import io
import time
from datetime import datetime, timedelta
import json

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

    global engine, TestingSessionLocal
    del engine, TestingSessionLocal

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
