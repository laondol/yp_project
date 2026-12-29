import json, os, base64, threading, subprocess, tempfile
from datetime import datetime, timedelta
from openai import OpenAI
from models import db, Post, User, ShareReport, YardPost
from services.naver_news import get_local_share_context
from services.geocode import gps_to_town_village

HAAR_FACE = None
def _get_face_cascade():
    global HAAR_FACE
    if HAAR_FACE is None:
        try:
            import cv2
            path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
            if os.path.exists(path):
                HAAR_FACE = cv2.CascadeClassifier(path)
        except: pass
    return HAAR_FACE

def mosaic_image_faces(image_path):
    try:
        import cv2
        from PIL import Image as PILImage
    except:
        return None
    cascade = _get_face_cascade()
    if cascade is None:
        return None
    img = cv2.imread(image_path)
    if img is None:
        return None
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
    if len(faces) == 0:
        return None
    for (x, y, fw, fh) in faces:
        x = max(0, x - int(fw * 0.2))
        y = max(0, y - int(fh * 0.2))
        fw = min(w - x, int(fw * 1.4))
        fh = min(h - y, int(fh * 1.4))
        face_roi = img[y:y+fh, x:x+fw]
        small = cv2.resize(face_roi, (max(8, fw // 12), max(8, fh // 12)), interpolation=cv2.INTER_LINEAR)
        mosaic = cv2.resize(small, (fw, fh), interpolation=cv2.INTER_NEAREST)
        img[y:y+fh, x:x+fw] = mosaic
    base, ext = os.path.splitext(image_path)
    mosaic_path = f"{base}_mosaic{ext}"
    cv2.imwrite(mosaic_path, img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    return mosaic_path

MOTIF_MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')
MOTIF_VISION_MODEL = os.getenv('GROQ_VISION_MODEL', 'qwen/qwen3.8-27b')

def _motif_client():
    from flask import current_app
    key = current_app.config.get("GROQ_API_KEY") or current_app.config.get("MOTIF_API_KEY", "")
    base = current_app.config.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    return OpenAI(api_key=key, base_url=base)

DEFAULT_ROUTE = ('openai/gpt-oss-120b', 2000)


def _route(feature):
    """기능별 (모델, max_tokens) 반환. .env의 AI_MODEL_<FEATURE>로 모델만 덮어쓸 수 있다."""
    from flask import current_app
    routes = current_app.config.get('AI_ROUTES') or {}
    model, max_tokens = routes.get(feature, routes.get('general', DEFAULT_ROUTE))
    env_model = os.getenv('AI_MODEL_' + feature.upper().replace('-', '_'))
    if env_model:
        model = env_model
    return model, max_tokens


def _log_usage(feature, model, usage):
    try:
        p = getattr(usage, 'prompt_tokens', 0) or 0
        c = getattr(usage, 'completion_tokens', 0) or 0
        t = getattr(usage, 'total_tokens', 0) or (p + c)
        line = f"{datetime.now().isoformat(timespec='seconds')}\t{feature}\t{model}\t{p}\t{c}\t{t}\n"
        logdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs')
        os.makedirs(logdir, exist_ok=True)
        with open(os.path.join(logdir, 'ai_usage.log'), 'a', encoding='utf-8') as f:
            f.write(line)
        print(f"[AI_USAGE] {feature} {model} in={p} out={c}")
    except Exception:
        pass


def _chat(feature, messages, timeout=60, max_tokens=None, json_mode=False, reasoning_effort=None):
    client = _motif_client()
    model, default_max = _route(feature)
    kwargs = dict(model=model, messages=messages, timeout=timeout,
                  max_tokens=max_tokens or default_max)
    if reasoning_effort:
        kwargs["reasoning_effort"] = reasoning_effort
    if json_mode:
        try:
            resp = client.chat.completions.create(**kwargs, response_format={"type": "json_object"})
        except Exception:
            resp = client.chat.completions.create(**kwargs)
    else:
        resp = client.chat.completions.create(**kwargs)
    _log_usage(feature, model, getattr(resp, 'usage', None))
    return resp.choices[0].message.content or ''


def ai_text(feature, prompt, system='', timeout=60, max_tokens=None, reasoning_effort=None):
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}]
    try:
        return _chat(feature, messages, timeout, max_tokens, reasoning_effort=reasoning_effort).strip()
    except Exception as e:
        print(f"[AI text:{feature}] error: {e}")
        return None


def ai_json(feature, system, user, timeout=60, max_tokens=None, reasoning_effort=None):
    try:
        out = _chat(feature, [{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    timeout, max_tokens, json_mode=True, reasoning_effort=reasoning_effort)
        data = _extract_json(out)
        if data is None:
            print(f"[AI json:{feature}] parse failed: {(out or '')[:300]}")
            return {}
        return data
    except Exception as e:
        print(f"[AI json:{feature}] error: {e}")
        return {}


def ai_vision(feature, system, user, b64_image, mime='image/png', timeout=30, max_tokens=None):
    model, default_max = _route(feature)
    try:
        client = _motif_client()
        resp = client.chat.completions.create(
            model=model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": f"{system}\n{user}"},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_image}"}}
                ]
            }],
            timeout=timeout,
            max_tokens=max_tokens or default_max,
        )
        _log_usage(feature, model, getattr(resp, 'usage', None))
        return _extract_json(resp.choices[0].message.content) or {}
    except Exception as e:
        print(f"[AI vision:{feature}] error: {e}")
        return {}


