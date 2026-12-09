from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from trend import analyze, db

UPLOAD_DAYS = {"1일 이내": 1, "3일 이내": 3, "7일 이내": 7}


def pct(x):
    return f"{x * 100:.1f}%" if x is not None else "-"


def num(x, fmt):
    return format(x, fmt) if x is not None else "-"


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
    st.markdown("**TOP 키워드** " + " ".join(f"{w}({n})" for w, n in r["keywords"]))
    st.markdown("**많이 언급된 댓글**")
    for c in r["top_comments"]:
        st.markdown(f"- {c['text']} (좋아요 {c['likes']})")
    st.markdown(f"**갈리는 댓글** ({r['divided']['count']}개)")
    for e in r["divided"]["examples"]:
        st.markdown(f"- {e}")
    st.markdown("**영상 특징** " + ", ".join(f"{k}: {v}" for k, v in r["features"].items()))
    st.markdown("**훅(첫 30초)** " + (r["hook_text"] or "자막 없음"))


def tab_body(conn, snap, rows, tab_id, category_id, now):
    kws = db.daily_keywords(conn, snap, category_id or tab_id)
    if kws:
        st.markdown("**트렌드 키워드** " + " ".join(f"{w}({n})" for w, n in kws))
    c1, c2, c3 = st.columns(3)
    sort = c1.selectbox("정렬", list(analyze.SORTS), key=f"sort_{tab_id}")
    days = c2.selectbox("업로드", list(UPLOAD_DAYS), index=2, key=f"days_{tab_id}")
    min_subs = c3.number_input("최소 구독자", min_value=0, value=1000, step=1000,
                               key=f"subs_{tab_id}")
    overall = tab_id == "all"
    limit = 20 if overall else 50
    for sub, shorts in zip(st.tabs(["롱폼", "쇼츠"]), ("exclude", "only")):
        with sub:
            top = analyze.rank(rows, sort=sort, max_age_days=UPLOAD_DAYS[days],
                               shorts=shorts, min_subs=min_subs,
                               category_id=category_id, limit=limit, now=now)
            if not top:
                st.caption("해당 영상 없음")
                continue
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
    cats = {}
    for r in rows:
        if r["category_id"]:
            cats.setdefault(r["category_id"], r["category_title"] or r["category_id"])
    if any(not r["category_id"] for r in rows):
        cats[""] = "기타"
    tabs = st.tabs(["전체", *cats.values()])
    for tab, (cid, _) in zip(tabs, [(None, None), *cats.items()]):
        with tab:
            if cid == "":  # uncategorized rows: no trend keywords stored for them
                tab_body(conn, snap, [r for r in rows if not r["category_id"]],
                         "etc", None, now)
            else:
                tab_body(conn, snap, rows, cid or "all", cid, now)


main()
