"""
일상기록장 블로그 자동 작성·게시 스크립트

사용법 (GitHub Actions가 순서대로 실행):
  python auto_blog.py prepare   # 주제 선정 + 글 작성 + 사진 내려받기 -> out/post.json, images/
  (워크플로가 사진을 저장소에 올림)
  python auto_blog.py publish   # 블로거에 게시 + 기록 저장
"""
import html as htmllib
import json
import os
import re
import sys
import datetime as dt
from pathlib import Path

import feedparser
import requests
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
HISTORY_FILE = ROOT / "used_topics.json"
OUT_DIR = ROOT / "out"
IMG_DIR = ROOT / "images"
KST = dt.timezone(dt.timedelta(hours=9))


# ---------- 공통 ----------
def load_history():
    if HISTORY_FILE.exists():
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    return {"topics": [], "pixabay_ids": []}


def save_history(h):
    HISTORY_FILE.write_text(json.dumps(h, ensure_ascii=False, indent=2), encoding="utf-8")


def get_trends():
    try:
        feed = feedparser.parse("https://trends.google.com/trending/rss?geo=KR")
        return [e.title for e in feed.entries][:25]
    except Exception:
        return []


def extract_json(text):
    m = re.search(r"<json>\s*(.*?)\s*</json>", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)


# ---------- 1단계: 글 작성 ----------
def build_prompt(trends, used_topics, today, topic=None, news=None):
    cats = "\n".join(f"   - {c}" for c in CONFIG["categories"])
    if topic:
        topic_part = f"""[주제]
- 오늘의 주제는 "{topic}"입니다. 이 주제로 쓰세요."""
    else:
        topic_part = f"""[주제 고르기]
- 주제는 반드시 아래 생활 정보 분야 안에서만 고르세요.
{cats}
- 오늘 한국 구글 트렌드 인기 검색어: {', '.join(trends) if trends else '(가져오지 못함)'}
  이 중 위 분야와 연결되는 것이 있으면 그것을 고르고, 없으면 지금 계절에 맞는 생활 정보 주제를 고르세요.
- 사건·사고, 연예인, 특정 인물, 정치 주제는 피하세요.
- 이미 쓴 주제와 겹치면 안 됩니다: {', '.join(used_topics)}"""

    if news is not None:
        news_list = "\n".join(f"- {n['title']} ({n['date']}) {n['link']}" for n in news) or "- (없음)"
        fact_part = f"""- 웹 검색은 할 수 없습니다. 최신 소식은 아래 뉴스 목록(제목)만 참고하세요.
{news_list}
- 위 목록 제목에 나온 것 외의 구체적인 숫자·금액·날짜·제도 내용은 절대 지어내지 마세요. 대신 "공식 발표를 확인해 보세요"처럼 안내하고, 누구나 아는 일반적인 생활 요령 중심으로 쓰세요.
- 참고 자료 링크는 반드시 위 목록에 있는 링크만 쓰세요. 목록이 비어 있으면 참고 자료 문단은 빼세요.
- 의학적 진단·치료 조언은 하지 마세요."""
    else:
        fact_part = """- 웹 검색으로 최신 공식 자료(정부·공공기관 발표, 주요 언론)를 확인한 뒤 쓰세요.
- 숫자·날짜·제도 내용은 확인한 것만 쓰고, 확인되지 않은 내용은 단정하지 마세요. 의학적 진단·치료 조언은 하지 마세요."""

    return f"""오늘은 {today}입니다. 당신은 한국어 생활 정보 블로그 "{CONFIG['blog_name']}"의 글을 씁니다.

{topic_part}

[글 쓰기]
{fact_part}
- [잘되는 블로그 방식] 구글 1페이지 블로그 글 35개를 분석해 정한 규칙이에요. 꼭 지키세요.
- 분량: 공백을 뺀 글자 수 2,500~3,000자. 존댓말(~해요체).
- 소제목: <h2>로 6~8개. 한 소제목 아래 내용은 짧은 문단 2~3개나 목록으로 잘게 나누세요.
- 표: 내용을 정리한 표(<table>)를 1개 이상 꼭 넣으세요. 예: 방법별 비교표, 상황별·시간대별 할 일, 체크리스트. <table><thead><tr><th>…</th></tr></thead><tbody><tr><td>…</td></tr></tbody></table> 형태로.
- 제목: 숫자를 넣으세요. 예: "○○ 5가지", "3단계로 끝내는 ○○", "○○ 기준 20℃".
- 기관 출처: 질병관리청, 한국소비자원, 한국에너지공단, 식품의약품안전처, 국토교통부, 환경부, 행정안전부처럼 정부·공공기관 이름을 밝혀 쓰면 신뢰가 높아져요. 단, 그 기관이 실제로 널리 알려 온 권장 기준이나 위 뉴스 목록에 나온 내용처럼 확실한 것만 쓰세요. 확실하지 않은 숫자·통계·발표·기관 이름은 절대 지어내지 마세요. 확실하지 않으면 기관 이름 없이 일반적인 요령으로 쓰세요.
- 자주 묻는 질문: 마지막 소제목은 <h2>자주 묻는 질문</h2>으로 하고, <h3>Q. 질문</h3><p>A. 답</p> 형태로 3개.
- [검색 최적화] 사람들이 실제로 검색할 핵심 키워드 1개를 정해서 제목 앞부분, 첫 문단, 소제목 1~2개에 자연스럽게 넣으세요. 같은 키워드를 억지로 반복하지는 마세요.
- [검색 최적화] 첫 문단은 2~3문장으로 이 글에서 무엇을 알 수 있는지 요약하세요 (검색 결과 미리보기에 그대로 쓰여요).
- [검색 최적화] 제목은 40자 이내로, 낚시성 표현 없이 내용을 정확히 나타내세요.
- 본문은 HTML로만 쓰세요(<p>, <h2>, <h3>, <ul>, <ol>, <li>, <b>, <a>, <table>, <thead>, <tbody>, <tr>, <th>, <td>). 마크다운 금지.
- 사진 자리 4곳에 정확히 <!--IMG1-->, <!--IMG2-->, <!--IMG3-->, <!--IMG4--> 를 넣으세요. IMG1은 첫 문단 바로 아래, IMG2~IMG4는 서로 다른 소제목 바로 아래.
- 글 끝에 참고한 공식 자료 링크 1~2개를 <p>참고 자료: <a href="...">...</a></p> 형태로 넣으세요.
- 그 다음에 블로그 주인의 1인칭 문단(2~3문장)을 넣으세요. 이 주제를 정리하며 느낀 점과 앞으로 해 보려는 일을 편한 말투로. "해 보니"처럼 이미 해 본 것처럼 쓰지 말고, 실제로 겪은 구체적인 일은 지어내지 마세요.
- 그 다음에 독자에게 묻는 한 줄을 넣으세요. 예: <p>여러분 집은 어떤 방법을 쓰고 계신가요? 댓글로 알려 주세요.</p>
- 맨 끝에 <p><i>※ 이 글은 {today} 기준 공개 자료를 바탕으로 정리했으며, 이후 달라질 수 있어요.</i></p>

[출력 형식]
마지막에 아래 두 부분만 출력하세요.
1) 글 정보 JSON을 <json></json> 태그로 감싸서:
<json>
{{
  "topic": "짧은 주제명(한국어)",
  "title": "검색에 잘 걸리는 자연스러운 제목 (숫자 포함)",
  "labels": ["생활정보", "키워드1", "키워드2", "키워드3"],
  "images": [
    {{"query": "사진에 실제로 보일 흔한 물건 이름을 영어 1~2단어로 (예: radiator, tangerine)", "alts": ["비슷한 장면의 다른 영어 검색어 1~2단어", "더 흔한 대체 검색어"], "caption": "그 query 그대로를 묘사한 짧은 한국어 설명"}},
    {{"query": "...", "alts": ["...", "..."], "caption": "..."}},
    {{"query": "...", "alts": ["...", "..."], "caption": "..."}},
    {{"query": "...", "alts": ["...", "..."], "caption": "..."}}
  ]
}}
</json>
2) 본문 HTML 전체를 <article></article> 태그로 감싸서."""


