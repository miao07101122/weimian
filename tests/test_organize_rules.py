"""整理提示词的硬性规则（12-02 t5c 参考几个开源记忆项目改写后）一条都不能丢。"""
from weimian_memory import organize as org

NAMES = {"ai_name": "阿澈", "user_name": "小满"}


def rules():
    return org.RULES.format(**NAMES)


def test_hard_rules_kept():
    r = rules()
    for must in ["发生了什么、她什么态度、我怎么回、最后怎么样", "原话全交给 evidence", "正文不复述原话",
                 "极少数真正是这件事核心的一句", "必须一字不差", "错别字、拿不准的词", "不猜意思",
                 "不复述我的长回复", "不写分析，不写总结腔", "一份稿只写一件事", "100~300 字"]:
        assert must in r, must


def test_absorbed_rules_present():
    r = rules()
    for must in ["遇到纠正，只写她说了什么、最终采用了哪个说法", "不能弄反", "原话里明说了才写", "不给她贴原话没有的情绪标签",
                 "最短提示", "会议纪要式标题", "零碎的一两句插话", "第一次提到时写清它叫什么"]:
        assert must in r, must


def test_rules_format_cleanly():
    r = rules()
    assert "{ai_name}" not in r and "{user_name}" not in r and '{"events": []}' in r
    assert r.index("## 切分") < r.index("## 正文") < r.index("## 输出")


def test_anti_ledger_rules():
    """12-02 t5d：阿澈拒稿的一大原因是流水账；一稿一事、纠正叙述、复述盘点再收紧。"""
    r = rules()
    for must in ["宁可漏掉小事，不写流水账", "几点起床", "压成一句总览", "一件都挑不出就返回",
                 "说不清就是流水账，放弃这条", "短稿比凑字好", "日程汇报和状态更新本身不算事",
                 "「和」「、」", "也单独成条", "停在她的反应上",
                 "一项都不列", "连这一句也可以省"]:
        assert must in r, must
    assert r.count('{"events": []}') >= 2
    # 防流水账放在切分一节（先挑再写），不在输出一节
    assert r.index("## 切分") < r.index("宁可漏掉小事") < r.index("## 正文")


def test_correction_rule_positive():
    """12-02 t5i：纠正规则改成正面指令，提示词里不再列禁词，禁词只留在硬检查表面网。"""
    r = rules()
    assert "遇到纠正，只写她说了什么、最终采用了哪个说法" in r
    for gone in ["被她纠正了", "我认了这口锅", "我记成了", "我收回", "我改口", "我认错", "我以为…结果", "她立刻纠正", "不写我怎么认"]:
        assert gone not in r, gone
    # 盘点收尾那条保持原样
    assert "今晚她纠正了我几次" in r
