from trend import topics


def test_load_topics(tmp_path):
    p = tmp_path / "topics.txt"
    p.write_text("﻿# 주석\n\n밸런스게임: 밸런스게임|vs\n토론:토론|논쟁 \n"
                 "콜론없음\n: 빈이름\n빈검색어:  \n시간: a:b\n", encoding="utf-8")
    assert topics.load_topics(str(p)) == [
        ("밸런스게임", "밸런스게임|vs"), ("토론", "토론|논쟁"), ("시간", "a:b")]


def test_load_topics_missing_file(tmp_path):
    assert topics.load_topics(str(tmp_path / "none.txt")) == []


def test_default_topics_file():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    t = topics.load_topics(str(root / "topics.txt"))
    assert [n for n, _ in t] == ["밸런스게임", "토론", "브이로그", "이슈", "먹방·맛집"]
    assert dict(t)["밸런스게임"] == "밸런스게임|밸런스 게임|vs"