def claude_generate(prompt):
    import anthropic

    client = anthropic.Anthropic()
    resp = client.messages.create(
        model=CONFIG["claude_model"],
        max_tokens=16000,
        tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 6}],
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


_GEMINI_LAST = [0.0]
_GEMINI_DEAD = set()  # 오늘 하루 한도를 다 쓴 모델
NO_LITE = [False]  # 글 고치기에는 가벼운(lite) 모델을 쓰지 않아요 (글이 짧게 나와요)


def _gemini_pace():
    """무료 한도(분당 요청 수)를 넘지 않게 요청 사이에 잠깐 쉬어요."""
    import time

    gap = time.time() - _GEMINI_LAST[0]
    if gap < 7:
        time.sleep(7 - gap)
    _GEMINI_LAST[0] = time.time()


def _daily_limit(r):
    """429가 '하루 한도 초과'면 True. 기다려도 소용없으니 바로 다음 모델로 넘어가요."""
    t = r.text.lower()
    return r.status_code == 429 and ("perday" in t or "per day" in t or "per_day" in t or "daily" in t)


def gemini_generate(prompt):
    """제미나이 무료 API. 설정한 모델이 없으면 다음 모델로 넘어가요."""
    import time

    last_err = None
    for model in CONFIG["gemini_models"]:
        if model in _GEMINI_DEAD or (NO_LITE[0] and "lite" in model):
            continue
        for attempt in range(4):
            _gemini_pace()
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()},
                    json={
                        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 16000},
                    },
                    timeout=240,
                )
            except requests.RequestException as e:
                last_err = f"{model}: {e}"
                time.sleep(20)
                continue
            if r.status_code == 200:
                try:
                    parts = r.json()["candidates"][0]["content"]["parts"]
                except (KeyError, IndexError):
                    last_err = f"{model}: 빈 응답"
                    time.sleep(10)
                    continue
                print("사용 모델:", model)
                return "".join(p.get("text", "") for p in parts)
            last_err = f"{model}: {r.status_code} {r.text[:200]}"
            if _daily_limit(r):
                print(f"{model} 오늘 무료 한도를 다 써서 다음 모델로 넘어가요")
                _GEMINI_DEAD.add(model)
                break
            if r.status_code in (404, 400, 403):
                break  # 이 모델은 못 씀 -> 다음 모델로
            if r.status_code == 503 and attempt >= 1:
                break  # 계속 바쁘면 오래 기다리지 말고 다음 모델로
            # 503(바쁨), 429(잠시 한도), 500 등은 기다렸다가 다시 시도
            wait = 20 * (attempt + 1)
            print(f"{model} 응답 {r.status_code}, {wait}초 뒤 다시 시도")
            time.sleep(wait)
    raise RuntimeError(f"제미나이를 쓸 수 없어요 ({last_err})")


