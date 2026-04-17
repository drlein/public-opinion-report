from app.ingest.matcher import CompanyWatch, match_companies


def test_match_companies():
    companies = [
        CompanyWatch(id=1, company_name="贵州永安电机有限公司", aliases=["永安电机"]),
        CompanyWatch(id=2, company_name="贵州微芯科技有限公司", aliases=["微芯科技"]),
    ]
    text = "今日贵州永安电机有限公司发布新品，微芯科技参与合作。"
    result = match_companies(text, companies)
    assert len(result) == 2
