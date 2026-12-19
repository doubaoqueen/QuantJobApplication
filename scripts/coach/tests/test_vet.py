#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vet.py 的离线测试（零依赖）。运行：python -m unittest discover scripts/coach/tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vet  # noqa: E402


def profile(**overrides):
    """完全虚构的测试画像：地名和数字不代表任何真实的人。"""
    p = {
        "education": {"hard_filters": ["硕士", "博士", "研究生", "985", "211"]},
        "location": {"current_city": "示例市", "relocate": True},
        "lines": {"A": {"name": "A", "weight": 0.7}, "B": {"name": "B", "weight": 0.3}},
        "salary_floor": 8000,
        "salary_acceptable": 7000,
    }
    p.update(overrides)
    return p


PROFILE = profile()
# 学历低于岗位常见硬性要求的画像：连单写的「本科」也算红灯
NO_DEGREE = profile(education={"hard_filters": ["本科", "本科及以上", "统招本科", "全日制本科", "学位证"]})


def job(**kw):
    base = {"title": "数据开发", "company": "某公司", "city": "示例市", "salary": "10-15K",
            "education_req": "本科", "experience_req": "经验不限", "line": "A",
            "jd_text": "", "company_type": None}
    base.update(kw)
    return base


def flags(result, level=None):
    return [f["text"] for f in result["flags"] if level is None or f["level"] == level]


class SalaryParsing(unittest.TestCase):
    def test_month_range(self):
        s = vet.parse_salary("4-6K")
        self.assertEqual((s["lo"], s["hi"], s["unit"]), (4.0, 6.0, "month"))

    def test_daily_range(self):
        s = vet.parse_salary("250-300元/天")
        self.assertAlmostEqual(s["lo"], 5.4375)
        self.assertAlmostEqual(s["hi"], 6.525)
        self.assertEqual(s["unit"], "day")

    def test_months_bonus(self):
        s = vet.parse_salary("15-30K·14薪")
        self.assertAlmostEqual(s["lo"], 17.5)
        self.assertAlmostEqual(s["hi"], 35.0)
        self.assertEqual(s["months"], 14)

    def test_annual(self):
        s = vet.parse_salary("25-35万/年")
        self.assertAlmostEqual(s["lo"], 250 / 12)
        self.assertEqual(s["unit"], "year")

    def test_plain_yuan(self):
        s = vet.parse_salary("6000-9000元")
        self.assertEqual((s["lo"], s["hi"]), (6.0, 9.0))

    def test_negotiable(self):
        self.assertIsNone(vet.parse_salary("面议"))


class SalaryRules(unittest.TestCase):
    def test_lower_bound_below_floor_is_yellow(self):
        r = vet.vet_job(job(salary="6-9K"), PROFILE)
        self.assertEqual(r["light"], "yellow")
        self.assertTrue(any("起薪" in t for t in flags(r)))

    def test_salary_above_floor_ok(self):
        r = vet.vet_job(job(salary="10-15K"), PROFILE)
        self.assertEqual(r["light"], "green")

    def test_upper_bound_below_acceptable_is_red(self):
        r = vet.vet_job(job(salary="5-6K"), PROFILE)
        self.assertEqual(r["light"], "red")

    def test_daily_pay_not_red(self):
        r = vet.vet_job(job(title="数据开发实习生", salary="300-400元/天"), PROFILE)
        self.assertNotEqual(r["light"], "red")
        texts = flags(r)
        self.assertTrue(any("日薪" in t for t in texts))
        self.assertTrue(any("实习" in t for t in texts))
        self.assertFalse(any(f["level"] == "red" and "薪" in f["text"] for f in r["flags"]))


class EducationRules(unittest.TestCase):
    def test_bare_bachelor_is_hard_filter(self):
        r = vet.vet_job(job(education_req="本科"), NO_DEGREE)
        self.assertEqual(r["light"], "red")
        self.assertTrue(any("本科" in t for t in flags(r, "red")))

    def test_bachelor_plus_is_not_duplicated(self):
        r = vet.vet_job(job(education_req="本科及以上"), NO_DEGREE)
        reds = [f for f in r["flags"] if f["level"] == "red"]
        self.assertEqual(len(reds), 1)
        self.assertIn("本科及以上", reds[0]["text"])

    def test_friendly_education_scores(self):
        r = vet.vet_job(job(education_req="大专及以上"), PROFILE)
        self.assertEqual(r["light"], "green")
        self.assertTrue(any("学历要求友好" in t for t in flags(r)))

    def test_hard_filters_come_only_from_profile(self):
        # 同一份 JD，画像不同结论就不同：红线词只认 profile.json 里写的，代码里不内置任何学历假设
        self.assertEqual(vet.vet_job(job(education_req="本科及以上"), PROFILE)["light"], "green")
        r = vet.vet_job(job(education_req="硕士及以上"), PROFILE)
        self.assertEqual(r["light"], "red")
        self.assertTrue(any("硕士" in t for t in flags(r, "red")))


class ExperienceRules(unittest.TestCase):
    def test_one_to_three_years_is_not_friendly(self):
        r = vet.vet_job(job(experience_req="1-3年"), PROFILE)
        self.assertTrue(any("1 年以上经验" in t for t in flags(r)))
        self.assertEqual(r["light"], "yellow")

    def test_fresh_graduate_is_friendly(self):
        r = vet.vet_job(job(experience_req="经验不限"), PROFILE)
        self.assertTrue(any("经验要求友好" in t for t in flags(r)))

    def test_experienced_user_meets_requirement(self):
        r = vet.vet_job(job(experience_req="1-3年"), profile(experience_years=3))
        self.assertEqual(r["light"], "green")
        self.assertTrue(any("你有 3 年" in t for t in flags(r)))

    def test_experienced_user_falls_short(self):
        r = vet.vet_job(job(experience_req="3-5年"), profile(experience_years=2))
        self.assertEqual(r["light"], "yellow")
        self.assertTrue(any("你目前 2 年" in t for t in flags(r)))


class LineDetection(unittest.TestCase):
    def test_default_keywords(self):
        self.assertEqual(vet.detect_line("数据开发工程师"), "A")
        self.assertEqual(vet.detect_line("Java后端开发"), "B")
        self.assertIsNone(vet.detect_line("行政专员"))

    def test_keywords_from_profile(self):
        lines = {"A": {"name": "A", "keywords": ["前端", "Vue"]}, "B": {"name": "B", "keywords": ["产品"]}}
        self.assertEqual(vet.detect_line("高级前端工程师", "", lines), "A")
        self.assertEqual(vet.detect_line("产品经理", "", lines), "B")
        self.assertIsNone(vet.detect_line("数据开发工程师", "", lines))

    def test_two_lines_match_is_both(self):
        self.assertEqual(vet.detect_line("大数据平台 Java 开发"), "both")


class TolerantProfile(unittest.TestCase):
    """画像缺字段或写了 null，打分不能崩；缺的按脚本默认值处理。"""

    def test_null_salary_floor_uses_default(self):
        r = vet.vet_job(job(salary="10-15K"), profile(salary_floor=None, salary_acceptable=None))
        self.assertTrue(any("达标" in t for t in flags(r, "ok")), flags(r))   # 默认底线 5000

    def test_empty_profile_does_not_crash(self):
        r = vet.vet_job(job(), {})
        self.assertIn(r["light"], ("green", "yellow", "red"))

    def test_null_sections_do_not_crash(self):
        r = vet.vet_job(job(), profile(lines=None, location=None, education=None))
        self.assertTrue(any("未识别" in t for t in flags(r)), flags(r))


if __name__ == "__main__":
    unittest.main()