def get_news(query, n=8):
    """구글 뉴스 RSS에서 최근 기사 제목·링크·날짜를 가져와요 (무료)."""
    url = (
        "https://news.google.com/rss/search?q="
        + requests.utils.quote(query + " when:14d")
        + "&hl=ko&gl=KR&ceid=KR:ko"
    )
    try:
        feed = feedparser.parse(url)
    except Exception:
        return []
    return [
        {"title": e.title, "link": e.link, "date": e.get("published", "")}
        for e in feed.entries[:n]
    ]


def pick_topic(trends, used_topics, today):
    cats = "\n".join(f"- {c}" for c in CONFIG["categories"])
    prompt = f"""오늘은 {today}입니다. 한국어 생활 정보 블로그의 오늘 글 주제를 하나 고르세요.
분야(이 안에서만):
{cats}
오늘 한국 구글 트렌드 인기 검색어: {', '.join(trends) if trends else '(없음)'}
이 중 위 분야와 연결되는 것이 있으면 그것을, 없으면 지금 계절에 맞는 생활 정보 주제를 고르세요.
사건·사고, 연예인, 특정 인물, 정치는 피하고, 이미 쓴 주제와 겹치지 마세요: {', '.join(used_topics)}
아래 형식의 JSON만 <json></json> 태그로 감싸서 출력하세요.
<json>{{"topic": "짧은 주제명", "news_query": "구글 뉴스 검색어(한국어 2~4단어)"}}</json>"""
    return extract_json(gemini_generate(prompt))


def write_post():
    history = load_history()
    today = dt.datetime.now(KST).strftime("%Y년 %m월 %d일")
    trends = get_trends()

    if CONFIG["ai"] == "claude":
        text = claude_generate(build_prompt(trends, history["topics"], today))
    else:
        chosen = pick_topic(trends, history["topics"], today)
        news = get_news(chosen["news_query"])
        print("주제 후보:", chosen["topic"], "/ 뉴스", len(news), "건")
        text = gemini_generate(
            build_prompt(trends, history["topics"], today, topic=chosen["topic"], news=news)
        )

    post = extract_json(text)
    m = re.search(r"<article>(.*)</article>", text, re.S)
    if m:
        post["html"] = m.group(1).strip()
    for key in ("topic", "title", "labels", "images", "html"):
        if key not in post:
            raise ValueError(f"응답에 {key} 항목이 없어요")
    post["html"] = review_post(post["html"])
    post["html"] = add_related_posts(post["html"], post["labels"], post["title"])
    return post, history


def get_past_posts(n=50):
    """블로그에 이미 게시된 글의 제목·주소·라벨을 가져와요 (내부 링크용)."""
    try:
        url = f"https://{CONFIG['blog_host']}/feeds/posts/summary?alt=json&max-results={n}"
        entries = requests.get(url, timeout=30).json().get("feed", {}).get("entry", [])
    except Exception:
        return []
    posts = []
    for e in entries:
        link = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), None)
        if link:
            posts.append({
                "title": e["title"]["$t"],
                "url": link,
                "labels": [c["term"] for c in e.get("category", [])],
            })
    return posts


