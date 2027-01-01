"""探针生成器测试 (RED→GREEN 纪律)."""

import pytest

from effective_context_lab.probes import (
    NIAHConfig,
    generate_needle_in_haystack,
    generate_question,
    expected_answer,
    needle_position,
)


class TestNeedlePosition:
    def test_position_frac_0_is_beginning(self):
        assert needle_position(4096, 0.0) == 1

    def test_position_frac_05_is_middle(self):
        pos = needle_position(4096, 0.5)
        assert 1800 <= pos <= 2200

    def test_position_frac_1_is_end(self):
        assert needle_position(4096, 1.0) == 4094

    def test_invalid_frac_raises(self):
        with pytest.raises(ValueError):
            needle_position(4096, 1.5)


class TestGenerateNeedleInHaystack:
    def test_generates_context(self):
        cfg = NIAHConfig(seq_len=4096, position_frac=0.5, seed=1)
        context, needles, actual_len = generate_needle_in_haystack(cfg)
        assert len(context) > 0
        assert len(needles) == 1
        assert actual_len >= 1000  # 至少千级 token

    def test_needle_contains_subject_and_value(self):
        cfg = NIAHConfig(seq_len=1024, needle_subject="the capital of France", needle_value="Paris", seed=2)
        context, needles, _ = generate_needle_in_haystack(cfg)
        assert "Paris" in context
        assert "France" in context

    def test_multi_needle_creates_multiple(self):
        cfg = NIAHConfig(seq_len=2048, num_needles=3, task="multi_needle", seed=3)
        context, needles, _ = generate_needle_in_haystack(cfg)
        assert len(needles) == 3
        for n in needles:
            assert n.subject in context or n.value in context

    def test_reproducible_with_seed(self):
        cfg1 = NIAHConfig(seq_len=2048, seed=42)
        cfg2 = NIAHConfig(seq_len=2048, seed=42)
        ctx1, _, _ = generate_needle_in_haystack(cfg1)
        ctx2, _, _ = generate_needle_in_haystack(cfg2)
        assert ctx1 == ctx2

    def test_different_seed_differs(self):
        cfg1 = NIAHConfig(seq_len=2048, seed=1)
        cfg2 = NIAHConfig(seq_len=2048, seed=999)
        ctx1, _, _ = generate_needle_in_haystack(cfg1)
        ctx2, _, _ = generate_needle_in_haystack(cfg2)
        assert ctx1 != ctx2

    def test_multi_choice_task_generates_options(self):
        cfg = NIAHConfig(seq_len=1024, task="multi_choice", seed=4)
        context, needles, _ = generate_needle_in_haystack(cfg)
        assert "Choices:" in context
        assert len(needles) == 1

    def test_variable_tracking_task_generates_timestamps(self):
        cfg = NIAHConfig(seq_len=1024, task="variable_tracking", num_variables=4, num_assignments=3, seed=42)
        context, needles, _ = generate_needle_in_haystack(cfg)
        # 时间戳应存在
        assert "(t=" in context
        # 针应指向最后一个变量
        assert needles[0].subject == "variable 4"
        # 值应为数字字符串
        assert needles[0].value.isdigit()

    def test_variable_tracking_expected_answer_is_t_final(self):
        cfg = NIAHConfig(seq_len=1024, task="variable_tracking", num_variables=4, num_assignments=3, seed=42)
        context, needles, _ = generate_needle_in_haystack(cfg)
        exp = expected_answer(cfg, needles)
        assert exp == needles[0].value  # 期望 = 目标变量最终值

    def test_variable_tracking_question_mentions_t(self):
        cfg = NIAHConfig(seq_len=1024, task="variable_tracking", num_variables=4, num_assignments=3, seed=42)
        _, needles, _ = generate_needle_in_haystack(cfg)
        q = generate_question(cfg, needles)
        assert "final value of variable 4" in q
        assert "t=3" in q  # 问题应指明最终时间戳

    def test_aggregation_task_generates_facts(self):
        cfg = NIAHConfig(seq_len=2048, task="aggregation", num_variables=4, seed=7)
        context, needles, _ = generate_needle_in_haystack(cfg)
        assert "The value of item 1 is" in context
        assert len(needles) == 1
        assert needles[0].value.isdigit()  # 聚合结果应为数字

    def test_aggregation_expected_answer_is_sum(self):
        cfg = NIAHConfig(seq_len=2048, task="aggregation", num_variables=4, aggregation_op="sum", seed=7)
        context, needles, _ = generate_needle_in_haystack(cfg)
        exp = expected_answer(cfg, needles)
        assert exp == needles[0].value

    def test_aggregation_question_mentions_sum(self):
        cfg = NIAHConfig(seq_len=2048, task="aggregation", aggregation_op="sum", seed=7)
        _, needles, _ = generate_needle_in_haystack(cfg)
        q = generate_question(cfg, needles)
        assert "sum" in q.lower()

    def test_multi_doc_qa_generates_docs(self):
        cfg = NIAHConfig(seq_len=2048, task="multi_doc_qa", num_docs=4, num_facts_per_doc=2, seed=9)
        context, needles, _ = generate_needle_in_haystack(cfg)
        assert "Document 1:" in context
        assert len(needles) == 1
        assert "value_" in needles[0].value  # 应为 value_d_f 格式

    def test_multi_doc_qa_expected_answer(self):
        cfg = NIAHConfig(seq_len=2048, task="multi_doc_qa", num_docs=4, num_facts_per_doc=2, seed=9)
        _, needles, _ = generate_needle_in_haystack(cfg)
        exp = expected_answer(cfg, needles)
        assert exp == needles[0].value
        assert "value_4_1" in exp  # 目标文档是最后一个 (doc 4)


