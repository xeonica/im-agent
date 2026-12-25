from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.model import recon_charge as rc
from imagent.model import residential_sale as rs


def test_per_member_bands():
    assert rc.per_member_charge(8000) == 0
    assert rc.per_member_charge(13000) == 500            # (1.3억-8천)×10%
    assert rc.per_member_charge(18000) == 1500
    assert rc.per_member_charge(23000) == 3000
    assert rc.per_member_charge(28000) == 5000
    assert rc.per_member_charge(30000) == 6000           # 5천 + 2천×50%


def _deal(**a):
    d = Deal()
    d.add_source(Source(id="USER_INPUT", title="입력", method="human"))
    for k, v in a.items():
        d.set(f"assumptions.{k}", Fact(v, None, "USER_INPUT", None, "human"))
    return d


def test_recon_only_for_reconstruction():
    d = _deal(project_kind="도시정비형 재개발")
    assert rc.apply(d) is None and "recon_charge" not in d.tables
    d = _deal(project_kind="재건축", recon_end_value=3000, recon_start_value=1800, recon_normal_rise=200,
              recon_dev_cost=600, recon_members=200)
    total = rc.apply(d)
    # 1인당 이익 = (3000-2600)/200 억 = 2억 = 20000만원 → 1500 + 2000×30% = 2100만원
    assert d.val("recon.charge_per_member") == 2100 and abs(total - 42.0) < 1e-9
    d = _deal(project_kind="재건축")
    rc.apply(d)
    assert d.tables["recon_charge"]["rows"][0]["value"].is_blank
    assert any("재건축부담금 입력 빈칸" in r["reason"] for r in d.review)


def test_sale_vat_on_large_and_comm():
    base = dict(site_area_m2=10000, far_pct=600, below_ratio_pct=50, resi_share_pct=80, resi_sale_ratio_pct=130,
                comm_sale_ratio_pct=100, resi_price_ppy=5000, comm_price_ppy=4000, land_cost=3000, acq_tax_pct=4.6,
                construction_ppy=1000, design_pct=5, other_soft_pct=5, sales_cost_pct=3, equity=500, pf_loan=4000,
                pf_rate_pct=6, pf_fee_pct=2, construction_months=36, sale_start_month=3, initial_sale_pct=60,
                deposit_pct=10, middle_pct=60)
    r0 = rs.compute(dict(base))
    assert r0["vat_deducted"] == 0 and abs(r0["revenue"] - r0["gross_sale"]) < 1e-9
    r1 = rs.compute(dict(base, bldg_ratio_pct=50, resi_large_share_pct=40))
    exp = (r1["gross_sale"] - (r0["rev_comm"])) * 0.4 * 0.5 * 0.1 / 1.1 + r0["rev_comm"] * 0.5 * 0.1 / 1.1
    assert abs(r1["vat_deducted"] - exp) < 1e-6 and r1["revenue"] < r0["revenue"]
    assert r1["checks"]["수금 합계 = 분양수입"] == 0