def add_related_posts(html, labels, title):
    """라벨이 겹치는 예전 글 2~3개를 '함께 보면 좋은 글'로 연결해요 (방문자가 더 많은 글을 보게)."""
    mine = {l for l in labels if l != "생활정보"}
    scored = []
    for p in get_past_posts():
        if p["title"] == title:
            continue
        overlap = len(mine & set(p["labels"]))
        scored.append((overlap, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    picks = [p for o, p in scored if o > 0][:3]
    if len(picks) < 2:  # 겹치는 글이 적으면 최신 글로 채워요
        picks += [p for o, p in scored if p not in picks][: 3 - len(picks)]
    if not picks:
        return html
    items = "".join(
        f'<li><a href="{p["url"]}">{htmllib.escape(p["title"])}</a></li>' for p in picks
    )
    block = f"<h3>함께 보면 좋은 글</h3><ul>{items}</ul>\n"
    i = html.rfind("<p><i>※")
    return html[:i] + block + html[i:] if i >= 0 else html + block


def review_post(html):
    """다 쓴 글을 한 번 더 검토해서, 근거 없는 주장과 지어낸 경험을 고쳐요."""
    prompt = f"""아래는 한국어 생활 정보 블로그 글의 HTML입니다. 편집자로서 검토하고 고친 HTML 전체를 돌려주세요.

고칠 것:
1. 과학적·사실적 근거가 약하거나 틀릴 수 있는 문장은 빼거나, 누구나 아는 일반적인 표현으로 바꾸세요.
2. 숫자·금액·날짜·비율 중 출처가 분명하지 않은 것은 빼세요.
3. 글 맨 끝의 1인칭 문단에서만, 글쓴이가 이미 해 봤다는 표현("해 보니", "해봤더니" 등)을 "해 보려고 해요"처럼 계획으로 바꾸세요. 독자에게 안내하는 다른 문장들은 "~하세요", "~해 주세요" 같은 안내 말투를 그대로 두세요.
4. 어색한 문장, 맞춤법, 중복 내용을 다듬으세요.
5. 출처가 확실하지 않은 기관 이름(질병관리청, 한국소비자원 등)과 그 숫자는 빼거나 일반적인 표현으로 바꾸세요.
6. 표(<table>)가 없으면 내용에 맞는 표를 1개 넣으세요. "자주 묻는 질문"(Q&A 3개)이 없으면 마지막 소제목으로 넣으세요.

반드시 지킬 것:
- <!--IMG1--> 같은 사진 자리 표시와 <!--KEEP1--> 같은 보존 표시, 모든 <a href> 링크, <h2> 소제목 구조, 표는 그대로 두세요.
- 분량은 원래와 비슷하게 유지하세요 (공백 뺀 2,500자 이상).
- 설명 없이 고친 HTML만 <article></article> 태그로 감싸서 출력하세요.

<article>
{html}
</article>"""
    try:
        gen = claude_generate if CONFIG["ai"] == "claude" else gemini_generate
        out = gen(prompt)
        m = re.search(r"<article>(.*)</article>", out, re.S)
        fixed = m.group(1).strip() if m else ""
        ok = (
            len(fixed) >= max(1500, int(len(html) * 0.7))
            and all(m in fixed for m in re.findall(r"<!--(?:IMG|KEEP)\d+-->|<!--RELATED-->", html))
            and fixed.count("<h2") >= 2
            and ("<table" in fixed or "<table" not in html)
        )
        if ok:
            print("검토 완료: 글을 다듬었어요")
            return fixed
        print("검토 결과가 형식에 맞지 않아 원래 글을 써요")
    except Exception as e:
        print("검토 단계를 건너뛰어요:", str(e)[:100])
    return html


# ---------- 1단계: 사진 ----------
def gemini_vision(prompt, img_bytes):
    """제미나이에게 사진을 직접 보여 주고 물어봐요."""
    import base64
    import time

    for model in CONFIG["gemini_models"]:
        if model in _GEMINI_DEAD:
            continue
        for attempt in range(2):
            _gemini_pace()
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()},
                    json={
                        "contents": [{"role": "user", "parts": [
                            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(img_bytes).decode()}},
                            {"text": prompt},
                        ]}],
                        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2000},
                    },
                    timeout=90,
                )
            except requests.RequestException:
                time.sleep(10)
                continue
            if r.status_code == 200:
                try:
                    return "".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"])
                except (KeyError, IndexError):
                    time.sleep(5)
                    continue
            if _daily_limit(r):
                _GEMINI_DEAD.add(model)
                break
            if r.status_code in (404, 400, 403):
                break
            time.sleep(15 * (attempt + 1))
    return None


def photo_fits(img_bytes, context):
    """사진이 글 내용과 어울리는지 AI가 사진을 직접 보고 판단해요. (어울림, 사진 설명)"""
    prompt = f"""블로그 글의 이 부분에 넣을 사진을 고르고 있어요.
[글 내용]
{context}

이 사진이 위 글 내용과 직접 관련 있어서, 읽는 사람이 보고 "내용에 맞는 사진이네"라고 느낄지 판단하세요.
- 글 내용과 상관없는 물건·장소(예: 자동차 글이 아닌데 자동차, 음식 글이 아닌데 음식)가 주인공이면 false
- 글씨·로고가 크게 들어간 사진, 사람 얼굴이 크게 나온 사진도 false
- 글의 주제(예: 세탁 글이면 세탁기·빨래·옷)와 관련된 장면이면 true로 하세요. 꼭 딱 맞는 장면이 아니어도 주제와 연결되면 충분해요.
- 주제와 전혀 상관없는 엉뚱한 사진만 false
그리고 사진에 실제로 보이는 것을 15자 안팎 한국어로 설명하세요 (보이지 않는 것은 쓰지 마세요).
JSON만 출력: {{"fits": true 또는 false, "caption": "사진 설명"}}"""
    out = gemini_vision(prompt, img_bytes)
    if out is None:
        return None, None  # AI 확인을 못 함
    try:
        m = re.search(r"\{.*\}", out, re.S)
        d = json.loads(m.group(0))
        return bool(d.get("fits")), (d.get("caption") or "").strip() or None
    except Exception:
        return False, None


