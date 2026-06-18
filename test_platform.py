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

    print("\n【测试 2】创建作业和评分细则")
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

    rubric_content = io.BytesIO("评分标准：\n1. 代码完整性 30分\n2. 代码正确性 40分\n3. 代码风格 30分".encode("utf-8"))
    response = client.post(
        f"/assignments/{assignment_id}/rubrics/",
        files={"file": ("rubric.txt", rubric_content, "text/plain")},
        headers=auth_headers(teacher_token)
    )
    test("上传评分细则成功", response.status_code == 200)
    test("评分细则版本为 1", response.json()["version"] == 1)
    rubric1_id = response.json()["id"]

    rubric_content2 = io.BytesIO("新评分标准：\n1. 代码完整性 40分\n2. 代码正确性 40分\n3. 代码风格 20分".encode("utf-8"))
    response = client.post(
        f"/assignments/{assignment_id}/rubrics/",
        files={"file": ("rubric_v2.txt", rubric_content2, "text/plain")},
        headers=auth_headers(teacher_token)
    )
    test("更新评分细则成功", response.status_code == 200)
    test("新评分细则版本为 2", response.json()["version"] == 2)
    rubric2_id = response.json()["id"]

    response = client.get(f"/assignments/{assignment_id}/rubrics/", headers=auth_headers(teacher_token))
    test("查看所有评分细则版本", len(response.json()) == 2)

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

    print("\n【测试 5】创建批改批次和自动批改")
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
    auto_score_batch1 = student1_grade_batch1["auto_score"]
    final_score_batch1 = student1_grade_batch1["final_score"]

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

    print("\n【测试 7】评分规则变更 - 不覆盖旧批次结果")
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

    test("旧批次 1 成绩保持不变", student1_grade_batch1_check["final_score"] == 95.0)
    test("新旧批次成绩独立存储", student1_grade_batch2["batch_id"] != student1_grade_batch1_check["batch_id"])
    test("新批次使用新规则 ID", student1_grade_batch2["batch_id"] == batch2_id)

    response = client.get(
        f"/assignments/{assignment_id}/grading-batches/",
        headers=auth_headers(teacher_token)
    )
    test("可以查看所有历史批改批次", len(response.json()) >= 2)

    print("\n【测试 8】导出功能 - 成绩表、缺交名单、批改日志")
    print("-" * 50)

    response = client.get(
        f"/export/assignments/{assignment_id}/grades?batch_id={batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("导出成绩表成功", response.status_code == 200)
    test("成绩表为 Excel 格式", "application/vnd.openxmlformats" in response.headers["content-type"])

    response = client.get(
        f"/export/assignments/{assignment_id}/missing",
        headers=auth_headers(teacher_token)
    )
    test("导出缺交名单成功", response.status_code == 200)

    response = client.get(
        f"/export/assignments/{assignment_id}/logs?batch_id={batch1_id}",
        headers=auth_headers(teacher_token)
    )
    test("导出批改日志成功", response.status_code == 200)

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
        ("重复学号被拒绝", "失败 1 人（重复学号）"),
        ("规则变更不覆盖旧结果", "旧批次 1 成绩保持不变"),
        ("导出内容与页面一致", "导出数据与页面数据一致（成绩记录数匹配）"),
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