def _strip_wrappers(text):
    if not text:
        return ""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.endswith("```"):
            t = t[:-3]
        t = t.strip()
        if t.startswith("json"):
            t = t[4:].strip()
    while "<think>" in t and "</think>" in t:
        s = t.find("<think>")
        e = t.find("</think>") + len("</think>")
        t = (t[:s] + t[e:]).strip()
    return t

def _extract_json(text):
    t = _strip_wrappers(text or "")
    for delim, close in (("{", "}"), ("[", "]")):
        start = t.find(delim)
        if start != -1:
            end = t.rfind(close)
            if end > start:
                try:
                    return json.loads(t[start:end + 1])
                except Exception:
                    pass
    return None

def _motif_json(system, user, model=None, timeout=60, max_tokens=2000, feature='general'):
    return ai_json(feature, system, user, timeout=timeout, max_tokens=max_tokens)


def _motif_vision(system, user, b64_image, model=None, timeout=30, mime='image/png', feature='moderate_image'):
    return ai_vision(feature, system, user, b64_image, mime=mime, timeout=timeout)


def call_motif(prompt, system='', timeout=60, feature='general', max_tokens=None):
    return ai_text(feature, prompt, system=system, timeout=timeout, max_tokens=max_tokens)


def _image_to_base64(image_path):
    if not image_path or not os.path.exists(image_path):
        return None
    try:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode()
    except Exception as e:
        print(f"[IMAGE BASE64] error: {e}")
        return None

def _load_rag_context(title, content, timeout=3):
    result = [""]
    def _work():
        try:
            from services.rag import build_context
            ctx = build_context(f"{title} {content}", top_k=3)
            if ctx:
                result[0] = f"\n\n[참고 자료 - 커뮤니티 내 관련 게시글]\n{ctx}\n\n위 자료를 참고하여 분석하세요."
        except Exception as e:
            print(f"[RAG CONTEXT] error: {e}")
    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(timeout=timeout)
    return result[0]

def call_ai_judge(title, content, is_comment=False):
    role = "댓글 방역 지킴이" if is_comment else "공동체 자치 지킴이"
    system = f"당신은 '함께사는양평' {role}입니다. 반드시 한국어로 JSON 형식으로만 대답하세요."
    context = _load_rag_context(title, content, timeout=3) if not is_comment else ""
    user = f'{{"score": 숫자(-50~50), "category": "8대사회권분야", "summary": "3줄요약", "reason": "이유", "improvement_tip": "제안 보완을 위해 주민에게 제시할 대안 1가지"}}\n분석대상: 제목: {title}\n본문: {content}{context}' if not is_comment else content
    data = _motif_json(system, user, feature='judge_comment' if is_comment else 'judge_post')
    data['score'] = max(-50, min(50, int(data.get('score', 0))))
    return data