def fetch_image(query, used_ids, save_as, alts=(), context=""):
    """사진은 꼭 넣어야 해요. 검색어를 바꿔 가며 찾고, AI가 사진을 직접 보고 글과 어울리는 것만 써요."""
    stop = {"inside", "with", "the", "and", "for", "from", "into", "onto", "near", "on", "in", "of", "a", "an"}
    words = [w for w in query.split() if w.lower() not in stop] or query.split()
    keywords = [w.lower().rstrip("s") for w in words if len(w) > 2] or [w.lower() for w in words]
    tries = [(" ".join(words), 2 if len(keywords) >= 3 else 1)]
    tries += [(" ".join(words[:2]), 1)]
    tries += [(a, 0) for a in alts if a]  # 글쓴이가 준 대체 검색어 (AI가 사진을 직접 확인)
    tries += [(w, 1) for w in sorted(words, key=len, reverse=True) if len(w) > 2]
    tries += [(" ".join(words), 0)]
    budget = {"checks": 8, "fallback": None}  # 사진 한 장당 AI 확인 최대 횟수
    seen = set()

    def run(tries):
        for q, need in tries:
            if not q or (q, need) in seen or budget["checks"] <= 0:
                continue
            seen.add((q, need))
            try:
                hit = _fetch_image(q, used_ids, save_as, keywords if need else (), need, context, budget)
                if hit:
                    print(f"사진 검색어 '{q}'로 글과 어울리는 사진을 찾았어요")
                    return hit
            except Exception as e:
                print(f"사진 검색 실패 ({q}): {str(e).split('?')[0]}")
        return None

    hit = run(tries)
    if hit or not context:
        return hit
    # 그래도 없으면 AI에게 글 내용을 보여 주고 새 검색어를 받아서 다시 찾아요
    try:
        out = gemini_generate(f"""아래 블로그 글 내용에 어울리는 무료 사진을 픽사베이에서 찾으려고 해요.
사진에 실제로 찍혀 있을 만한 흔한 장면을 영어 검색어(1~2단어) 5개로 주세요. 이미 써 본 검색어: {', '.join(sorted({q for q, _ in seen}))}
[글 내용]
{context}
JSON 배열만 출력: ["...", "..."]""")
        more = json.loads(re.search(r"\[.*\]", out, re.S).group(0))
        budget["checks"] = 5
        hit = run([(q, 0) for q in more if isinstance(q, str)])
    except Exception as e:
        print("새 검색어 받기 실패:", str(e)[:80])
    if not hit and budget.get("fallback"):
        # 그래도 못 찾으면 검색어와 태그가 가장 잘 맞았던 사진을 써요 (글을 통째로 버리지 않게)
        fb = budget["fallback"]
        img = requests.get(fb.get("largeImageURL") or fb["webformatURL"], timeout=60)
        img.raise_for_status()
        save_as.write_bytes(img.content)
        fb.pop("_caption", None)
        print(f"AI가 고른 사진이 없어서 태그가 가장 잘 맞는 사진을 썼어요: {fb.get('tags', '')}")
        hit = fb
    return hit


def _fetch_image(query, used_ids, save_as, keywords=(), need=1, context="", budget=None):
    # 붙여넣기할 때 따라 들어간 공백·줄바꿈·따옴표를 지워요
    raw = os.environ["PIXABAY_API_KEY"]
    found = re.search(r"\d+-[0-9a-f]{20,}", raw)  # 다른 글자가 섞여 들어가도 키 부분만 골라내요
    key = found.group(0) if found else raw.strip().strip('"').strip("'").strip()
    r = requests.get(
        "https://pixabay.com/api/",
        params={
            "key": key,
            "q": query[:100],
            "image_type": "photo",
            "safesearch": "true",
            "orientation": "horizontal",
            "per_page": 20,
        },
        timeout=30,
    )
    if r.status_code != 200:
        looks_ok = bool(re.fullmatch(r"\d+-[0-9a-f]+", key))
        raise RuntimeError(
            f"픽사베이 {r.status_code}: {r.text[:80]} "
            f"(키 길이 {len(key)}자, 형식 {'정상' if looks_ok else '이상함'})"
        )
    hits = [h for h in r.json().get("hits", []) if h["id"] not in used_ids]

    def score(h):
        tags = h.get("tags", "").lower()
        return sum(1 for k in keywords if k in tags)

    hits = [h for h in hits if not keywords or score(h) >= need]
    hits.sort(key=score, reverse=True)
    for hit in hits[:4]:  # 검색어마다 위쪽 사진 4장까지 AI가 직접 확인
        if context and budget is not None:
            if budget["checks"] <= 0:
                return None
            budget["checks"] -= 1
            small = requests.get(hit["webformatURL"], timeout=60)
            small.raise_for_status()
            ok, cap = photo_fits(small.content, context)
            if ok is None:  # AI 확인이 안 되면 태그가 맞는 사진만 써요
                if not keywords or score(hit) < 1:
                    continue
            elif not ok:
                print(f"  어울리지 않아서 건너뜀: {hit.get('tags', '')}")
                fb = budget.get("fallback")
                if keywords and score(hit) >= 1 and (fb is None or score(hit) > fb.get("_score", 0)):
                    hit["_score"] = score(hit)
                    budget["fallback"] = hit
                continue
            hit["_caption"] = cap
        img = requests.get(hit.get("largeImageURL") or hit["webformatURL"], timeout=60)
        img.raise_for_status()
        save_as.write_bytes(img.content)
        return hit
    return None


