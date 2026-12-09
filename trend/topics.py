def load_topics(path="topics.txt"):
    """Read '탭이름: 검색어' lines; skip blanks, '#' comments and malformed lines."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        name, query = (part.strip() for part in line.split(":", 1))
        if name and query:
            out.append((name, query))
    return out