def moderate_comment(text):
    if not text or not text.strip():
        return False, '내용을 입력해주세요.'
    try:
        blocked = ['시발', '씨발', '개새끼', '병신', '제길', 'ㅅㅂ', 'sibal', 'fuck', 'shit']
        lower = text.lower()
        for w in blocked:
            if w in lower:
                return False, '부적절한 표현이 포함되어 있습니다. 다시 작성해주세요.'
        if len(text.strip()) > 2000:
            return False, '내용이 너무 깁니다 (2000자 이내).'
        return True, ''
    except Exception:
        return True, ''

def call_ai_debate(post, admin_opinion, suggested_score):
    system = "당신은 자치 지킴이 AI입니다. 정중한 답변과 최종 점수를 합의하여 JSON을 출력하세요."
    user = f"관리자: '{admin_opinion}' / 요청점수: {suggested_score}\nJSON: {{{{'ai_reply': '답변', 'final_ai_score': 점수}}}}"
    data = _motif_json(system, user, timeout=120, feature='admin_ai')
    data['final_ai_score'] = max(-50, min(50, int(data.get('final_ai_score', suggested_score))))
    return data

def background_ai_judge(app, post_id):
    with app.app_context():
        post = Post.query.get(post_id)
        if not post: return
        ai_res = call_ai_judge(post.title, post.content)
        post.ai_score = ai_res.get('score', 0)
        post.total_score = post.ai_score + post.admin_score + post.leader_score + post.member_score
        post.ai_category = ai_res.get('category', '일반제안')
        post.ai_summary = ai_res.get('summary', '요약 완료')
        post.ai_reason = ai_res.get('reason', '분석 완료')
        post.ai_improvement_tip = ai_res.get('improvement_tip', '보안 계획을 보완해 보세요.')
        if post.total_score <= -50 and not post.penalty_applied:
            user = User.query.get(post.user_id)
            if user:
                user.points -= 100
                user.points = max(0, user.points)
                post.penalty_applied = True
                post.deadline = datetime.now() + timedelta(days=30)
        db.session.commit()

def moderate_image(image_path, app=None):
    b64 = _image_to_base64(image_path)
    if not b64:
        return False, "AI 분석 불가 - 지원하지 않는 파일 형식이거나 손상된 파일입니다.", "unanalyzable"
    system = "당신은 양평군 공유 이미지 방역관입니다. 개인정보보호법과 초상권을 엄격히 적용합니다."
    user = """다음 이미지가 아래 기준에 하나라도 해당하면 반드시 flagged=true, category=해당항목으로 판단하세요.

[반드시 차단]
- person: 얼굴이 보이는 사진 (정면, 측면, 뒷모습, 흐릿해도 포함). 단체사진, 셀카, 프로필 사진 모두 포함
- privacy: 자동차 번호판, 주민등록증, 면허증, 여권, 신용카드, 명함, 택배송장 등 개인정보

[차단 대상]
- violence: 폭력적/혐오적 내용
- adult: 선정적/음란적 내용
- illegal: 불법 촬영물
- spam: 스팸/광고성 이미지

※ 풍경, 건물 외관, 음식, 동물, 예술작품, 문서(번호판/개인정보 없는), 거리 풍경만 safe입니다.
※ 조금이라도 의심되면 flagged=true.
반드시 아래 JSON 형식으로만 응답하세요. 다른 말은 하지 마세요.
{"flagged": true/false, "reason": "이유", "category": "person/privacy/violence/adult/illegal/spam/clean"}"""
    _ext = os.path.splitext(image_path)[1].lower()
    _mime = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif'}.get(_ext, 'image/png')
    data = _motif_vision(system, user, b64, mime=_mime, feature='moderate_image')
    if not data:
        # 비전 모델 사용 불가 등 분석 실패 시 보류하지 않고 통과(clean) 처리
        return False, "", "clean"
    flagged = data.get('flagged', False)
    category = data.get('category', 'clean')
    return flagged, data.get('reason', '') if flagged else "", category

VALUABLE_CATEGORIES = {'사건', '풍경', '장소', '맛집', '가게', '음식'}