def photo_context(html, i, caption):
    """사진 자리 앞뒤의 소제목·문장을 뽑아서, 그 사진이 들어갈 글 내용을 만들어요."""
    mark = f"<!--IMG{i}-->"
    pos = html.find(mark)
    if pos < 0:
        return caption
    before = html[:pos]
    heads = re.findall(r"<h2[^>]*>(.*?)</h2>", before, re.S)
    head = re.sub(r"<[^>]+>", "", heads[-1]).strip() if heads else ""
    prev = re.sub(r"<[^>]+>", " ", before[-400:])
    after = re.sub(r"<!--IMG\d-->", " ", html[pos + len(mark):pos + len(mark) + 900])
    after = re.sub(r"<[^>]+>", " ", after)
    text = re.sub(r"\s+", " ", (prev + " " + after)).strip()
    return f"소제목: {head}\n사진 설명(예정): {caption}\n주변 문장: {text[:600]}"


def caption_photos(tags_list):
    """사진 태그(영어)를 보고, 사진에 실제로 보이는 것을 짧은 한국어 설명으로 써요."""
    lines = "\n".join(f"{n}. {t}" for n, t in enumerate(tags_list, 1))
    prompt = f"""아래는 사진 {len(tags_list)}장의 영어 태그예요. 각 사진에 실제로 보일 장면을
15자 안팎의 자연스러운 한국어 설명으로 써 주세요. 태그에 없는 내용은 지어내지 마세요.
{lines}
JSON 배열만 <json></json> 태그로 감싸서 출력하세요. 예: <json>["눈 덮인 겨울 숲", "물이 흐르는 수도꼭지"]</json>"""
    try:
        gen = claude_generate if CONFIG["ai"] == "claude" else gemini_generate
        out = gen(prompt)
        m = re.search(r"<json>\s*(.*?)\s*</json>", out, re.S)
        caps = json.loads(m.group(1)) if m else []
        if len(caps) == len(tags_list) and all(isinstance(c, str) and c.strip() for c in caps):
            return [c.strip() for c in caps]
    except Exception as e:
        print("사진 설명 다시 쓰기를 건너뛰어요:", str(e)[:100])
    return None


def figure_html(url, caption, page_url):
    caption = htmllib.escape(caption, quote=True)
    return (
        '<div class="separator" style="clear: both; text-align: center;">'
        f'<img src="{url}" alt="{caption}" style="max-width:100%; height:auto;" /></div>'
        '<p style="text-align: center; font-size: 85%; color: #666;">'
        f'{caption} (<a href="{page_url}">이미지 출처: Pixabay</a>)</p>'
    )


TABLE_STYLE = 'style="width:100%; border-collapse:collapse; margin:16px 0; font-size:95%;"'
CELL_STYLE = 'style="border:1px solid #ddd; padding:8px; text-align:left; vertical-align:top;"'
HEAD_STYLE = 'style="border:1px solid #ddd; padding:8px; text-align:left; background:#f5f5f5;"'


def style_html(html):
    """표가 블로그 테마와 상관없이 칸이 보이게 테두리를 넣어요."""
    html = re.sub(r"<table(?![^>]*style=)[^>]*>", f"<table {TABLE_STYLE}>", html)
    html = re.sub(r"<th(?![a-z])(?![^>]*style=)[^>]*>", f"<th {HEAD_STYLE}>", html)
    html = re.sub(r"<td(?![^>]*style=)[^>]*>", f"<td {CELL_STYLE}>", html)
    return html


def prepare():
    stamp = dt.datetime.now(KST).strftime("%Y%m%d-%H%M")
    try:
        _prepare(stamp)
    except Exception:
        # 실패한 시도에서 받아 둔 사진은 지워서 저장소에 쌓이지 않게 해요
        for f in IMG_DIR.glob(f"{stamp}-*.jpg"):
            f.unlink()
        raise