class TestQuestion:
    def test_single_needle_question(self):
        cfg = NIAHConfig(seq_len=512, needle_subject="the capital of France", needle_value="Paris")
        _, needles, _ = generate_needle_in_haystack(cfg)
        q = generate_question(cfg, needles)
        assert "capital of France" in q

    def test_expected_answer(self):
        cfg = NIAHConfig(seq_len=512, needle_subject="X", needle_value="Y")
        _, needles, _ = generate_needle_in_haystack(cfg)
        assert expected_answer(cfg, needles) == "Y"


# --- 干草堆拼接：字符串级回归 + 结构不变量 ------------------------------------
# 2026-12-04 五问第 1 条把「逐段 split 直到攒够 79 万 token」改成「一次成型」，
# 生成 1M 探针 213.6ms → 33.8ms（6.3×）。这组测试锁住「文本一个字符都不许变」：
# 全部 golden 取自改动前的实现（2026-12-04 实测输出），任何拼接口径漂移都会红。

FILLER_VARIANTS = [
    "The grass is green. The sky is blue. The sun is bright.",
    "The ocean is deep. The mountains are tall. The rivers flow.",
    "The forest is dense. The desert is dry. The snow is cold.",
    "The city is busy. The village is quiet. The farm is green.",
]

GOLDEN_SINGLE_64 = {
    0.0: "The The the capital of France is Paris. forest is dense. The desert is dry. "
         "The snow is cold. The city is busy. The village is quiet. The farm is green. "
         "The grass is green. The sky is blue. The sun is bright. The ocean is deep. "
         "The mountains are tall. The rivers flow.",
    0.5: "The forest is dense. The desert is dry. The snow is cold. The city is busy. "
         "The village is quiet. The farm is green. The The the capital of France is Paris. "
         "grass is green. The sky is blue. The sun is bright. The ocean is deep. "
         "The mountains are tall. The rivers flow.",
    1.0: "The forest is dense. The desert is dry. The snow is cold. The city is busy. "
         "The village is quiet. The farm is green. The grass is green. The sky is blue. "
         "The sun is bright. The ocean is deep. The mountains are tall. The rivers flow. "
         "The the capital of France is Paris.",
}

GOLDEN_MULTI2_64 = (
    "The forest is dense. The desert is dry. The snow is cold. The city is busy. "
    "The village is quiet. The farm is green. The The the capital of France 1 is Paris. "
    "The the capital of France 2 is Paris. grass is green. The sky is blue. The sun is bright."
)


def _filler_words(seq_len: int, seed: int, needle_word_count: int) -> list[str]:
    """独立复算：该配置下干草堆应有的单词序列（定义式，不调用被测实现）。"""
    target = max(1, int(seq_len / 1.26))
    remaining = max(0, target - needle_word_count)
    out: list[str] = []
    i = 0
    while len(out) < remaining:
        out.extend(FILLER_VARIANTS[(seed + i) % len(FILLER_VARIANTS)].split())
        i += 1
    return out


class TestHaystackAssembly:
    @pytest.mark.parametrize("pf", [0.0, 0.5, 1.0])
    def test_golden_single_needle_small(self, pf):
        # 边界：pf=0 插在第 1 个词后、pf=1 插在末尾（insert_at == 干草堆词数）
        cfg = NIAHConfig(seq_len=64, position_frac=pf, seed=42)
        context, needles, actual_len = generate_needle_in_haystack(cfg)
        assert context == GOLDEN_SINGLE_64[pf]
        assert actual_len == 54
        assert len(context.split()) == actual_len
        assert needles[0].position == {0.0: 1, 0.5: 25, 1.0: 47}[pf]

    def test_golden_multi_needle_two(self):
        cfg = NIAHConfig(seq_len=64, position_frac=0.5, seed=42, task="multi_needle", num_needles=2)
        context, needles, actual_len = generate_needle_in_haystack(cfg)
        assert context == GOLDEN_MULTI2_64
        assert [n.position for n in needles] == [25, 33]
        assert actual_len == 52

    def test_words_are_exactly_filler_cycle_plus_needle(self):
        # seq_len=4096 → 3250 词；干草堆必须是 4 个变体按种子轮转的整周期重复
        cfg = NIAHConfig(seq_len=4096, position_frac=0.5, seed=7)
        context, needles, actual_len = generate_needle_in_haystack(cfg)
        words = context.split()
        needle_words = "The the capital of France is Paris.".split()
        at = needles[0].position
        assert words[at:at + len(needle_words)] == needle_words
        assert words[:at] + words[at + len(needle_words):] == _filler_words(4096, 7, len(needle_words))
        assert len(words) == actual_len

    def test_needle_only_when_target_shorter_than_needles(self):
        # variable_tracking 的 12 条赋值就是针本身；seq_len=64 → 目标 50 词装不下 → 干草堆为空
        cfg = NIAHConfig(seq_len=64, position_frac=0.5, seed=42, task="variable_tracking")
        context, needles, actual_len = generate_needle_in_haystack(cfg)
        assert actual_len == 60
        assert len(context.split()) == 60
        assert context.startswith("Variable 4 = 448 (t=1).")
