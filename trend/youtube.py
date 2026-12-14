import requests

BASE = "https://www.googleapis.com/youtube/v3/"
TIMEOUT = 20


class YouTubeError(Exception):
    def __init__(self, status, reason):
        super().__init__(f"HTTP {status}: {reason}")
        self.status = status
        self.reason = reason


def _rfc3339(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunks(items, n=50):
    return [items[i:i + n] for i in range(0, len(items), n)]


class YouTube:
    def __init__(self, api_key, guard, session=requests):
        self.api_key = api_key
        self.guard = guard
        self.session = session

    def _get(self, endpoint, method, params):
        self.guard.spend(method)  # always before the request; no retries
        resp = self.session.get(BASE + endpoint, params={**params, "key": self.api_key},
                                timeout=TIMEOUT)
        if resp.status_code != 200:
            try:
                reason = resp.json()["error"]["errors"][0]["reason"]
            except (ValueError, KeyError, IndexError, TypeError):
                reason = ""
            raise YouTubeError(resp.status_code, reason)
        return resp.json()

    def search_ids(self, category_id, after, before, page_token=None, q=None):
        params = {"part": "id", "type": "video", "regionCode": "KR",
                  "relevanceLanguage": "ko", "order": "viewCount", "maxResults": 50,
                  "publishedAfter": _rfc3339(after), "publishedBefore": _rfc3339(before)}
        if category_id:
            params["videoCategoryId"] = category_id
        if q:
            params["q"] = q
        if page_token:
            params["pageToken"] = page_token
        data = self._get("search", "search", params)
        return [i["id"]["videoId"] for i in data.get("items", [])], data.get("nextPageToken")

    def most_popular_ids(self, pages=2):
        ids, token = [], None
        try:
            for _ in range(pages):
                params = {"chart": "mostPopular", "regionCode": "KR", "part": "id",
                          "maxResults": 50}
                if token:
                    params["pageToken"] = token
                data = self._get("videos", "videos", params)
                ids += [i["id"] for i in data.get("items", [])]
                token = data.get("nextPageToken")
                if not token:
                    break
        except YouTubeError:
            return []
        return ids

    def videos(self, ids):
        out = []
        for chunk in _chunks(ids):
            data = self._get("videos", "videos", {
                "part": "snippet,statistics,contentDetails,liveStreamingDetails", "id": ",".join(chunk),
                "maxResults": 50})
            out += data.get("items", [])
        return out

    def channels(self, ids):
        out = {}
        for chunk in _chunks(ids):
            data = self._get("channels", "channels", {
                "part": "snippet,statistics", "id": ",".join(chunk), "maxResults": 50})
            for item in data.get("items", []):
                stats = item.get("statistics", {})
                hidden = stats.get("hiddenSubscriberCount") or "subscriberCount" not in stats
                out[item["id"]] = {
                    "title": item["snippet"]["title"],
                    "subscribers": None if hidden else int(stats["subscriberCount"])}
        return out

    def comments(self, video_id, pages=2):
        out, token = [], None
        try:
            for _ in range(pages):
                params = {"part": "snippet", "videoId": video_id, "order": "relevance",
                          "maxResults": 100, "textFormat": "plainText"}
                if token:
                    params["pageToken"] = token
                data = self._get("commentThreads", "commentThreads", params)
                for item in data.get("items", []):
                    s = item["snippet"]["topLevelComment"]["snippet"]
                    out.append({"text": s["textDisplay"], "likes": s.get("likeCount", 0)})
                token = data.get("nextPageToken")
                if not token:
                    break
        except YouTubeError as e:
            if e.status == 403 and e.reason == "commentsDisabled":
                return out
            raise
        return out

    def categories(self):
        data = self._get("videoCategories", "videoCategories",
                         {"part": "snippet", "regionCode": "KR", "hl": "ko"})
        return [(i["id"], i["snippet"]["title"]) for i in data.get("items", [])
                if i["snippet"].get("assignable")]