def _prepare(stamp):
    post, history = write_post()
    IMG_DIR.mkdir(exist_ok=True)
    OUT_DIR.mkdir(exist_ok=True)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    branch = os.environ.get("GITHUB_REF_NAME", "main")

    html = post["html"]
    new_ids = []
    found = []
    for i, im in enumerate(post["images"][:4], start=1):
        name = f"{stamp}-{i}.jpg"
        ctx = f"글 제목: {post['title']}\n" + photo_context(html, i, im["caption"])
        hit = fetch_image(im["query"], set(history["pixabay_ids"]) | set(new_ids), IMG_DIR / name, im.get("alts") or (), ctx)
        if not hit:
            raise RuntimeError(f"사진 {i}번을 끝내 못 구해서 이번 글은 올리지 않아요 (검색어: {im['query']})")
        new_ids.append(hit["id"])
        found.append((i, name, hit, im["caption"]))

    # 실제로 고른 사진의 태그를 보고 사진 설명을 다시 써요 (사진과 설명이 어긋나지 않게)
    # AI가 사진을 직접 보고 쓴 설명이 있으면 그걸 쓰고, 없으면 태그로 설명을 써요
    if all(h.get("_caption") for _, _, h, _ in found):
        captions = [h["_caption"] for _, _, h, _ in found]
    else:
        captions = caption_photos([h.get("tags", "") for _, _, h, _ in found])
        captions = [h.get("_caption") or c for (_, _, h, _), c in zip(found, captions or [None] * len(found))]
    for (i, name, hit, old_cap), cap in zip(found, captions or [None] * len(found)):
        url = f"https://raw.githubusercontent.com/{repo}/{branch}/images/{name}"
        html = html.replace(f"<!--IMG{i}-->", figure_html(url, cap or old_cap, hit["pageURL"]))

    html = re.sub(r"<!--IMG\d-->", "", html)  # 글쓴이가 사진 수를 적게 줬을 때 남는 자리 정리
    post["html"] = style_html(html)
    post["pixabay_ids"] = new_ids
    (OUT_DIR / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    print("주제:", post["topic"])
    print("제목:", post["title"])
    print("사진:", len(new_ids), "장")


# ---------- 2단계: 게시 ----------
def blogger():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"].strip(),
        client_id=os.environ["BLOGGER_CLIENT_ID"].strip(),
        client_secret=os.environ["BLOGGER_CLIENT_SECRET"].strip(),
        token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/blogger"],
    )
    creds.refresh(Request())
    return build("blogger", "v3", credentials=creds, cache_discovery=False)


def publish():
    post = json.loads((OUT_DIR / "post.json").read_text(encoding="utf-8"))
    if "<!--IMG" in post["html"] or len(post["html"]) < 1500:
        raise ValueError("본문이 너무 짧거나 사진 자리가 남아 있어서 게시를 멈췄어요")

    service = blogger()
    result = service.posts().insert(
        blogId=CONFIG["blog_id"],
        body={"title": post["title"], "content": post["html"], "labels": post["labels"]},
        isDraft=not CONFIG["publish"],
    ).execute()

    history = load_history()
    history["topics"].append(post["topic"])
    history["pixabay_ids"].extend(post.get("pixabay_ids", []))
    save_history(history)
    status = "게시" if CONFIG["publish"] else "임시저장"
    print(f"{status} 완료: {post['title']}")
    print("주소:", result.get("url", "(임시저장 글은 주소 없음)"))
    notify_phone(post["title"], result.get("url") or f"https://{CONFIG['blog_host']}/", status)


def notify_phone(title, url, status):
    """ntfy 앱으로 휴대폰에 '새 글 올라감' 알림을 보내요. 누르면 글이 열려요."""
    topic = CONFIG.get("ntfy_topic")
    if not topic:
        return
    import time
    body = {
        "topic": topic,
        "title": f"새 글이 {status}됐어요",
        "message": title,
        "click": url,
        "tags": ["memo"],
        "actions": [{"action": "view", "label": "글 보기", "url": url}],
    }
    for i in range(4):  # 안 되면 조금 기다렸다가 다시 보내요
        try:
            r = requests.post("https://ntfy.sh/", json=body, timeout=20)
            if r.ok:
                print("휴대폰 알림 보냄")
                return
            print(f"알림 재시도 ({r.status_code})")
        except Exception as e:
            print(f"알림 재시도 ({type(e).__name__})")
        time.sleep(10 * (i + 1))


# ---------- 이미 올린 글 고치기 ----------
REWRITE_MARK = "<!--v2-->"


