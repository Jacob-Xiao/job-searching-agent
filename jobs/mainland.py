"""Reviewed navigation destinations. No URL is supplied by user input."""

BOARDS = {
    "BoschGroup": ("博世", "制造与汽车"),
    "aecom2": ("AECOM", "工程咨询"),
    "AbbVie": ("艾伯维", "医药"),
    "WesternDigital": ("西部数据", "存储与制造"),
    "InterIKEAGroup": ("Inter IKEA", "家居与供应链"),
    "HMGroup": ("H&M", "零售"),
    "Ubisoft2": ("育碧", "游戏"),
}
PUBLIC = [
    (
        "全国",
        "V2EX · 酷工作",
        "https://www.v2ex.com/go/jobs",
        "社区信息 · 请核实招聘方与薪资",
    ),
    (
        "北京",
        "北京市国资委 · 国企招聘",
        "https://gzw.beijing.gov.cn/yggq/gqzp/index.html",
        "公告目录 · 部分需打开微信",
    ),
    (
        "广州",
        "广州市人社局 · 四季度招聘会",
        "https://rsj.gz.gov.cn/ywzt/ldgx/ldlscjg/jy/content/post_11033305.html",
        "2026 年第四季度活动计划",
    ),
    (
        "全国",
        "国家大学生就业服务平台",
        "https://www.ncss.cn/student/jobs/index.html",
        "校园招聘",
    ),
    ("全国", "国聘", "https://www.iguopin.com/", "央国企与社会招聘"),
    ("全国", "中智招聘", "https://www.ciiczhaopin.com/index", "央国企招聘"),
    (
        "北京",
        "就业在北京",
        "https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202610/t20261004_4890202.html",
        "京通岗位服务指南",
    ),
    (
        "上海",
        "上海公共就业招聘",
        "https://rsj.sh.gov.cn/tfwqd_17754/20220310/t0035_1406309.html",
        "个人求职操作指南",
    ),
    (
        "上海",
        "闵行招聘周报",
        "https://www.shanghai.gov.cn/nw17239/20261221/b2799e17bb7c4eeea8c8f637a9a40c2a.html",
        "12 月 21 日公告 · 需复核时效",
    ),
    ("杭州", "杭州人才网", "https://www.hzrc.com/", "杭州本地岗位"),
]
DOMESTIC = [
    (
        "企业",
        "中国银行",
        "https://www.bankofchina.com/aboutboc/bi4/",
        "金融 · 招聘公告及报名要求",
    ),
    ("社招", "百度", "https://talent.baidu.com/jobs/social", "互联网与人工智能"),
    ("社招", "腾讯", "https://careers.tencent.com/", "互联网与游戏"),
    ("企业", "阿里巴巴", "https://talent.alibaba.com/", "电商与云计算"),
    ("企业", "华为", "https://career.huawei.com/cn", "通信与制造"),
    ("企业", "小米", "https://hr.xiaomi.com/", "消费电子与汽车"),
    ("校招", "京东", "https://campus.jd.com/", "零售与物流"),
    ("企业", "顺丰", "https://hr.sf-express.com/index.jsp", "物流与供应链"),
]
EMPLOYERS = [
    ("企业", name, "https://careers.smartrecruiters.com/" + slug, sector)
    for slug, (name, sector) in BOARDS.items()
]