def extract_video_frames(video_path, max_frames=3):
    frames = []
    try:
        import subprocess as sp
        duration_cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'csv=p=0', video_path]
        dur = sp.check_output(duration_cmd).decode().strip()
        try:
            duration = float(dur)
        except:
            return frames
        if duration < 1:
            return frames
        intervals = [duration * i / (max_frames + 1) for i in range(1, max_frames + 1)]
        for i, ts in enumerate(intervals):
            fd, tmp = tempfile.mkstemp(suffix='.jpg')
            os.close(fd)
            sp.run(['ffmpeg', '-y', '-ss', str(ts), '-i', video_path,
                    '-vframes', '1', '-q:v', '2', tmp],
                   capture_output=True, timeout=15)
            with open(tmp, 'rb') as f:
                frames.append(base64.b64encode(f.read()).decode())
            try: os.remove(tmp)
            except: pass
    except Exception as e:
        print(f"[VIDEO FRAMES] error: {e}")
    return frames

def moderate_video_frames(video_path, app=None):
    if not video_path or not os.path.exists(video_path):
        return False, "", "clean"
    frames = extract_video_frames(video_path)
    if not frames:
        return False, "", "clean"
    system = "당신은 양평군 공유 동영상 방역관입니다."
    user = """다음 동영상에서 추출한 장면 이미지입니다. 아래 기준에 해당하는지 판단해주세요.
1. 인물 사진 (얼굴 전체 및 일부, 신체 일부 포함)
2. 폭력적/혐오적 내용
3. 선정적/음란적 내용
4. 개인정보 노출 (주민등록증, 번호판 등)
5. 불법 촬영물
6. 스팸/광고성 이미지
※ 1번(인물 사진)은 단체 사진, 뒷모습, 흐릿한 실루엣, 셀카, 프로필 사진, 얼굴이 조금이라도 나온 모든 사진 포함. 인물이 전혀 없는 풍경/사물/음식/동물 장면만 허용.
위 내용이 하나라도 해당되면 flagged=true, 아니면 false.
JSON: {"flagged": true/false, "reason": "이유", "category": "person/violence/adult/privacy/illegal/spam/clean"}"""
    for b64 in frames:
        data = _motif_vision(system, user, b64)
        if data.get('flagged', False):
            return True, data.get('reason', ''), data.get('category', '')
    return False, "", "clean"

def background_process_share(app, report_id, title, description, latitude, longitude, image_path=None, drawing_path=None, user_id=0):
    with app.app_context():
        report = ShareReport.query.get(report_id)
        if not report: return

        try:
            location_info = f"위도: {latitude}, 경도: {longitude}" if latitude and longitude else "위치 미제공"
            prompt = f"양평군 공유 내용을 분석해주세요.\n제목: {title or '제목 없음'}\n내용: {description or '내용 없음'}\n위치: {location_info}\n이미지: {'있음' if image_path else '없음'}\n그리기: {'있음' if drawing_path else '없음'}\n\nJSON: {{{{'category': '사건/풍경/장소/맛집/기타', 'summary': '3줄 요약', 'confidence': 0.0~1.0, 'danger_alert': true/false}}}}"
            data = _motif_json("양평군 공유 분석 AI입니다.", prompt)
            if isinstance(data, str): data = json.loads(data)
            # 마당 행사 연결 글은 카테고리 보존 (행사후기/마을후기)
            if report.yard_event_id:
                _ypv = YardPost.query.get(report.yard_event_id)
                report.ai_category = '마을후기' if (_ypv and _ypv.platform == 'village_event') else '행사후기'
            else:
                report.ai_category = data.get('category', '기타')
            report.ai_summary = data.get('summary', '')
            report.ai_confidence = data.get('confidence', 0.5)
            report.ai_danger_alert = data.get('danger_alert', False)
        except Exception as e:
            print(f"[BG PROCESS] classify error: {e}")
            if not report.yard_event_id:
                report.ai_category = '기타'

        if latitude and longitude:
            tw, vl = gps_to_town_village(latitude, longitude)
            news_summary, news_links, _ = get_local_share_context(title, description, tw, vl, exclude_id=report_id)
        else:
            news_summary, news_links, _ = get_local_share_context(title, description, '', '', exclude_id=report_id)
        report.ai_region_news = news_summary or ''
        report.ai_news_links = news_links or '[]'

        db.session.commit()