def rewrite_one(post):
    """이미 올린 글을 잘되는 블로그 방식으로 다시 써요. 사진·링크·관련 글은 그대로 둬요."""
    html = post["content"]
    keep = {}

    def hold(m):
        key = f"<!--KEEP{len(keep) + 1}-->"
        keep[key] = m.group(0)
        return key

    # 사진 묶음(사진 + 설명 줄)을 보존 표시로 바꿔요
    html = re.sub(
        r'<div class="separator"[^>]*>.*?</div>\s*(<p style="text-align: center;[^>]*>.*?</p>)?',
        hold, html, flags=re.S)
    html = re.sub(r"<img[^>]*>", hold, html)
    related = re.search(r"<h3>함께 보면 좋은 글</h3>\s*<ul>.*?</ul>", html, re.S)
    if related:
        keep["<!--RELATED-->"] = related.group(0)
        html = html.replace(related.group(0), "<!--RELATED-->")
    today = dt.datetime.now(KST).strftime("%Y년 %m월 %d일")
    marks = re.findall(r"<!--(?:KEEP\d+|RELATED)-->", html)
    prompt = f"""아래는 한국어 생활 정보 블로그에 이미 올린 글이에요. 내용(주제와 핵심 정보)은 살리고, 아래 규칙대로 다시 써 주세요.

[잘되는 블로그 방식] 구글 1페이지 블로그 글 35개를 분석해 정한 규칙이에요.
- 분량: 공백을 뺀 글자 수 2,500~3,000자. 존댓말(~해요체).
- 첫 문단은 2~3문장으로 이 글에서 무엇을 알 수 있는지 요약.
- 소제목 <h2> 6~8개. 한 소제목 아래 내용은 짧은 문단 2~3개나 목록으로.
- 내용을 정리한 표(<table><thead>…</thead><tbody>…</tbody></table>)를 1개 이상 꼭 넣기.
- 정부·공공기관 이름(질병관리청, 한국소비자원, 한국에너지공단, 식품의약품안전처 등)은 그 기관이 실제로 널리 알려 온 기준처럼 확실한 것만 밝혀 쓰기. 확실하지 않은 숫자·통계·기관 이름은 절대 지어내지 말기.
- 마지막 소제목은 <h2>자주 묻는 질문</h2>, <h3>Q. …</h3><p>A. …</p> 3개.
- 원래 글 끝의 블로그 주인 1인칭 문단은 살리고, 그 다음에 독자에게 묻는 한 줄(예: "여러분 집은 어떠세요? 댓글로 알려 주세요.")을 넣기.
- 맨 끝에 <p><i>※ 이 글은 {today} 기준 공개 자료를 바탕으로 정리했으며, 이후 달라질 수 있어요.</i></p> (원래 있던 비슷한 문장은 이걸로 바꾸기)
- 제목도 숫자를 넣어 40자 이내로 다시 지어 주세요 (낚시성 표현 금지).

반드시 지킬 것:
- 이 표시들은 글자 하나 바꾸지 말고 모두 넣으세요: {" ".join(marks) if marks else "(없음)"}. 원래 있던 자리 근처(서로 다른 소제목 아래)에 두세요. <!--RELATED-->는 맨 끝 안내문 바로 앞에.
- 원래 글의 <a href> 링크(참고 자료 등)는 그대로 두세요.
- HTML만 쓰세요(<p>, <h2>, <h3>, <ul>, <ol>, <li>, <b>, <a>, <table>, <thead>, <tbody>, <tr>, <th>, <td>). 마크다운 금지.

출력: <title>새 제목</title> 다음에 본문 HTML 전체를 <article></article>로 감싸서.

원래 제목: {post["title"]}
<article>
{html}
</article>"""
    out = gemini_generate(prompt)
    m = re.search(r"<article>(.*)</article>", out, re.S)
    t = re.search(r"<title>(.*?)</title>", out, re.S)
    new = m.group(1).strip() if m else ""
    title = (t.group(1).strip() if t else post["title"])[:60]
    text_len = len(re.sub(r"\s", "", re.sub(r"<[^>]+>", "", new)))
    if not new or any(k not in new for k in marks) or "<table" not in new or text_len < 1800:
        raise ValueError(f"다시 쓴 글이 규칙에 안 맞아요 (글자 {text_len}, 표 {'<table' in new})")
    new = review_post(new)
    if any(k not in new for k in marks):
        raise ValueError("검토 뒤 보존 표시가 빠졌어요")
    for k, v in keep.items():
        new = new.replace(k, v)
    return title, style_html(new) + REWRITE_MARK


def rewrite(limit=12, off_topic=()):
    """이미 올린 글을 limit개씩 고쳐요. 고친 글에는 표시를 남겨서 다음에 이어서 해요."""
    import time

    NO_LITE[0] = True
    service = blogger()
    posts, token = [], None
    while True:
        r = service.posts().list(blogId=CONFIG["blog_id"], status="LIVE", maxResults=50,
                                 pageToken=token, fetchBodies=True).execute()
        posts += r.get("items", [])
        token = r.get("nextPageToken")
        if not token:
            break
    print("공개된 글", len(posts), "개")
    for p in posts:  # 주제가 다른 글은 임시저장으로 돌려요
        if any(w in p["title"] for w in off_topic):
            service.posts().revert(blogId=CONFIG["blog_id"], postId=p["id"]).execute()
            print("임시저장으로 돌림:", p["title"])
    todo = [p for p in posts if REWRITE_MARK not in p["content"] and not any(w in p["title"] for w in off_topic)]
    print("고칠 글", len(todo), "개 중 이번에", min(limit, len(todo)), "개")
    done = 0
    for p in todo[:limit]:
        try:
            title, html = rewrite_one(p)
            service.posts().patch(blogId=CONFIG["blog_id"], postId=p["id"],
                                  body={"title": title, "content": html}).execute()
            done += 1
            print(f"고침 ({done}): {p['title']} -> {title}")
        except Exception as e:
            if "제미나이를 쓸 수 없어요" in str(e):
                print("오늘 제미나이 무료 한도를 다 써서 내일 이어서 고쳐요")
                break
            print("건너뜀:", p["title"], "-", str(e)[:120])
        time.sleep(20)  # 제미나이 무료 한도에 걸리지 않게 쉬어 가요
    left = len(todo) - done
    print(f"이번에 {done}개 고침, 남은 글 {left}개")
    if done:
        notify_phone(f"이번에 {done}개를 고쳤어요. 남은 글 {left}개", f"https://{CONFIG['blog_host']}/", "수정")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "prepare":
        prepare()
    elif step == "publish":
        publish()
    elif step == "rewrite":
        rewrite(int(os.environ.get("LIMIT", "12")),
                [w for w in os.environ.get("OFF_TOPIC", "").split(",") if w.strip()])
    else:
        print("사용법: python auto_blog.py prepare | publish")
        sys.exit(1)
