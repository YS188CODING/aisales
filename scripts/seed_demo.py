"""Demo data: a fictional industrial supplier, dated relative to today so the demo always looks current.

    DEMO_MODE=1 DATABASE_URL=sqlite:///./demo.db python -m scripts.seed_demo --reset

People (password demo1234):
  林晓 Lin Xiao  lin@demo.com     sales, East China. Strong current business, few new customers.
  周磊 Zhou Lei  zhou@demo.com    sales, East China. Hunter: many new-customer leads, nothing at 90 yet.
  阮文海 Nguyen  nguyen@demo.com  sales, South-East Asia. A lead stuck past 45 days, one churned customer.
  陈主管 Chen    chen@demo.com    manager of East China (Lin, Zhou).
  王总 Wang      admin@demo.com   sales director / admin.
All companies and people are fictional.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import Session, SQLModel, select  # noqa: E402

from aisales.auth import hash_password  # noqa: E402
from aisales.config import get_settings  # noqa: E402
from aisales.db import engine, init_db  # noqa: E402
from aisales.domain.customers import customer_code, lead_code, norm_name  # noqa: E402
from aisales.models import (Contact, Customer, ErpOrder, Lead, StageLog, Target, User,  # noqa: E402
                            Visit)

TODAY = date.today()
NOW = datetime.now(timezone.utc)
MON = TODAY - timedelta(days=TODAY.weekday())


def ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


# gate fields filled when a lead has reached a stage
FILL = {
    "60": {"annual_volume": "年用量约 20 万卷", "decision_process": "采购经理推荐，厂长拍板", "payment_terms": "月结 45 天",
           "installed_qty": 3, "drawing": True, "test_conclusion": "通过 PASS"},
    "90": {"logistics": "送货上门", "invoice_type": "增值税专票 VAT special", "prepayment": "30% 预付",
           "lead_time": "下单后 15 天", "test_report": "TR-2611-018"},
    "100": {"is_repurchase": True, "consumables_order": "月度耗材框架单"},
}


def main(reset: bool) -> None:
    cfg = get_settings()
    if reset:
        SQLModel.metadata.drop_all(engine)
    init_db()
    with Session(engine) as s:
        if s.exec(select(User)).first():
            print("Data already there. Use --reset to start over.")
            return
        pw = hash_password("demo1234")
        U = {}
        for key, email, name, role, team in [
            ("lin", "lin@demo.com", "林晓", "SALES", "华东"), ("zhou", "zhou@demo.com", "周磊", "SALES", "华东"),
            ("nguyen", "nguyen@demo.com", "阮文海", "SALES", "东南亚"), ("chen", "chen@demo.com", "陈主管", "MANAGER", "华东"),
            ("admin", "admin@demo.com", "王总", "ADMIN", "总部")]:
            U[key] = User(email=email, name=name, role=role, team=team, password_hash=pw, lang="zh")
            s.add(U[key])
        s.flush()

        def cust(name, owner=None, country="CN", industry=None, need=None, source="MANUAL", created=60, **kw):
            c = Customer(name=name, name_norm=norm_name(name), code=customer_code(s), country=country,
                         industry=industry, need=need, source=source, owner_id=U[owner].id if owner else None,
                         team=U[owner].team if owner else None, created_at=ago(created), **kw)
            s.add(c)
            s.flush()
            return c

        def contact(c, name, title=None, role=None, phone=None, motivator=None):
            s.add(Contact(customer_id=c.id, name=name, title=title, role=role, phone=phone, motivator=motivator))

        def lead(c, owner, stage, name, detail, amount=None, currency="CNY", bu="LABEL", contact_name=None,
                 days_in_stage=10, step_days=20, origin="NEW_CUSTOMER", extra=None, status="OPEN", lost=None):
            codes = cfg.stage_codes
            idx = codes.index(stage)
            fields = {}
            for st in codes[1:idx + 1]:
                fields.update(FILL.get(st, {}))
            fields.update(extra or {})
            created = days_in_stage + step_days * idx
            l = Lead(code=lead_code(s, cfg, bu), customer_id=c.id, owner_id=U[owner].id, business_unit=bu,
                     origin=origin, stage=stage, stage_entered_at=ago(days_in_stage), name=name, detail=detail,
                     contact_name=contact_name, amount=amount, currency=currency, created_by=U[owner].id,
                     created_at=ago(created), updated_at=ago(days_in_stage), status=status)
            l.set_fields({k: v for k, v in fields.items() if v is not None})
            if lost:
                l.lost_reason, l.lost_note = lost
            s.add(l)
            s.flush()
            for i in range(1, idx + 1):            # stage history, with the real owner
                s.add(StageLog(lead_id=l.id, from_stage=codes[i - 1], to_stage=codes[i], actor_id=U[owner].id,
                               note="演示数据", at=ago(created - step_days * i)))
            if status == "LOST":
                s.add(StageLog(lead_id=l.id, from_stage=stage, to_stage="LOST", actor_id=U[owner].id,
                               note=f"{lost[0]} {lost[1]}", at=ago(days_in_stage)))
            return l

        def visit(owner, c, day, tm, purpose, l=None, checkin=None, **rec):
            v = Visit(owner_id=U[owner].id, customer_id=c.id, lead_id=l.id if l else None, plan_date=day,
                      plan_time=tm, purpose=purpose, created_at=ago(10))
            if checkin is not None:
                v.checkin_at = datetime.combine(day, time(1, 30), tzinfo=timezone.utc)
                v.checkin_distance_m = checkin
            if rec:
                v.recorded_at = datetime.combine(day, time(8, 0), tzinfo=timezone.utc)
                for k, val in rec.items():
                    setattr(v, k, val)
            s.add(v)
            return v

        def order(c, no, days, amount, paid, due_in, currency="CNY", l=None):
            s.add(ErpOrder(order_no=no, customer_id=c.id, lead_id=l.id if l else None, order_date=TODAY - timedelta(days=days),
                           amount=amount, currency=currency, paid_amount=paid,
                           due_date=TODAY - timedelta(days=days) + timedelta(days=due_in)))

        # ---------------- 林晓: strong current business, few new customers ----------------
        jk = cust("上海晶科标签有限公司", "lin", industry="电子", lat=31.2304, lng=121.4737, created=400,
                  need="电子产品标签，年度框架", profile="老客户，年度框架；竞品艾利在报价")
        contact(jk, "王经理", "采购经理", "DECISION", "138 0000 1001", "价格稳定、交期准")
        contact(jk, "李工", "工艺工程师", "INFLUENCER", None, "良率")
        jk1 = lead(jk, "lin", "100", "晶科 2026 年度框架续签", "年度框架续签，量 2 万㎡，预付 30% 已确认；每月耗材跟单",
                   amount=1_200_000, contact_name="王经理", days_in_stage=60, step_days=30, origin="NEW_PROJECT")
        jk2 = lead(jk, "lin", "60", "晶科新产线防伪标签", "新产线要防伪标签，年用量 30 万张，测试已通过，在谈价格；竞品艾利报价低 5%",
                   amount=360_000, contact_name="李工", days_in_stage=12, origin="NEW_PROJECT",
                   extra={"payment_terms": "月结 60 天（客户要求）"})
        rh = cust("苏州瑞和标签", "lin", industry="包装", created=300, need="耐高温标签")
        contact(rh, "张总", "总经理", "DECISION")
        rh1 = lead(rh, "lin", "90", "瑞和耐高温标签首单", "首批耐高温标签 5 万张已下单，跟首单回款",
                   amount=280_000, contact_name="张总", days_in_stage=20, origin="NEW_CUSTOMER")
        hd = cust("宁波海达电子", "lin", industry="电子", created=15, need="FPC 制程保护膜")
        contact(hd, "陈采购", "采购")
        hd1 = lead(hd, "lin", "START", "海达 FPC 保护膜", "FPC 制程保护膜，月用量约 5000㎡，客户想先看样品", amount=150_000,
                   days_in_stage=6)
        jm = cust("杭州景明包装", "lin", industry="医药", created=20, need="医药瓶标，想换供应商")
        # ERP: Lin's revenue and one overdue payment
        order(jk, "SO-2611-0101", 32, 420_000, 420_000, 45, l=jk1)
        order(jk, "SO-2612-0003", 2, 380_000, 0, 45, l=jk1)
        order(rh, "SO-2611-0150", 70, 100_000, 0, 45, l=rh1)          # overdue 25 days
        order(jk, "SO-2603-0012", 270, 900_000, 900_000, 45)

        # ---------------- 周磊: hunter, many new-customer leads ----------------
        yl = cust("东莞永联科技", "zhou", industry="电子", created=50, need="UV 固化灯替换")
        contact(yl, "刘工", "设备主管", "INFLUENCER")
        yl1 = lead(yl, "zhou", "30", "永联 UV 固化灯替换", "两条线 UV 固化灯替换，已寄样测能量，等测试结果", amount=180_000,
                   bu="UV", contact_name="刘工", days_in_stage=9)
        gg = cust("深圳光谷电子", "zhou", industry="电子", created=70, need="线路板标签")
        contact(gg, "赵经理", "采购经理", "DECISION")
        gg1 = lead(gg, "zhou", "60", "光谷线路板标签", "线路板标签测试通过，年用量 50 万张，客户要单价降到 0.18 元，交期要 10 天",
                   amount=420_000, contact_name="赵经理", days_in_stage=18)
        lt = cust("无锡蓝天医疗器械", "zhou", industry="医药", created=10, need="输液袋标签")
        lead(lt, "zhou", "START", "蓝天输液袋标签", "输液袋标签，要过医疗认证，先寄样", days_in_stage=4)
        kd = cust("合肥科达线缆", "zhou", industry="线缆", created=110, need="线缆标识")
        contact(kd, "孙主任", "技术部")
        kd1 = lead(kd, "zhou", "30", "科达线缆标识", "线缆标识打样已寄，客户一直没回测试结果", amount=90_000,
                   contact_name="孙主任", days_in_stage=52)
        hy = cust("厦门海韵包装", "zhou", industry="包装", created=8, need="软包装 UV 油墨固化")
        lead(hy, "zhou", "START", "海韵软包装 UV", "软包装印刷想上 UV 固化，现在用的是热风", bu="UV", days_in_stage=3)
        xm = cust("昆山新铭五金", "zhou", industry="五金", created=90)
        lead(xm, "zhou", "30", "新铭铭牌标签", "铭牌标签，客户最后选了更便宜的", amount=60_000, days_in_stage=15,
             status="LOST", lost=("价格 PRICE", "竞品便宜 12%"))
        cust("福州恒达印刷", "zhou", industry="印刷", created=5, need="标签机配套耗材")

        # ---------------- 阮文海: South-East Asia ----------------
        sg = cust("Saigon Pack Co.", "nguyen", country="VN", industry="包装", created=500)
        contact(sg, "Mr. Tran", "Purchasing", "DECISION")
        sg1 = lead(sg, "nguyen", "100", "Saigon Pack 年度复购", "年度复购，月度耗材订单稳定", amount=95_000, currency="USD",
                   contact_name="Mr. Tran", days_in_stage=90, step_days=30, origin="NEW_PROJECT")
        hn = cust("Hanoi Light JSC", "nguyen", country="VN", industry="设备", created=150)
        contact(hn, "Ms. Lan", "Engineering", "INFLUENCER")
        hn1 = lead(hn, "nguyen", "60", "Hanoi Light UV 系统", "UV 固化系统，测试通过，客户在内部审批预算", amount=60_000,
                   currency="USD", bu="UV", contact_name="Ms. Lan", days_in_stage=58)
        cust("Bangkok Print Co.", "nguyen", country="TH", industry="印刷", created=12, need="标签印刷 UV 升级")
        star = cust("Star Label Thailand", "nguyen", country="TH", industry="标签", created=600)
        star.churned_at, star.churn_reason, star.exit_note = ago(40), "竞品 COMPETITOR", "被本地供应商低价抢走"
        order(sg, "SO-2611-0201", 25, 30_000, 30_000, 30, currency="USD", l=sg1)
        order(sg, "SO-2612-0010", 1, 28_000, 0, 30, currency="USD", l=sg1)

        # ---------------- 公海 and an invalid one ----------------
        cust("越南大同包装", None, country="VN", industry="包装", need="软包装想上 UV 固化", source="EXHIBITION", created=3)
        cust("佛山美标印务", None, industry="印刷", need="官网留言：问标签价格", source="WEBSITE", created=2)
        cust("青岛海纳化工", None, industry="化工", need="市场部线索：化工桶标签", source="MARKETING", created=6)
        bad = cust("上海晶科标签（重复录入）", "lin", created=30)
        bad.invalid_at, bad.invalid_reason, bad.exit_note = ago(25), "重复 DUPLICATE", "和上海晶科是同一家"

        # ---------------- visits: this week, plan and record side by side ----------------
        visit("lin", jk, MON, "09:30", "确认年用量与预付比例", jk1, checkin=120,
              company_update="二厂 3 月投产，标签月用量从 40 万涨到 120 万", people_update="采购换王经理（支持）",
              price_update="单价维持，预付 30%", cust_commit="年度框架续签，量 2 万㎡，预付 30%", our_commit="下周出年度报价",
              next_who="林晓", next_date=TODAY + timedelta(days=7), next_what="出年度框架报价")
        visit("lin", jk, MON + timedelta(days=1), "14:00", "新产线防伪标签谈价", jk2, checkin=80,
              price_update="竞品艾利报价低 5%", cust_commit="良率数据达标就谈单价", our_commit="补良率数据，降 3% 方案",
              next_dept="商务", next_who="赵敏", next_date=TODAY + timedelta(days=2), next_what="商务按 2 万㎡ 出年度框架价，账期争 45 天",
              support_type="QUOTE", support_who="商务·赵敏", support_what="出降价 3% 的报价单")
        visit("lin", hd, TODAY, "10:00", "送样，问清月用量", hd1)
        visit("lin", jm, TODAY + timedelta(days=1), "15:00", "第一次拜访，了解现有供应商")
        visit("zhou", yl, MON + timedelta(days=2), "10:00", "催测试结果", yl1, checkin=60,
              cust_commit="周五前给 3 卷试样上机，下周一给结果", our_commit="周三前出 45 天账期报价",
              next_who="周磊", next_date=TODAY - timedelta(days=1), next_what="电话确认试样上机时间")
        visit("zhou", gg, TODAY, "14:00", "谈单价和交期", gg1, checkin=950)
        visit("zhou", lt, TODAY + timedelta(days=1), "09:30", "寄样后跟进")
        visit("nguyen", hn, MON - timedelta(days=9), "10:00", "预算审批进度", hn1,
              people_update="新来的财务总监要重新审批", cust_commit="月底前给审批结果",
              next_who="阮文海", next_date=TODAY - timedelta(days=4), next_what="约财务总监一起开会")
        visit("nguyen", sg, TODAY + timedelta(days=2), "10:00", "季度复购回顾", sg1)

        # ---------------- targets ----------------
        y, m = TODAY.year, TODAY.month
        for key, year_t in (("lin", 3_000_000), ("zhou", 2_000_000), ("nguyen", 1_500_000)):
            s.add(Target(year=y, user_id=U[key].id, amount=year_t))
            s.add(Target(year=y, month=m, user_id=U[key].id, amount=round(year_t / 12)))
        s.add(Target(year=y, amount=8_000_000))
        s.add(Target(year=y, month=m, amount=round(8_000_000 / 12)))
        s.commit()
        print("Demo data ready: 5 people, 24 customers, 16 leads, 9 visits. Password: demo1234")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="drop all tables first")
    main(ap.parse_args().reset)
