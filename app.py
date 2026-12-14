import html
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

from trend import analyze, db
from trend.topics import load_topics

UPLOAD_DAYS = {"1일 이내": 1, "3일 이내": 3, "7일 이내": 7}


def pct(x):
    return f"{x * 100:.1f}%" if x is not None else "-"


def num(x, fmt):
    return format(x, fmt) if x is not None else "-"


CHIP = ("display:inline-block;border:1px solid #bbb;border-radius:12px;"
        "padding:2px 8px;margin:2px")


def chips(pairs):
    return "".join(f'<span style="{CHIP}">{html.escape(str(w))} <b>{n}</b></span>'
                   for w, n in pairs)


def thumbs_line(likes):
    return f":material/thumb_up: {likes:,}"


def _duration_text(sec):
    m, s = divmod(sec, 60)
    return f"{m}분 {s}초" if m else f"{s}초"


def describe_features(features, row):
    f = features
    if not f["duration_sec"]:
        form = "라이브/프리미어"
    else:
        form = f"{'쇼츠' if f['is_short'] else '롱폼'} ({_duration_text(f['duration_sec'])})"
    hour = f["upload_hour_kst"]
    patterns = [label for key, label in (("has_question", "질문형"),
                                         ("has_number", "숫자 포함"),
                                         ("has_vs", "vs 대결형")) if f.get(key)]
    return [f"형식: {form}",
            f"업로드: {'오전' if hour < 12 else '오후'} {hour % 12 or 12}시",
            f"카테고리: {f['category'] or '기타'}",
            " · ".join([f"제목: {f['title_len']}자", *(patterns or ["특별한 패턴 없음"])]),
            f"반응: 댓글비율 {pct(row.get('comment_ratio'))} · "
            f"좋아요비율 {pct(row.get('like_ratio'))}"]


def card(r):
    left, right = st.columns([1, 4])
    if r["thumbnail_url"]:
        left.image(r["thumbnail_url"])
    with right:
        st.markdown(f"**[{r['title']}](https://youtu.be/{r['video_id']})**")
        st.markdown(
            f"하루평균 {num(r['daily_ratio'], '.1f')}x | 배수 {num(r['ratio'], '.1f')}x | "
            f"{int(r['age_days'])}일 전 | {r['channel_title'] or '-'}"
            f"(구독 {num(r['subscribers'], ',')}) | 조회 {r['views']:,} | "
            f"댓글비율 {pct(r['comment_ratio'])}")
        with st.expander("상세"):
            detail(r)


def detail(r):
    if r["keywords"] is None:
        st.write("상세 분석 대상 아님")
        return
    st.markdown("**TOP 키워드**")
    st.markdown(chips(r["keywords"]), unsafe_allow_html=True)
    st.markdown("**많이 언급된 댓글**")
    for i, c in enumerate(r["top_comments"]):
        if i:
            st.divider()
        st.text(c["text"])  # plain text: no markdown/HTML interpretation
        st.markdown(thumbs_line(c["likes"]))
    st.markdown(f"**갈리는 댓글** ({r['divided']['count']}개)")
    for i, e in enumerate(r["divided"]["examples"]):
        if i:
            st.divider()
        st.text(e)
    st.markdown("**영상 특징**")
    for line in describe_features(r["features"], r):
        st.markdown(line)
    st.markdown("**훅(첫 30초)** " + (r["hook_text"] or "자막 없음"))


def show_list(conn, snap, rows, now, kw_key, topic=None):
    """Controls + keyword chips + the list for the one selected category x format."""
    kws = db.daily_keywords(conn, snap, kw_key)
    if kws:
        st.markdown("**트렌드 키워드**")
        st.markdown(chips(kws), unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    sort = c1.selectbox("정렬", list(analyze.SORTS), key="sort")
    days = c2.selectbox("업로드", list(UPLOAD_DAYS), index=2, key="days")
    min_subs = c3.number_input("최소 구독자", min_value=0, value=1000, step=1000, key="subs")
    nolive = c4.checkbox("라이브 제외", value=True, key="nolive")
    fmt = st.radio("형식", ["롱폼", "쇼츠"], horizontal=True, key="fmt")
    overall = kw_key == "all"
    top = analyze.rank(rows, sort=sort, max_age_days=UPLOAD_DAYS[days],
                       shorts="exclude" if fmt == "롱폼" else "only", min_subs=min_subs,
                       topic=topic, limit=20 if overall else 50, now=now,
                       exclude_live=nolive)
    if not top:
        st.caption("해당 영상 없음")
        return
    st.subheader("TOP20" if overall else f"교보재 {len(top)}개")
    for r in top:
        card(r)


def main():
    st.set_page_config(page_title="유튜브 신문", layout="wide")
    conn = db.connect()
    snap = db.latest_snap_date(conn)
    if not snap:
        st.info("아직 수집된 데이터가 없습니다. run_collect.bat을 실행하세요.")
        return
    st.title(f"오늘의 유튜브 신문 — {snap}")
    if snap != datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d"):
        st.caption(f"마지막 수집: {snap}")

    rows = db.snapshot_rows(conn, snap)
    # rank as of the snapshot start (collection runs ~00:00 KST), so the view doesn't drift
    now = datetime.strptime(snap, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
    cats = {}  # label -> category ids; unknown/missing categories merge into "기타"
    for r in rows:
        ids = cats.setdefault(r["category_title"] or "기타", [])
        if r["category_id"] and r["category_id"] not in ids:
            ids.append(r["category_id"])
    present = {t for r in rows for t in r["topics"]}
    file_order = [n for n, _ in load_topics(str(Path(__file__).parent / "topics.txt"))]
    topic_names = [n for n in file_order if n in present]
    topic_names += sorted(present - set(topic_names))  # dropped from the file but stored
    topic_labels = {f"#{t}": t for t in topic_names}
    choice = st.radio("카테고리", ["전체", *cats, *topic_labels], horizontal=True, key="cat")
    if choice == "전체":
        show_list(conn, snap, rows, now, "all")
    elif choice in topic_labels:
        name = topic_labels[choice]
        show_list(conn, snap, rows, now, "topic:" + name, topic=name)
    else:
        picked = [r for r in rows if (r["category_title"] or "기타") == choice]
        # "기타" has no stored keywords unless it is one unmapped category id
        show_list(conn, snap, picked, now, cats[choice][0] if cats[choice] else "")


if __name__ == "__main__":  # Streamlit runs the script as __main__
    main()
