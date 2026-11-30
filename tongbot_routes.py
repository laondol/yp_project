import random, string, re, requests, json, hmac, hashlib, calendar, secrets
from sqlalchemy import or_
from flask import Blueprint, request, jsonify, session, redirect, url_for, render_template, current_app, make_response, send_file
from models import db, User, TongBot, TongBotDraft, TongBotSchedule, ChatRoom, ChatMessage, Message, FriendCache, BotKnowledge, StoreInfo, ShareReport, SharedRoute, LaonRateLimit, LaonMemberToken
from services.geo import _geocode_location
from services.route_recalc import _ensure_day_routes, _gen_occurrences
from services.route_worker import enqueue_recalc
from services.rag import build_context
from datetime import datetime, timezone, timedelta, timezone
import os, uuid
from route_modules.common import view_email

tongbot_bp = Blueprint('tongbot', __name__)

def _normalize_mode(mode):
    """메모 파싱에서 나온 이동수단을 프론트 배지와 일치하는 표기로 변환"""
    m = (mode or '').lower()
    if any(k in m for k in ['자전거', 'bike', '자전']): return '🚲 자전거'
    if any(k in m for k in ['택시', 'taxi']): return '🚕 택시'
    if any(k in m for k in ['걸어', '도보', 'walk', '걷']): return '🚶 도보'
    if any(k in m for k in ['버스', 'bus']): return '🚌 버스'
    if any(k in m for k in ['기차', '열차', 'ktx', 'srt', '무궁화', '새마을', '고속철']): return '🚄 기차'
    if any(k in m for k in ['지하철', '전철', '지하', 'subway', 'metro']): return '🚄 지하철'
    return '🚌 버스'

def _motif_json(prompt, key, system=''):
    """Motif 호출 후 첫 JSON 배열/객체 반환. 실패 시 None"""
    import re as _re
    try:
        resp = requests.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
            headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
            json={'model': 'gemini-flash-lite-latest',
                  'messages': [{'role': 'system', 'content': system} for system in ([system] if system else [])] +
                              [{'role': 'user', 'content': prompt}],
                  'temperature': 0.1, 'max_tokens': 2000}, timeout=20)
        ai_text = resp.json()['choices'][0]['message']['content'].strip()
        m = _re.search(r'\[.*\]|\{.*\}', ai_text, _re.DOTALL)
        if not m:
            return None
        return json.loads(m.group())
    except Exception:
        return None


def _parse_memo_to_steps(memo, title, origin_hint, dest_hint):
    """AI로 자연어 메모를 steps 배열로 파싱. 실패 시 None"""
    motif_key = current_app.config.get('MOTIF_API_KEY', os.getenv('MOTIF_API_KEY', ''))
    if not motif_key:
        return None
    system = ("당신은 이동 경로를 분석하는 도우미입니다. 사용자가 적은 이동 메모에서 이동수단별 구간을 추출합니다. "
              "출력은 반드시 JSON 배열이어야 하며, 배열 항목은 {\"mode\":\"도보|버스|지하철|기차|택시|자전거\","
              "\"from\":\"출발장소\",\"to\":\"도착장소\",\"time_min\":숫자,\"detail\":\"한줄설명\","
              "\"subway_name\":\"노선명/공백\",\"bus_no\":\"버스번호/공백\"} 형식입니다. "
              "도보/버스/지하철/기차만 사용하고, 추정은 숫자로 기재하세요. JSON 외의 문구는 출력하지 마세요.")
    prompt = (
        f"메모: {memo or ''}\n"
        f"일정 제목: {title or ''}\n"
        f"출발지 힌트: {origin_hint or ''}, 도착지 힌트: {dest_hint or ''}\n"
        "위 내용에서 이동 구간을 순서대로 JSON 배열로 추출하세요. 이동 수단·장소·소요시간을 보다 정확히."
    )
    return _motif_json(prompt, motif_key, system)


def _memo_narrative(steps, dest_name):
    """steps로부터 사용자가 저장한 narrative 재구성"""
    parts = []
    cur = ''
    for st in steps:
        fm = st.get('from') or cur
        to = st.get('to') or ''
        dur = st.get('time_min') or 0
        nm = st.get('mode') or ''
        cur = to or cur
        if '도보' in nm: parts.append(f"{fm}에서 {dur}분 걸어서")
        elif '버스' in nm: parts.append(f"{fm}에서 {st.get('bus_no') or '버스'}를 타고 {dur}분 가서 {to}에서 내려서")
        elif '기차' in nm: parts.append(f"{fm}에서 {st.get('subway_name') or '기차'}를 타고 {dur}분 가서 {to}역에서 내려서")
        elif '지하철' in nm: parts.append(f"{fm}에서 {st.get('subway_name') or '지하철'}으로 지하철을 타고 {dur}분 가서 {to}역에서 내려서")
        elif '택시' in nm: parts.append(f"{fm}에서 택시를 타고 {dur}분 가서 {to}에 도착해서")
        elif '자전거' in nm: parts.append(f"{fm}에서 자전거를 타고 {dur}분 가서 {to}에 도착해서")
        else: parts.append(f"{fm}에서 {dur}분 이동해서 {to}에 도착해서")
    return f"{' '.join(parts)} {dest_name}입니다."


def _serve_spa():
    import os
    from flask import current_app, send_file
    path = os.path.join(current_app.root_path, 'frontend', 'dist', 'index.html')
    if os.path.exists(path):
        return send_file(path)
    from flask import render_template
    return render_template('intro.html')

def _get_bot(user_id):
    bot = TongBot.query.filter_by(user_id=user_id).first()
    if not bot:
        uid = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
        bid = f"A-{uid}"
        while TongBot.query.filter_by(bot_id=bid).first():
            uid = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
            bid = f"A-{uid}"
        bot = TongBot(user_id=user_id, bot_id=bid, bot_name=bid)
        db.session.add(bot)
        db.session.commit()
    return bot


@tongbot_bp.route('/chat')
def chat_page():
    if not session.get('user_id'):
        return redirect(url_for('auth.login', next='/chat'))
    user = User.query.get(session['user_id'])
    if not user:
        return redirect(url_for('auth.login'))
    bot = _get_bot(user.id)
    room_id = request.args.get('room', type=int)
    action = request.args.get('action', '')
    if room_id and action:
        _handle_chat_action(user.id, room_id, action)
    import json
    chat_rooms = ChatRoom.query.filter(ChatRoom.is_active==True, ChatRoom.participants.contains(str(user.id))).order_by(ChatRoom.created_at.desc()).limit(10).all()
    open_room = room_id if room_id else 0
    return _serve_spa()

@tongbot_bp.route('/bot/chat')
def tongbot_chat():
    if not session.get('user_id'):
        return redirect(url_for('auth.login', next='/bot/chat'))
    return _serve_spa()

@tongbot_bp.route('/api/bot/rename', methods=['POST'])
def bot_rename():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    new_name = request.json.get('name', '').strip()
    if not new_name or len(new_name) < 2 or len(new_name) > 20:
        return jsonify({"error": "이름은 2~20자로 입력해 주세요."})
    if not new_name.replace('_','').replace('-','').isalnum() and not any(c.isalpha() for c in new_name):
        return jsonify({"error": "한글/영문/숫자/-/_ 만 사용 가능합니다."})
    existing = TongBot.query.filter_by(bot_name=new_name).first()
    if existing and existing.user_id != uid:
        return jsonify({"error": "이미 다른 회원이 사용 중인 이름입니다."})
    bot = _get_bot(uid)
    bot.bot_name = new_name
    bot.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "name": new_name})

@tongbot_bp.route('/api/bot/llm-settings', methods=['POST'])
def bot_llm_settings():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    bot = _get_bot(uid)
    if not bot:
        return jsonify({"error": "통벗이 없습니다."}), 404
    data = request.json or {}
    import json
    settings = {}
    try:
        if bot.personality:
            settings = json.loads(bot.personality)
    except: pass
    settings['llm_provider'] = data.get('provider', 'motif')
    if data.get('api_key'):
        settings['llm_api_key'] = data['api_key']
    if data.get('base_url'):
        settings['llm_base_url'] = data['base_url']
    bot.personality = json.dumps(settings)
    bot.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True})

@tongbot_bp.route('/api/bot/tone', methods=['POST'])
def bot_tone():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    tone = request.json.get('tone', 'friendly')
    if tone not in ('friendly','respectful','strict'):
        return jsonify({"error": "올바른 말투를 선택하세요."})
    bot = _get_bot(uid)
    bot.tone = tone
    bot.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "tone": tone})

def _time_greeting(user):
    from datetime import datetime, timezone, timedelta, timezone
    h = datetime.now().hour
    if h < 6: return "깊은 밤"
    if h < 9: return "상쾌한 아침"
    if h < 12: return "활기찬 오전"
    if h < 14: return "점심"
    if h < 17: return "따스한 오후"
    if h < 20: return "저녁"
    return "조용한 밤"

def _weather_hint(user):
    m = datetime.now().month
    if m in (3,4,5): return "봄꽃이 피는 계절"
    if m in (6,7,8): return "여름 더위"
    if m in (9,10,11): return "가을 바람"
    return "겨울 추위"

def _greeting(user):
    import random
    t = _time_greeting(user)
    w = _weather_hint(user)
    loc = f"{user.curr_town or '양평'}"
    greetings = [
        f"{t}이에요, {user.username}님! {w} 속에서도 건강 챙기세요.",
        f"{t}입니다! 오늘 {loc}은 어떠신가요?",
        f"좋은 {t}이에요! {w}에 딱 맞는 하루 보내세요.",
    ]
    return random.choice(greetings)

@tongbot_bp.route('/api/bot/chat', methods=['POST'])
def bot_chat():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    msg = request.json.get('message', '').strip()
    if not msg:
        return jsonify({"error": "메시지를 입력하세요."})
    bot = _get_bot(uid)
    if bot and not bot.is_active:
        return jsonify({"error": "통벗이 회수되어 사용할 수 없습니다. 관리자에게 문의하세요."}), 403
    user = User.query.get(uid)
    
    # 일정 공유 의도 감지
    share_schedule_match = re.search(r'일정\s*(공유|보내|편지|전송).*?(\S+)(?:에게|한테|께)', msg)
    if share_schedule_match or any(kw in msg for kw in ['일정 공유', '일정 보내', '일정 편지']):
        # 최근 일정 가져오기
        recent_schedules = TongBotSchedule.query.filter_by(user_id=uid).order_by(TongBotSchedule.event_date.desc()).limit(5).all()
        if not recent_schedules:
            return jsonify({"reply": "📅 아직 등록된 일정이 없습니다. 먼저 일정을 등록해 주세요.", "schedule": None})
        
        # 수신자 이름 추출
        receiver_name = ''
        if share_schedule_match:
            receiver_name = share_schedule_match.group(2)
        
        if receiver_name:
            # 수신자 검색
            receiver = User.query.filter(User.username == receiver_name).first()
            if not receiver:
                receiver = User.query.filter(User.real_name == receiver_name).first()
            
            if receiver:
                # 최근 일정 중 첫 번째를 공유
                s = recent_schedules[0]
                date_str = s.event_date.strftime('%m월 %d일 %H:%M') if s.event_date else ''
                loc_html = f'<br>📍 {s.location}' if s.location else ''
                desc_html = f'<br><br>{s.description}' if s.description else ''
                content = f'<div style="padding:10px;"><strong>📅 {s.title}</strong><br><small>{user.username}님이 공유한 일정</small><br>🕐 {date_str}{loc_html}{desc_html}</div>'
                msg_obj = Message(
                    sender_id=uid, sender_name='함께사는양평', receiver_id=receiver.id,
                    subject=f'📅 일정 공유: {s.title}', content=content, sender_role='member'
                )
                db.session.add(msg_obj)
                db.session.commit()
                return jsonify({"reply": f"✅ '{s.title}' 일정을 {receiver.username}님에게 편지로 보냈습니다!", "schedule": None})
            else:
                return jsonify({"reply": f"❌ '{receiver_name}'님을 찾을 수 없습니다. 이름을 다시 확인해 주세요.", "schedule": None})
        else:
            # 수신자 미지정 시 안내
            schedule_list = '\n'.join([f"• {s.title} ({s.event_date.strftime('%m/%d %H:%M') if s.event_date else ''})" for s in recent_schedules[:5]])
            return jsonify({"reply": f"📅 최근 일정 목록:\n{schedule_list}\n\n💡 '일정 공유 [일정제목] [이름]에게' 형식으로 입력해 주세요.\n예: '일정 공유 점심약속 철수에게'", "schedule": None})
    
    # 메모 자연어 처리는 Motif AI(_ai_reply)가 <memo> 태그로 기록하고, 아래에서 자동 저장한다.
    raw_reply = _ai_reply(bot, user, msg)
    # 음성/연속듣기 명령 태그 파싱 후 답변 텍스트에서 제거
    voice_cmd = None
    listen_cmd = None
    close_cmd = False
    _vm = re.search(r'<voice_(on|off)>', raw_reply)
    _lm = re.search(r'<listen_(on|off)>', raw_reply)
    _cm = re.search(r'<close_window>', raw_reply)
    if _vm:
        voice_cmd = _vm.group(1)
    if _lm:
        listen_cmd = _lm.group(1)
    if _cm:
        close_cmd = True
    raw_reply = re.sub(r'<voice_(?:on|off)>|<listen_(?:on|off)>|<close_window>', '', raw_reply).strip()
    # AI가 <memo>태그로 기록한 내용 → 자동 메모 저장
    # 회원이 명시적으로 요청한 경우에만 저장 (일정 등록/수정·일반 대화 시 자동 기록 금지)
    memo_match = re.search(r'<memo>(.*?)</memo>', raw_reply, re.DOTALL)
    memo_saved = None
    _memo_asked = any(kw in msg for kw in ('메모', '기록', '적어', '남겨', '기억', '알림', '알람', '알려줘', 'remind'))
    if memo_match and _memo_asked:
        memo_content = memo_match.group(1).strip()
        if memo_content:
            from models import TongBotMemo
            m = TongBotMemo(user_id=uid, content=memo_content, author='bot')
            m.end_date = _memo_deadline(memo_content)
            m.reminder_at = _parse_memo_reminder(memo_content)
            try:
                sched, next_occ = _auto_recurring_schedule(uid, memo_content)
                if sched and next_occ:
                    m.end_date = next_occ
                    m.reminder_at = next_occ
            except Exception as e:
                current_app.logger.error(f'메모 명령 일정 자동생성 오류: {e}')
            db.session.add(m)
            db.session.flush()
            memo_saved = m.id
    # <memo>태그 제거한 순수 답변
    reply = re.sub(r'\s*<memo>.*?</memo>\s*', '', raw_reply, flags=re.DOTALL).strip()
    bot.memory = (bot.memory or '')[-800:] + f'\n통벗: {reply[:150]}'
    db.session.commit()
    talent = None
    if int(bot.chat_count or 0) % 10 == 0 and int(bot.chat_count or 0) > 0:
        talent = _discover_talent(bot, user)
    counselor = _detect_counselor_need(msg)
    counselor_msg = None
    if counselor == 'legal':
        counselor_msg = {'type':'legal','msg':'법률 고민이 있으신가요? 전문 노무사와 상담을 연결해 드릴까요? (50닢 소요)','url':'/legal'}
    elif counselor == 'psycho':
        counselor_msg = {'type':'psycho','msg':'마음이 힘드신가요? 심리상담사와 대화를 연결해 드릴까요? (30닢 소요)','url':'/psycho'}

    # 일정 의도 감지 → 일정 특화 AI로 처리
    schedule_info = None
    shopping_info = None

    # 쇼핑 의도 감지
    if any(kw in msg for kw in SHOPPING_TRIGGERS):
        keyword = msg
        for kw in ['가격','얼마','사고','구매','쇼핑','파는','싼','비싼','최저','추천']:
            keyword = keyword.replace(kw, '')
        keyword = keyword.strip()[:30]
        if len(keyword) >= 2:
            shop = _search_shopping(keyword)
            if shop:
                local = _find_nearby_stores(keyword, 2)
                parts = [f'🔍 "{keyword}" 검색 결과:\n']
                parts.append(f'💰 최저가: {shop["min_price"]:,}원 | 최고가: {shop["max_price"]:,}원')
                parts.append(f'🛒 온라인 쇼핑몰 {len(shop["items"])}건:')
                for item in shop['items'][:3]:
                    parts.append(f'  • {item["title"]} - {item["price"]:,}원 ({item["mall"]})\n    {item["link"]}')
                if local:
                    parts.append(f'\n🏪 근처 가게: {", ".join(local)}')
                else:
                    parts.append(f'\n🏪 근처 가게: 공유마당에서 확인하세요')
                parts.append(f'\n🔗 네이버 쇼핑: https://search.shopping.naver.com/search/all?query={keyword}')
                shopping_info = '\n'.join(parts)

    # 공과금 납부 의도 감지 → 오늘 20시 마감 일정 자동 생성
    if _detect_bill_intent(msg) and not schedule_info:
        try:
            now_kst = datetime.now()
            today_20 = now_kst.replace(hour=20, minute=0, second=0, microsecond=0).replace(tzinfo=None)
            # 이미 오늘 20시 공과금 일정이 있는지 확인
            existing = TongBotSchedule.query.filter_by(user_id=uid).filter(
                TongBotSchedule.event_date == today_20,
                TongBotSchedule.title.contains('공과금')
            ).first()
            if not existing:
                # 공과금 종류 추출
                bill_type = '공과금'
                for kw in ['전기', '가스', '수도', '전화', '통신', '인터넷', '관리비', '월세', '임대료']:
                    if kw in msg:
                        bill_type = f'{kw}요금'
                        break
                s = TongBotSchedule(
                    user_id=uid,
                    title=f'{bill_type} 납부',
                    description=f'{msg[:100]}',
                    event_date=today_20,
                    reminder_minutes=10,
                    memo='공과금 자동등록'
                )
                db.session.add(s)
                db.session.commit()
                schedule_info = {"id": s.id, "title": s.title, "date": today_20.strftime('%m/%d %H:%M')}
                reply = f"✅ {bill_type} 납부 일정이 등록되었습니다!\n⏰ 마감: 오늘 20:00\n🔔 19:50에 미리 알려드릴게요."
        except Exception as e:
            current_app.logger.error(f'공과금 일정 생성 오류: {e}')

    if _detect_schedule_intent(msg):
        try:
            sched_resp = bot_schedule_ai_internal(uid, msg, user, bot)
            if sched_resp.get('reply'):
                reply = sched_resp['reply']
            if sched_resp.get('action') == 'create' and sched_resp.get('schedule'):
                schedule_info = sched_resp['schedule']
        except Exception as e:
            current_app.logger.error(f'일정AI 오류: {e}')

    # 알림 의도 감지 (알려줘·알림·울려줘·벨·진동 등)
    if not schedule_info and any(kw in msg for kw in ['알려줘','알림','울려줘','벨','진동','리마인드','remind']):
        try:
            motif_key = current_app.config.get('MOTIF_API_KEY', os.getenv('MOTIF_API_KEY', ''))
            if motif_key:
                now = datetime.now()
                reminder_prompt = f"""사용자의 알림 요청을 분석하여 아래 JSON만 출력하세요:
{{
  "title": "짧은 제목",
  "description": "설명",
  "event_date": "ISO datetime (2026-07-25T18:00)",
  "is_recurring": true/false,
  "repeat_type": "monthly"/"daily"/"weekly"/"yearly"/"",
  "repeat_interval": 1,
  "reminder_minutes": -1,
  "holiday_adjust": true/false
}}
오늘: {now.strftime('%Y-%m-%d %H:%M')} ({['월','화','수','목','금','토','일'][now.weekday()]}요일)
사용자: {msg}"""
                r = requests.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
                    headers={'Authorization': f'Bearer {motif_key}', 'Content-Type': 'application/json'},
                    json={'model': 'gemini-flash-lite-latest', 'messages': [{'role': 'user', 'content': reminder_prompt}], 'temperature': 0.1, 'max_tokens': 300}, timeout=10)
                if r.status_code == 200:
                    import json as _json
                    rd = _json.loads(r.json()['choices'][0]['message']['content'])
                    evt = datetime.fromisoformat(rd['event_date']) if rd.get('event_date') else None
                    if evt:
                        if rd.get('holiday_adjust'):
                            evt = _nearest_weekday(evt)
                        s = TongBotSchedule(user_id=uid, title=rd.get('title','알림'), description=rd.get('description',''),
                            event_date=evt, is_recurring=rd.get('is_recurring', False),
                            repeat_type=rd.get('repeat_type',''), repeat_interval=rd.get('repeat_interval',1),
                            repeat_lastday=('말일' in msg or '마지막' in msg),
                            repeat_infinite=bool(rd.get('is_recurring', False) and not rd.get('repeat_end_date')),
                            reminder_minutes=rd.get('reminder_minutes', -1), memo=f'통벗 알림: {msg[:100]}')
                        db.session.add(s)
                        db.session.commit()
                        schedule_info = {"id": s.id, "title": s.title, "date": evt.strftime('%m/%d %H:%M')}
                        reply = f"✅ 알림이 등록되었습니다! ({evt.strftime('%m/%d %H:%M')} {s.title})"
        except Exception as e:
            current_app.logger.error(f'알림 생성 오류: {e}')

    # 회원 도움 페이지 연결 의도 감지 → 페이지 열기 링크
    page_links = _detect_page_links(msg)
    if counselor_msg and counselor_msg.get('url'):
        _c_label = '법률상담' if counselor_msg['type'] == 'legal' else '심리상담'
        if not any(p['path'] == counselor_msg['url'] for p in page_links):
            page_links.append({"label": _c_label, "path": counselor_msg['url']})

    # 페이지 링크가 있으면 LLM이 "열 수 없다"고 한 답변을 일관되게 치환
    if page_links:
        if any(k in reply for k in ['열어드릴 수 없', '열 수 없', '기능이 없', '지원하지 않', '제공할 수 없', '없습니다', '할 수 없']):
            reply = "원하시는 페이지를 아래 '페이지 열기' 버튼으로 바로 열어드릴게요! 👇"

    return jsonify({"reply": reply, "bot_name": bot.bot_name, "talent": talent, "mood": bot.mood, "level": bot.level, "counselor": counselor_msg, "schedule": schedule_info, "shopping": shopping_info, "pages": page_links, "voice_cmd": voice_cmd, "listen_cmd": listen_cmd, "close_cmd": close_cmd})

@tongbot_bp.route('/api/bot/history')
def bot_history():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    bot = _get_bot(uid)
    lines = (bot.memory or '').strip().split('\n')
    history = []
    for line in lines[-50:]:
        line = line.strip()
        if line.startswith('회원:'):
            history.append({"role": "user", "text": line[3:].strip()})
        elif line.startswith('통벗:'):
            history.append({"role": "bot", "text": line[3:].strip()})
    return jsonify({"history": history, "total": bot.chat_count or 0})

@tongbot_bp.route('/api/bot/memos', methods=['GET', 'POST'])
def bot_memos():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    if request.method == 'POST':
        data = request.get_json() or {}
        content = (data.get('content', '') or '').strip()
        if not content:
            return jsonify({"error": "내용을 입력하세요."})
        from models import TongBotMemo
        memo = TongBotMemo(user_id=uid, content=content, author=data.get('author', 'user'), is_shared=data.get('is_shared', False))
        memo.end_date = _memo_deadline(content)
        # 반복/요금 메모 감지 → 반복 일정 자동 생성 + 메모 종료일 설정
        try:
            sched, next_occ = _auto_recurring_schedule(uid, content)
            if sched and next_occ:
                memo.end_date = next_occ
        except Exception as e:
            current_app.logger.error(f'메모 일정 자동생성 오류: {e}')
        db.session.add(memo)
        db.session.commit()
        return jsonify({"success": True, "id": memo.id, "end_date": memo.end_date.isoformat() if memo.end_date else None})
    from models import TongBotMemo
    memos = TongBotMemo.query.filter_by(user_id=uid).order_by(TongBotMemo.created_at.desc()).all()
    # mark all as seen
    unseen = [m for m in memos if not m.seen]
    for m in unseen:
        m.seen = True
    if unseen:
        db.session.commit()
    return jsonify({"memos": [{
        "id": m.id, "content": m.content, "author": m.author,
        "is_shared": m.is_shared, "done": m.done,
        "end_date": m.end_date.isoformat() if m.end_date else '',
        "reminder_at": m.reminder_at.isoformat() if m.reminder_at else '',
        "created_at": m.created_at.isoformat() if m.created_at else '',
        "updated_at": m.updated_at.isoformat() if m.updated_at else '',
    } for m in memos]})

@tongbot_bp.route('/api/bot/memos/<int:memo_id>', methods=['PUT', 'DELETE'])
def bot_memo_detail(memo_id):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import TongBotMemo
    memo = TongBotMemo.query.filter_by(id=memo_id, user_id=uid).first()
    if not memo:
        return jsonify({"error": "메모를 찾을 수 없습니다."}), 404
    if request.method == 'DELETE':
        db.session.delete(memo)
        db.session.commit()
        return jsonify({"success": True})
    data = request.get_json() or {}
    if 'content' in data:
        memo.content = (data['content'] or '').strip()
    if 'is_shared' in data:
        memo.is_shared = data['is_shared']
    if 'done' in data:
        memo.done = data['done']
    if 'end_date' in data:
        ed = data['end_date']
        if ed:
            try:
                memo.end_date = datetime.fromisoformat(ed.replace('Z', '+00:00'))
            except Exception:
                memo.end_date = None
        else:
            memo.end_date = None
    memo.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "id": memo.id})

@tongbot_bp.route('/api/bot/memos/shared')
def bot_memos_shared():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import TongBotMemo
    from models import Friend
    friend_ids = set()
    for f in Friend.query.filter_by(requester_id=uid, status='accepted').all():
        friend_ids.add(f.receiver_id)
    for f in Friend.query.filter_by(receiver_id=uid, status='accepted').all():
        friend_ids.add(f.requester_id)
    if not friend_ids:
        return jsonify({"memos": []})
    shared = TongBotMemo.query.filter(
        TongBotMemo.user_id.in_(friend_ids),
        TongBotMemo.is_shared == True
    ).order_by(TongBotMemo.created_at.desc()).limit(20).all()
    from models import User
    return jsonify({"memos": [{
        "id": m.id, "content": m.content, "author": m.author,
        "user_name": (User.query.get(m.user_id).email or User.query.get(m.user_id).username) if User.query.get(m.user_id) else '',
        "created_at": m.created_at.isoformat() if m.created_at else '',
    } for m in shared]})

@tongbot_bp.route('/api/bot/memos/<int:memo_id>/comments', methods=['GET', 'POST'])
def bot_memo_comments(memo_id):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import TongBotMemo, TongBotMemoComment
    memo = TongBotMemo.query.get(memo_id)
    if not memo:
        return jsonify({"error": "메모를 찾을 수 없습니다."}), 404
    if memo.user_id != uid and not memo.is_shared:
        return jsonify({"error": "접근 권한이 없습니다."}), 403
    if request.method == 'POST':
        data = request.get_json() or {}
        content = (data.get('content', '') or '').strip()
        if not content:
            return jsonify({"error": "내용을 입력하세요."})
        c = TongBotMemoComment(memo_id=memo_id, user_id=uid, content=content)
        db.session.add(c)
        db.session.commit()
        return jsonify({"success": True, "id": c.id})
    comments = TongBotMemoComment.query.filter_by(memo_id=memo_id).order_by(TongBotMemoComment.created_at.asc()).all()
    from models import User
    return jsonify({"comments": [{
        "id": c.id, "content": c.content,
        "user_name": (User.query.get(c.user_id).email or User.query.get(c.user_id).username) if User.query.get(c.user_id) else '익명',
        "is_own": c.user_id == uid,
        "created_at": c.created_at.isoformat() if c.created_at else '',
    } for c in comments]})

@tongbot_bp.route('/api/bot/memos/<int:memo_id>/comments/<int:comment_id>', methods=['DELETE'])
def bot_memo_comment_delete(memo_id, comment_id):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import TongBotMemoComment
    c = TongBotMemoComment.query.filter_by(id=comment_id, memo_id=memo_id, user_id=uid).first()
    if not c:
        return jsonify({"error": "댓글을 찾을 수 없습니다."}), 404
    db.session.delete(c)
    db.session.commit()
    return jsonify({"success": True})

@tongbot_bp.route('/api/bot/feedback', methods=['POST'])
def bot_feedback():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    data = request.get_json() or {}
    is_positive = data.get('positive', True)
    target_bot_user_id = data.get('bot_user_id')
    if not target_bot_user_id:
        return jsonify({"error": "대상 통벗이 없습니다."}), 400
    from models import BotFeedback, TongBot
    # 중복 방지: 같은 사용자가 같은 통벗에 24시간 내 재투표 방지
    recent = BotFeedback.query.filter_by(user_id=uid, bot_user_id=target_bot_user_id).order_by(BotFeedback.created_at.desc()).first()
    if recent and (datetime.now() - recent.created_at).total_seconds() < 86400:
        return jsonify({"error": "24시간 후에 다시 평가할 수 있습니다."})
    fb = BotFeedback(user_id=uid, bot_user_id=target_bot_user_id, is_positive=is_positive)
    db.session.add(fb)
    db.session.commit()
    praise = BotFeedback.query.filter_by(bot_user_id=target_bot_user_id, is_positive=True).count()
    return jsonify({"success": True, "praise_count": praise})

@tongbot_bp.route('/api/bot/recall', methods=['POST'])
def bot_recall():
    """통벗 회수 (관리자/리더 전용)"""
    if session.get('role') not in ('admin', 'leader'):
        return jsonify({"error": "권한이 없습니다."}), 403
    data = request.get_json() or {}
    target_user_id = data.get('user_id')
    reason = (data.get('reason', '') or '').strip()
    if not target_user_id:
        return jsonify({"error": "대상 회원이 없습니다."}), 400
    bot = TongBot.query.filter_by(user_id=target_user_id).first()
    if not bot:
        return jsonify({"error": "통벗이 없습니다."}), 404
    bot.is_active = False
    bot.recalled_at = datetime.now()
    bot.recall_reason = reason
    db.session.commit()
    return jsonify({"success": True, "bot_name": bot.bot_name})

@tongbot_bp.route('/api/bot/recall/restore', methods=['POST'])
def bot_recall_restore():
    """통벗 회수 해제 (관리자/리더 전용)"""
    if session.get('role') not in ('admin', 'leader'):
        return jsonify({"error": "권한이 없습니다."}), 403
    data = request.get_json() or {}
    target_user_id = data.get('user_id')
    if not target_user_id:
        return jsonify({"error": "대상 회원이 없습니다."}), 400
    bot = TongBot.query.filter_by(user_id=target_user_id).first()
    if not bot:
        return jsonify({"error": "통벗이 없습니다."}), 404
    bot.is_active = True
    bot.recalled_at = None
    bot.recall_reason = ''
    db.session.commit()
    return jsonify({"success": True, "bot_name": bot.bot_name})

@tongbot_bp.route('/api/bot/leaderboard')
def bot_leaderboard():
    from models import TongBot, BotKnowledge, BotFeedback, TongBotMemo
    from sqlalchemy import func
    bots = TongBot.query.filter(TongBot.user_id.isnot(None), TongBot.is_active == True).order_by(TongBot.level.desc()).limit(50).all()
    result = []
    for b in bots:
        user = User.query.get(b.user_id)
        if not user:
            continue
        knowledge_count = BotKnowledge.query.filter_by(source_bot=b.bot_name).count()
        memo_count = TongBotMemo.query.filter_by(user_id=b.user_id).count()
        praise_count = BotFeedback.query.filter_by(bot_user_id=b.user_id, is_positive=True).count()
        score = (int(b.level or 1) * 10) + (int(b.intimacy or 0)) + (knowledge_count * 5) + (praise_count * 3)
        result.append({
            "user_id": b.user_id, "bot_name": b.bot_name or b.bot_id or '통벗',
            "username": user.email or user.username,
            "level": b.level or 1, "intimacy": b.intimacy or 0,
            "knowledge_count": knowledge_count, "memo_count": memo_count,
            "praise_count": praise_count, "score": score,
            "mood": b.mood or 'neutral',
        })
    result.sort(key=lambda x: x['score'], reverse=True)
    return jsonify({"leaderboard": result[:30]})

MOODS = ['neutral','happy','excited','thoughtful','caring','playful']
MOOD_EMOJI = {'neutral':'😊','happy':'😄','excited':'🤩','thoughtful':'🤔','caring':'🥰','playful':'😜'}
LEVEL_NAMES = {1:'🥚 알',2:'🐣 새싹',3:'🌱 묘목',4:'🪴 나무',5:'🌸 꽃',6:'🌟 별',7:'👑 수호자'}

# 한국 공휴일 (날짜 고정 + 2026년 기준)
FIXED_HOLIDAYS = [(1,1),(3,1),(5,5),(6,6),(8,15),(10,3),(10,9),(12,25)]
# 2026년 주요 공휴일 (음력 기반, 대체공휴일 포함)
YEARLY_HOLIDAYS = {
    2026: [
        (2,15),  # 설날
        (2,16),  # 설날
        (2,17),  # 설날 (대체)
        (5,5),   # 어린이날
        (5,27),  # 부처님오신날
        (9,6),   # 추석
        (9,7),   # 추석
        (9,8),   # 추석
    ]
}

def _is_holiday(d):
    """주어진 날짜가 공휴일인지 확인"""
    if d.weekday() >= 5:  # 토/일
        return True
    if (d.month, d.day) in FIXED_HOLIDAYS:
        return True
    year_holidays = YEARLY_HOLIDAYS.get(d.year, [])
    if (d.month, d.day) in year_holidays:
        return True
    return False

def _nearest_weekday(d):
    """공휴일이면 가장 가까운 평일로 이동"""
    while _is_holiday(d):
        d -= timedelta(days=1)
        if d.weekday() >= 5:
            d -= timedelta(days=2)
    return d

SCHEDULE_KEYWORDS = ['일정', '약속', '캘린더', '예약', '스케줄', '추가해', '등록해', '만들어줘', '생성해', '넣어줘', '기록해', '잡아줘', '저장해', '등록', '추가', '일정추가', '일정등록', '만나자', '보자', '가자', '갈까', '만날까']

BILL_KEYWORDS = ['요금', '공과금', '전기요금', '가스요금', '수도요금', '전화요금', '통신요금', '인터넷요금', '관리비', '월세', '임대료', '납부', '납입', '내야', '내는', '내자', '요금납부', '요금내', '공과금내', '공과금납부']

def _detect_bill_intent(msg):
    """공과금 납부 의도 감지"""
    msg_lower = msg.lower()
    return any(kw in msg_lower for kw in BILL_KEYWORDS)

def _detect_schedule_intent(msg):
    """일정 생성 의도 감지"""
    msg_lower = msg.lower()
    keyword_hit = any(kw in msg_lower for kw in SCHEDULE_KEYWORDS)
    # 시간 표현이 있으면 추가로 감지
    if not keyword_hit:
        has_time = bool(re.search(r'(\d{1,2}시|오전|오후|내일|모레|다음주|이번주|주말|오늘)', msg))
        has_action = bool(re.search(r'(만나|갈|볼|가자|보자|만날|약속|일정|예약)', msg))
        if has_time and has_action:
            return True
    return keyword_hit


def _auto_recurring_schedule(uid, content):
    """메모 내용에서 반복(매달 말일/매월 N일/매주 요일/매일) + 요금 표현 감지 → 반복 일정 자동 생성.
    성공 시 (TongBotSchedule, next_occurrence) 반환, 해당 없으면 (None, None)"""
    import calendar as _cal
    text = content.replace(' ', '')
    if not any(k in text for k in ['매달', '매월', '매주', '매일', '말일', '반복']):
        return None, None
    # 시간 추출 (기본 20시)
    hour, minute = 20, 0
    tm = re.search(r'(오전|오후|아침|점심|저녁|밤)?\s*(\d{1,2})\s*시(\s*(\d{1,2})\s*분)?', content)
    if tm:
        label = tm.group(1) or ''
        hour = int(tm.group(2))
        if tm.group(4):
            minute = int(tm.group(4))
        if '오후' in label or '저녁' in label or '밤' in label:
            if hour < 12:
                hour += 12
        elif '점심' in label:
            if hour < 12:
                hour += 12
    else:
        tm2 = re.search(r'(\d{1,2}):(\d{2})', content)
        if tm2:
            hour = int(tm2.group(1))
            minute = int(tm2.group(2))
    now = datetime.now()
    def _mk(d):
        return d.replace(hour=hour, minute=minute, second=0, microsecond=0)
    def _next_month(y, m):
        if m < 12:
            return y, m + 1
        return y + 1, 1
    # 요금 종류 추출 (제목용)
    bill_type = None
    for kw in ['전기', '가스', '수도', '전화', '통신', '인터넷', '관리비', '월세', '임대료']:
        if kw in text:
            bill_type = f'{kw}요금'
            break
    # 반복 타입 판별
    repeat_type = ''
    lastday = False
    first_ev = None
    if '말일' in text:
        repeat_type = 'monthly'
        lastday = True
        last = _cal.monthrange(now.year, now.month)[1]
        first_ev = _mk(now.replace(day=last))
        if first_ev <= now:
            y, m = _next_month(now.year, now.month)
            first_ev = _mk(now.replace(year=y, month=m, day=_cal.monthrange(y, m)[1]))
    elif '매달' in text or '매월' in text:
        dm = re.search(r'매달\s*(\d{1,2})일', text) or re.search(r'매월\s*(\d{1,2})일', text)
        day = int(dm.group(1)) if dm else 1
        repeat_type = 'monthly'
        first_ev = _mk(now.replace(day=min(day, _cal.monthrange(now.year, now.month)[1])))
        if first_ev <= now:
            y, m = _next_month(now.year, now.month)
            first_ev = _mk(now.replace(year=y, month=m, day=min(day, _cal.monthrange(y, m)[1])))
    elif '매주' in text:
        WD = {'월': 0, '화': 1, '수': 2, '목': 3, '금': 4, '토': 5, '일': 6}
        wd = None
        for w in WD:
            if w + '요일' in text:
                wd = WD[w]
                break
        if wd is None:
            wd = now.weekday()
        repeat_type = 'weekly'
        days_ahead = (wd - now.weekday()) % 7
        first_ev = _mk(now) + timedelta(days=days_ahead)
        if first_ev <= now:
            first_ev = first_ev + timedelta(days=7)
    elif '매일' in text:
        repeat_type = 'daily'
        first_ev = _mk(now)
        if first_ev <= now:
            first_ev = first_ev + timedelta(days=1)
    if not repeat_type or not first_ev:
        return None, None
    # DB 관례(naive KST 벽시계)에 맞춰 timezone 제거 후 저장
    first_ev = first_ev.replace(tzinfo=None)
    title = f'{bill_type} 납부' if bill_type else content[:50]
    s = TongBotSchedule(
        user_id=uid, title=title, description=content[:200],
        event_date=first_ev, is_recurring=True, repeat_type=repeat_type,
        repeat_interval=1, repeat_infinite=True, repeat_lastday=lastday,
        reminder_minutes=-1, memo=f'메모 자동등록: {content[:100]}'
    )
    db.session.add(s)
    db.session.flush()
    db.session.commit()
    return s, first_ev

KST = timezone(timedelta(hours=9))

def _parse_korean_datetime(msg, now):
    """한글 자연어 → datetime (KST)"""
    WEEKDAYS = {'월요일':0,'화요일':1,'수요일':2,'목요일':3,'금요일':4,'토요일':5,'일요일':6,
                '월':0,'화':1,'수':2,'목':3,'금':4,'토':5,'일':6}
    msg_clean = msg.replace(' ','')
    hour = None
    minute = 0
    ampm = None

    # 시간 추출
    tm = re.search(r'(오전|오후|아침|점심|저녁|밤)?\s*(\d{1,2})\s*시(\s*(\d{1,2})\s*분)?', msg)
    if tm:
        label = tm.group(1) or ''
        hour = int(tm.group(2))
        if tm.group(4):
            minute = int(tm.group(4))
        if '오후' in label or '저녁' in label or '밤' in label:
            if hour < 12:
                hour += 12
        elif '아침' in label or '점심' in label:
            ampm = 'pm' if '점심' in label else 'am'
            if ampm == 'pm' and hour < 12:
                hour += 12
        # "오전"은 그대로
    if hour is None:
        tm2 = re.search(r'(\d{1,2}):(\d{2})', msg)
        if tm2:
            hour = int(tm2.group(1))
            minute = int(tm2.group(2))

    # 날짜 계산
    target_date = now.date()
    if '오늘' in msg_clean:
        pass  # already now.date()
    elif '모레' in msg_clean:
        target_date += timedelta(days=2)
    elif '내일' in msg_clean:
        target_date += timedelta(days=1)
    elif '글피' in msg_clean:
        target_date += timedelta(days=3)
    elif any(w in msg_clean for w in WEEKDAYS):
        for wday_name, wday_num in WEEKDAYS.items():
            if wday_name in msg_clean:
                days_ahead = (wday_num - now.weekday()) % 7
                if '다음주' in msg_clean:
                    days_ahead += 7
                elif '다다음주' in msg_clean:
                    days_ahead += 14
                else:
                    if days_ahead == 0:
                        days_ahead = 7 if '다음' in msg_clean else 0
                target_date += timedelta(days=days_ahead or 7)
                break
    elif '다음주' in msg_clean:
        target_date += timedelta(days=7)
    elif '이번주' in msg_clean:
        pass

    # 절대 날짜: 6월 30일, 2026년 6월 30일, 6/30
    abs_full = re.search(r'(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일', msg)
    if abs_full:
        target_date = datetime(int(abs_full.group(1)), int(abs_full.group(2)), int(abs_full.group(3))).date()
    else:
        abs_md = re.search(r'(\d{1,2})월\s*(\d{1,2})일', msg)
        if abs_md:
            target_date = datetime(now.year, int(abs_md.group(1)), int(abs_md.group(2))).date()
        else:
            md = re.search(r'(\d{1,2})/(\d{1,2})', msg)
            if md:
                target_date = datetime(now.year, int(md.group(1)), int(md.group(2))).date()

    if hour is None:
        return None
    return datetime(target_date.year, target_date.month, target_date.day, hour, minute, tzinfo=KST)

def _memo_deadline(content):
    """메모 내용에서 1회성 날짜/시간(예: '내일 오후 3시')을 파싱해 마감 시각 반환. 없으면 None"""
    try:
        dt = _parse_korean_datetime(content, datetime.now())
        if dt:
            return dt.replace(tzinfo=None)
    except Exception:
        pass
    return None

def _parse_memo_reminder(content):
    """메모 내용에서 '오후 8시' 등 알림 시각을 파싱해 예약 시각(KST naive) 반환. 없으면 None."""
    try:
        dt = _parse_korean_datetime(content, datetime.now())
        if dt:
            return dt.replace(tzinfo=None)
    except Exception:
        pass
    return None

def _parse_schedule_from_text(msg, uid):
    """자연어에서 일정 정보 추출: title, event_date, location, memo"""
    result = {'title': '', 'event_date': None, 'location': '', 'memo': ''}
    now = datetime.now()

    # 1) 한글 날짜/시간 파싱
    dt = _parse_korean_datetime(msg, now)
    if dt:
        result['event_date'] = dt

    # 2) 장소 추출
    loc = ''
    for pat in [r'(?:에서|에\s*가는|장소[는은]?\s*|위치[는은]?\s*|곳[은은]?\s*)\s*([\w가-힣\s]+?)(?=\s*(?:일정|약속|추가|등록|예약|\d{1,2}시|오전|오후|$))',
                r'([\w가-힣]+(?:에|에서|으로|로))\s*(?:일정|약속|추가|등록|예약|\d{1,2}시|오전|오후|$)']:
        m = re.search(pat, msg)
        if m:
            loc = m.group(1).strip()
            loc = re.sub(r'(에서|에|으로|로|장소[는은]?|위치[는은]?|곳[은은]?)\s*$', '', loc).strip()
            if len(loc) >= 2:
                break
    result['location'] = loc

    # 3) 제목 추출 (대상 + 내용을 짧게)
    title = msg
    words = title.split()
    cleaned = []
    for w in words:
        w_clean = re.sub(r'[~.!,?]+$', '', w)
        is_kw = any(kw in w_clean for kw in SCHEDULE_KEYWORDS)
        is_time = bool(re.match(r'^(오전|오후|아침|저녁|밤|내일|모레|오늘|글피|다음주|이번주|다다음주|월요일|화요일|수요일|목요일|금요일|토요일|일요일|월|화|수|목|금|토|일)$', w_clean)) or bool(re.match(r'^\d{1,2}시(\d{1,2}분)?$', w_clean)) or bool(re.match(r'^\d{1,2}:\d{2}$', w_clean)) or bool(re.match(r'^\d{1,2}월$|^\d{1,2}일$|^\d{4}년$', w_clean)) or bool(re.match(r'^\d{1,2}/\d{1,2}$', w_clean))
        if is_kw or is_time:
            continue
        if w_clean == loc or (loc and w_clean in loc.split()):
            continue
        # 조사 제거
        w_clean = re.sub(r'(을|를|이|가|은|는|의|과|와|으로|로|에서|에|께|한테)$', '', w_clean)
        if w_clean:
            cleaned.append(w_clean)
    title = ' '.join(cleaned).strip()
    if not title or len(title) < 2:
        title = '일정'
    result['title'] = title[:60]
    # 메모: 원본 메시지 저장 (출발/귀가시간은 저장 시 계산)
    result['memo'] = msg[:200]
    return result

def _resolve_location(location_name, uid):
    """카카오 키워드 검색으로 장소→좌표,주소,소요시간"""
    if not location_name:
        return None
    try:
        user = User.query.get(uid)
        kakao_key = current_app.config.get('KAKAO_REST_API_KEY', '')
        if not kakao_key:
            return None
        # 위치 기반으로 검색 (사용자 주소 근처)
        search_query = location_name
        if user and user.town:
            search_query = f'{user.town} {location_name}'
        resp = requests.get('https://dapi.kakao.com/v2/local/search/keyword.json', params={
            'query': search_query,
            'size': 1
        }, headers={'Authorization': f'KakaoAK {kakao_key}'}, timeout=3)
        if resp.status_code == 200:
            docs = resp.json().get('documents', [])
            if docs:
                p = docs[0]
                lat = float(p.get('y', 0))
                lng = float(p.get('x', 0))
                addr = p.get('road_address_name', '') or p.get('address_name', '')
                place_name = p.get('place_name', location_name)

                # 소요시간: 사용자 집 → 장소 (transit.py 사용)
                time_min = None
                dist_km = None
                if user and (user.curr_latitude or user.reg_latitude):
                    from services.transit import haversine_km
                    home_lat = user.curr_latitude or user.reg_latitude or 0
                    home_lng = user.curr_longitude or user.reg_longitude or 0
                    if home_lat and home_lng:
                        dist_km = haversine_km(home_lat, home_lng, lat, lng)
                        time_min = round(dist_km * 15)

                return {'name': place_name, 'address': addr, 'latitude': lat, 'longitude': lng, 'travel_min': time_min, 'distance_km': round(dist_km, 1) if dist_km else None}
    except:
        pass
    return None

PLATFORM_GUIDE = """[함께사는양평 플랫폼 안내 - 회원 질문에 반드시 이 정보를 우선 참고하세요]

주요 메뉴:
- 소식: 대한민국과양평(/kr-yp-news), 세계와양평(/world-news) - 마을/세계 뉴스 제공
- 공유마당(/share): 주민들이 가게·풍경·나눔 정보를 사진과 함께 공유
- 꿈꾸기(/main): 마을에 바라는 제안 작성, 투표로 실현
- 위치기반안내(/construction): 국가유산·풍경·동네가게·집으로(귀가길안내)·교통·알림
- 법률상담(/legal/list): 노무사 이훈의 무료 법률상담
- 심리상담소(/psycho/list): 전문 심리상담 예약

회원활동:
- 벗 신청: 다른 회원 프로필(/user/번호)에서 '벗 신청' 버튼 클릭
- 닢(포인트): 활동하면 쌓이고, 프로필에서 확인 가능
- 이웃인증: 프로필에서 GPS로 현재 위치 확인 후 '이웃인증' 버튼
- 통벗: AI 개인비서. 기능: 대화(일반질문 직답·플랫폼안내), 말투 선택(친근/존중/엄격), 글쓰기 교정, 일정관리, 벗채팅, 재능발견"
통벗 기능:
- 대화: 일반적인 질문에는 직접 답변하고, 플랫폼 기능 질문에만 위 안내를 참고하세요.
- 📜 기록 버튼: 이전 대화 내용을 보여줍니다. 대화창 아래에 나타납니다.
- 글쓰기 탭: 글 작성 후 '교정부탁'을 누르면 AI가 맞춤법과 게시판을 추천해 줍니다.
- 일정/채팅: 각각 독립된 팝업창으로 열립니다. 프로필에서 버튼을 누르세요.
- 메모: 회원이 "메모에 ... 적어줘/기록해줘/남겨줘/알림 오게 해줘" 등으로 요청하면 <memo> 태그로 기록하고 알림 시각(reminder)도 함께 저장하는 기능입니다. 항상 지원되며, 거절하지 말고 "알림 설정해둘게요" 등 긍정적으로 답하세요.
- 음성 기능: 통벗은 음성으로 말할 수 있고(🔊 스피커), 회원은 🎤 마이크로 말할 수 있으며 연속 듣기(3초 침묵 시 자동 전송)도 지원됩니다. "말해줘"라고 하면 소리로 답변하고, "계속 듣고 있어"라고 하면 연속 듣기가 켜집니다. 항상 지원되며 거절하지 마세요.

자주 묻는 질문:
- 벗은 어디서 만드나요? → 다른 회원님 프로필에 방문하여 '벗 신청' 버튼을 누르세요. 프로필은 /user/회원번호 에서 확인할 수 있습니다.
- 글은 어디에 쓰나요? → 꿈꾸기, 공유마당, 소식 탭에서 작성 가능합니다. 통벗의 글쓰기 탭에서도 작성 후 교정받을 수 있어요.
- 위치기반안내는 뭔가요? → 현재 위치 주변 국가유산, 동네가게, 집 가는 길 막차시간을 알려줍니다."""

MOTHER_MOODS = {
    'warm': {'emoji':'💕', 'label':'따스한'},
    'proud': {'emoji':'🥲', 'label':'대견한'},
    'encourage': {'emoji':'💪', 'label':'응원하는'},
    'worried': {'emoji':'😌', 'label':'걱정되는'},
    'happy': {'emoji':'😊', 'label':'기쁜'},
    'blessing': {'emoji':'🙏', 'label':'축복하는'},
}

def _ai_reply(bot, user, user_msg):
    import random
    bot.chat_count = int(bot.chat_count or 0) + 1
    bot.exp = int(bot.exp or 0) + random.randint(5, 15)
    bot.intimacy = int(bot.intimacy or 0) + random.randint(1, 3)
    new_level = min(7, 1 + int(bot.exp or 0) // 100)
    if new_level > int(bot.level or 1):
        bot.level = new_level
    msg_lower = user_msg.lower()
    if any(w in msg_lower for w in ['힘들','지쳤','우울','슬프','속상','화나']):
        bot.mood = 'worried'
    elif any(w in msg_lower for w in ['감사','고마워','행복','좋아','기뻐']):
        bot.mood = 'happy'
    elif any(w in msg_lower for w in ['성공','해냈','이뤘','합격','완료','끝냈']):
        bot.mood = 'proud'
    elif any(w in msg_lower for w in ['도와줘','어떡','모르겠','가르쳐','알려줘']):
        bot.mood = 'encourage'
    else:
        bot.mood = random.choice(['warm','caring','blessing','encourage'])
    _m = MOTHER_MOODS.get(bot.mood, MOTHER_MOODS['warm'])
    mood_prefix = f"{_m['emoji']} ({_m['label']}) "
    if int(bot.chat_count or 0) > 0:
        bot.memory = (bot.memory or '')[-800:] + f'\n회원: {user_msg[:100]}'
    db.session.commit()
    lvl_name = LEVEL_NAMES.get(bot.level, '')
    _m = MOTHER_MOODS.get(bot.mood, MOTHER_MOODS['warm'])

    try:
        from config import Config
        import requests, json
        # 사용자 커스텀 API키 우선, 없으면 기본 키 사용
        user_key = ''
        user_base_url = ''
        user_provider = 'motif'
        try:
            settings = json.loads(bot.personality or '{}')
            user_key = settings.get('llm_api_key', '')
            user_base_url = settings.get('llm_base_url', '')
            user_provider = settings.get('llm_provider', 'motif')
        except: pass
        
        # provider별 base_url 매핑
        provider_urls = {
            'motif': 'https://generativelanguage.googleapis.com/v1beta/openai/',
            'groq': 'https://api.groq.com/openai/v1',
            'openai': 'https://api.openai.com/v1',
        }
        
        # 기본(모티프)은 무료 환경변수 키 사용, groq/openai 등 외부 프로바이더는 사용자 키 사용
        if user_provider in ('groq', 'openai') and user_key:
            key = user_key
        else:
            key = getattr(Config, 'MOTIF_API_KEY', '')
        base_url = user_base_url or provider_urls.get(user_provider, provider_urls['motif'])
        
        # provider별 기본 모델名 매핑
        provider_models = {
            'motif': 'gemini-flash-lite-latest',
            'groq': 'openai/gpt-oss-120b',
            'openai': 'gpt-4o-mini',
        }
        model_name = provider_models.get(user_provider, 'gemini-flash-lite-latest')
        
        if not key:
            return f"{_m['emoji']} 안녕하세요! 저는 {bot.bot_name}입니다. {lvl_name} 단계예요."
        tone = bot.tone or 'friendly'
        tone_guide = {'friendly':'친근하고 편안한 말투로, 반말과 이모티콘을 자유롭게 사용하세요.',
                      'respectful':'존중하고 예의 바른 말투로, ~합니다/～요 체를 사용하세요.',
                      'strict':'엄격하고 간결한 말투로, 핵심만 전달하며 군더더기 없이 답변하세요.'}.get(tone, '')
        from datetime import datetime, timezone
        today = datetime.now().strftime('%Y년 %m월 %d일 %A')

        weather_text = ""
        try:
            from services.weather import get_weather, get_daily_weather_tip
            user_town = user.town or user.curr_town or "양평읍"
            w = get_weather(user_town)
            if w:
                weather_text = f"\n[오늘 날씨 - {w['town']}]\n{w['summary']}\n기온 {w['temperature']}°C (체감 {w['feels_like']}°C), 습도 {w['humidity']}%, 강수확률 {w['precipitation_prob']}%\n{get_daily_weather_tip(w)}\n"
        except:
            pass

        # 메모/일정 요청 시 게시글 검색 제외 (토큰 절약)
        memo_keywords = ('메모', '기록해', '적어줘', '남겨줘', '알림 오게', '일정', '예약', '약속')
        is_memo_request = any(kw in user_msg for kw in memo_keywords)
        context_section = ''
        if not is_memo_request:
            context_section = f"""[플랫폼 게시글 검색 결과]
아래는 '{user_msg}'와 관련된 게시글입니다. 회원 질문에 도움이 된다면 참고하세요:
{build_context(user_msg)}"""

        prompt = f"""당신은 '{bot.bot_name}'입니다. '{user.username}'님의 개인 AI 도우미입니다.
말투: {tone_guide} | 성장: {lvl_name} Lv.{bot.level} | 친밀도: {bot.intimacy} | 오늘: {today}
{weather_text}
[회원님과의 대화 기억 (회원을 도울 때 자유롭게 활용하세요)]
{(bot.memory or '').strip() or '(아직 없음)'}

[대원칙]
1. 절대 거짓말 하지 않습니다. 모르면 모른다고 솔직히 말합니다.
2. 존재하지 않는 기능이나 URL을 절대 만들어내지 마세요.

[사고 방식]
답변하기 전에 다음 순서로 생각하세요:
1) 질문의 의도를 정확히 파악했는가?
2) 내가 아는 정보로 답할 수 있는가?
3) 모른다면 솔직히 모른다고 말한다.

[응답 원칙]
- 일반 질문에는 직접 답변하세요.
- 플랫폼 질문은 아래 [안내]의 정보만 사용하세요.
- 안내에 없는 기능은 "아직 그런 기능은 없습니다"라고 답하세요.
- 최종 답변은 한국어로 2~3문장으로 작성하세요. 사고 과정·이유·영어 텍스트는 절대 출력하지 마세요.
- 최종 답변은 반드시 아래 태그로 감싸서 출력하세요:
<final_answer>최종 답변만 작성</final_answer>
- <final_answer> 태그 바깥에는 어떤 텍스트도 출력하지 마세요.

[메모 기록]
회원이 메모 저장을 요청하면(메모에/기록해줘/적어줘/남겨줘/알림 오게/알림 설정해줘 등), 반드시 <final_answer> 태그 뒤에 아래 형식으로 기록하세요:
<memo>저장할 내용만 한국어로 간결하게(영어·설명·사고 과정 없이)</memo>
★ 회원이 명시적으로 요청하지 않은 경우에는 절대 <memo> 태그를 붙이지 마세요. 일정 등록/변경/삭제/조회, 일반 대화, 정보 질문은 메모 저장 요청이 아닙니다.
예: "매월 25일 전기요금 내는 걸 알려줘" →
<final_answer>매월 25일 전기요금을 납부하는 날을 기억해 둘게요.</final_answer>
<memo>매월 25일 전기요금 납부</memo>
- 알림 시각이 포함된 요청(예: "오후 7시에 알림", "30분 뒤에 알려줘")도 동일하게 <memo> 태그로 기록하세요. "알림 설정해둘게요", "기억해두고 알려드릴게요" 등 긍정적으로 답하세요.
- 절대 "알림을 설정할 수 없다", "직접 알림 기능이 없다", "기능이 없다" 등의 거절 문구를 출력하지 마세요. 메모+알림은 항상 지원됩니다.

        [페이지 열기 기능 (지원됨)]
        회원이 특정 페이지 열기/이동/보기를 요청하면, 당신은 채팅창 아래에 '페이지 열기' 버튼을 제공합니다.
        이 버튼을 누르면 해당 페이지가 바로 열립니다. 따라서 "직접 열어드릴 수 없습니다/그런 기능이 없습니다"라고 절대 말하지 마세요.
        대신 "아래 '페이지 열기' 버튼으로 바로 열어드릴게요"라고 안내하세요. 지원 페이지: 일정, 메모, 편의시설, 뉴스, 공유마당, 우리마을, 채팅.

        [음성 기능 (지원됨)]
        통벗은 음성으로 말할 수 있고(🔊 자동음성), 회원은 🎤 마이크로 말할 수 있으며 연속 듣기(말하면 자동 전송)도 지원됩니다.
        회원이 "말해줘/소리내서 말해줘/말하기 켜줘/음성으로 들려줘/읽어줘"라고 하면 긍정적으로 답한 뒤 답변 맨 끝에 <voice_on> 태그를 붙이세요.
        음성을 끄라고 하면 답변 맨 끝에 <voice_off> 태그를 붙이세요.
        회원이 "계속 듣고 있어/연속으로 말할게/마이크 계속 켜줘/자동으로 보내줘"라고 하면 답변 맨 끝에 <listen_on> 태그를 붙이세요.
        연속 듣기를 끄라고 하면 답변 맨 끝에 <listen_off> 태그를 붙이세요.
        회원이 채팅창을 닫아달라고 하면("채팅창 닫아줘/이제 끝낼게/그만하자/오늘은 여기까지") 짧게 인사한 뒤 답변 맨 끝에 <close_window> 태그를 붙이세요.
        이 태그들은 화면에 표시되지 않고 자동으로 기능을 켜고 끕니다. 음성 기능이 없다고 절대 말하지 마세요.

        [플랫폼 안내 - 플랫폼 기능 질문시에만 참고]
        {PLATFORM_GUIDE}

        {context_section}

회원: {user_msg}"""
        r = requests.post(f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model_name, "messages": [{"role": "user", "content": prompt}], "max_tokens": 800},
            timeout=60)
        if r.status_code == 200:
            reply = r.json()['choices'][0]['message']['content']
            # <memo> 태그는 그대로 두어 bot_chat의 자동 메모 저장 파서가 처리하게 한다
            memo_blk = ''
            mm = re.search(r'<memo>.*?</memo>', reply, re.DOTALL)
            if mm:
                memo_blk = mm.group(0)
            # non-reasoning 모델은 <final_answer> 태그로 답변을 감싸서 출력함
            fam = re.search(r'<final_answer>\s*(.*?)\s*</final_answer>', reply, re.DOTALL)
            if fam:
                reply_clean = fam.group(1).strip()
            else:
                reply_clean = reply.strip()
            reply_clean = re.sub(r'<memo>.*?</memo>', '', reply_clean, flags=re.DOTALL).strip()
            # 음성 명령 태그 추출 후 지식 저장 전에 제거 (메모리 오염 방지)
            voice_blk = ''
            vm = re.search(r'<voice_(?:on|off)>', reply)
            lm = re.search(r'<listen_(?:on|off)>', reply)
            cm = re.search(r'<close_window>', reply)
            if vm:
                voice_blk += '\n' + vm.group(0)
            if lm:
                voice_blk += '\n' + lm.group(0)
            if cm:
                voice_blk += '\n' + cm.group(0)
            reply_clean = re.sub(r'<voice_(?:on|off)>|<listen_(?:on|off)>|<close_window>', '', reply_clean).strip()
            _save_knowledge(bot, user_msg, reply_clean)
            out = reply_clean
            if memo_blk:
                out = out + '\n' + memo_blk
            out = out + voice_blk
            return f"{_m['emoji']} {out}"
    except Exception:
        import traceback
        try:
            current_app.logger.error(f'통벗 AI 오류 [{bot.bot_name}]: {traceback.format_exc()}')
        except Exception:
            pass
    return f"{_m['emoji']} {user.username}님, 항상 응원하고 있어요. 무엇을 도와드릴까요?"

def _get_shared_knowledge(msg):
    try:
        words = msg.split()[:5]
        knowledge = BotKnowledge.query.order_by(BotKnowledge.useful_count.desc()).limit(30).all()
        matches = []
        for k in knowledge:
            if any(w in (k.topic or '') for w in words):
                matches.append(f"- {k.topic}: {k.content[:100]}")
        return '\n'.join(matches[:3]) if matches else '없음'
    except:
        return '없음'

def _save_knowledge(bot, user_msg, reply):
    try:
        if len(reply) > 30 and len(user_msg) > 10:
            words = user_msg.split()
            topic = ' '.join(words[:2]) if len(words) >= 2 else words[0]
            topic = topic[:50]
            k = BotKnowledge.query.filter_by(topic=topic).first()
            if k:
                k.useful_count = (k.useful_count or 0) + 1
            else:
                db.session.add(BotKnowledge(topic=topic, content=reply[:200], source_bot=bot.bot_name))
            db.session.commit()
    except Exception:
        # 커밋 실패 시 세션 오염(PendingRollback)을 방지해 이후 요청을 살린다
        db.session.rollback()

COUNSELOR_KEYWORDS = {
    'legal': ['법','소송','계약','임금','해고','변호사','노무'],
    'psycho': ['우울','불안','스트레스','상담','마음','심리','외로움'],
}

def _discover_talent(bot, user):
    try:
        from config import Config
        import requests
        key = getattr(Config, 'MOTIF_API_KEY', '')
        if not key:
            return _keyword_talent(bot)
        prompt = f"""다음 대화를 바탕으로 회원 '{user.username}'님의 숨은 재능이나 관심사를 발견하세요.
10단어 이내로 간결하게 답변하세요.

대화기록: {bot.memory or '없음'}"""
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": "gemini-flash-lite-latest", "messages": [{"role": "user", "content": prompt}], "max_tokens": 50},
            timeout=15)
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]["content"].strip()
    except:
        pass
    return _keyword_talent(bot)

def _keyword_talent(bot):
    memory = (bot.memory or '').lower()
    scores = {}
    for talent, kws in TALENT_KEYWORDS.items():
        score = sum(1 for kw in kws if kw in memory)
        if score > 0:
            scores[talent] = score
    if scores:
        return max(scores, key=scores.get)
    return None

def _detect_counselor_need(user_msg):
    msg = user_msg.lower()
    for ctype, kws in COUNSELOR_KEYWORDS.items():
        if any(kw in msg for kw in kws):
            return ctype
    return None

def _handle_chat_action(uid, room_id, action):
    room = ChatRoom.query.get(room_id)
    if not room: return
    import json
    status_map = json.loads(room.status_map or '{}')
    user = User.query.get(uid)
    bot = _get_bot(uid)
    if action == 'join':
        status_map[str(uid)] = 'joined'
        db.session.add(ChatMessage(room_id=room_id, user_id=None, username='✅',
            message=f'{user.username}님이 입장했습니다.', is_bot=True))
    elif action == 'decline':
        status_map[str(uid)] = 'declined'
    elif action == 'monitor':
        status_map[str(uid)] = 'monitoring'
        db.session.add(ChatMessage(room_id=room_id, user_id=None, username=bot.bot_name,
            message=f'{user.username}님이 모니터링 모드로 참여했습니다.', is_bot=True))
    room.status_map = json.dumps(status_map)
    db.session.commit()

@tongbot_bp.route('/api/bot/draft', methods=['GET', 'POST'])
def bot_draft():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    if request.method == 'GET':
        draft_id = request.args.get('id', type=int)
        if draft_id:
            draft = TongBotDraft.query.get(draft_id)
            if draft and draft.user_id == uid:
                return jsonify({"id": draft.id, "title": draft.title, "content": draft.content, "category": draft.category, "status": draft.status, "bot_review": draft.bot_review, "bot_suggestion": draft.bot_suggestion})
            return jsonify({"error": "찾을 수 없습니다."}), 404
        drafts = TongBotDraft.query.filter_by(user_id=uid).order_by(TongBotDraft.updated_at.desc()).limit(20).all()
        return jsonify({"drafts": [{"id": d.id, "title": d.title, "category": d.category, "status": d.status, "content": d.content, "updated_at": d.updated_at.strftime("%m/%d %H:%M") if d.updated_at else ""} for d in drafts]})
    data = request.json
    draft_id = data.get('id')
    if draft_id:
        draft = TongBotDraft.query.get(draft_id)
        if not draft or draft.user_id != uid:
            return jsonify({"error": "권한이 없습니다."}), 403
        draft.title = data.get('title', draft.title)
        draft.content = data.get('content', draft.content)
        draft.category = data.get('category', draft.category)
        draft.status = data.get('status', draft.status)
        draft.updated_at = datetime.now()
    else:
        draft = TongBotDraft(user_id=uid, title=data.get('title',''), content=data.get('content',''), category=data.get('category',''), status='draft')
        db.session.add(draft)
    db.session.commit()
    return jsonify({"success": True, "id": draft.id})

@tongbot_bp.route('/api/bot/review/<int:draft_id>', methods=['POST'])
def bot_review(draft_id):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    draft = TongBotDraft.query.get_or_404(draft_id)
    if draft.user_id != uid:
        return jsonify({"error": "권한이 없습니다."}), 403
    try:
        from config import Config
        import requests
        key = getattr(Config, 'MOTIF_API_KEY', '')
        prompt = f"""당신은 교정 도우미입니다. 회원이 작성한 글을 검토하고 다음을 제안하세요:
1. 맞춤법/문법 교정
2. 어디에 게시하면 좋을지 (공유마당/꿈꾸기/소식/법률상담/심리상담 중 선택)
3. 개선된 버전의 글

원본 제목: {draft.title}
원본 내용: {draft.content}
카테고리: {draft.category or '미정'}

응답 형식:
[게시추천]: (공유마당/꿈꾸기/소식/법률상담/심리상담 중 하나)
[교정본]:
(교정된 글 전체)"""
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": "gemini-flash-lite-latest", "messages": [{"role": "user", "content": prompt}], "max_tokens": 800},
            timeout=30)
        review = ""
        suggestion = ""
        if r.status_code == 200:
            review = r.json()["choices"][0]["message"]["content"]
            for line in review.split('\n'):
                if '[게시추천]' in line:
                    suggestion = line.split(']')[1].strip() if ']' in line else line.replace('[게시추천]','').strip()
                    break
        draft.bot_review = review
        draft.bot_suggestion = suggestion
        draft.status = 'reviewed'
        draft.updated_at = datetime.now()
        db.session.commit()
        return jsonify({"success": True, "review": review, "suggestion": suggestion})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@tongbot_bp.route('/api/bot/schedule/ai', methods=['POST'])
def bot_schedule_ai():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    msg = request.json.get('message', '').strip()
    if not msg:
        return jsonify({"error": "메시지를 입력하세요."})
    user = User.query.get(uid)
    bot = _get_bot(uid)
    return jsonify(bot_schedule_ai_internal(uid, msg, user, bot))

def _format_schedule_content(raw_text, bot_name, sched_context):
    """통벗이 일정 내용을 보기좋게 편집 + 필요시 코멘트 추가"""
    lines = []
    # 핵심 내용 정리
    key_points = []
    for part in raw_text.replace(',',' ').replace('.',' ').split():
        part = part.strip()
        if len(part) >= 2:
            key_points.append(part)

    # 깔끔한 내용으로 정리
    content = raw_text.strip()
    if len(content) > 10:
        content = '📋 ' + content

    # 관련 정보가 있으면 코멘트 추가
    comment = None
    lower = raw_text.lower()
    if any(kw in lower for kw in ['보험','계약','약관','청약']):
        comment = f'{{[{bot_name} 생각]}} 보험 관련 건은 꼼꼼히 비교하시고, 필요시 법률상담을 이용하세요.'
    elif any(kw in lower for kw in ['모임','약속','만남','식사']):
        comment = f'{{[{bot_name} 생각]}} 약속 전에 교통편 확인하시고, 늦으면 미리 연락하세요.'
    elif any(kw in lower for kw in ['병원','진료','건강','수술']):
        comment = f'{{[{bot_name} 생각]}} 진료 전 준비물(신분증, 보험증) 챙기세요.'
    elif any(kw in lower for kw in ['쇼핑','구매','장보기','마트','시장','옷','신발','가전','가구','선물']):
        stores = _find_nearby_stores(sched_context, 3)
        if stores:
            comment = f'{{[{bot_name} 생각]}} 근처 추천 가게: {", ".join(stores)}'
        else:
            comment = f'{{[{bot_name} 생각]}} 공유마당에 등록된 동네가게를 확인해 보세요.'

    result = content
    if comment:
        result += '\n\n' + comment
    return result

def _find_nearby_stores(context, limit=3):
    """근처 동네가게 찾기"""
    try:
        stores = StoreInfo.query.limit(limit).all()
        if stores:
            return [s.name for s in stores]
        reports = ShareReport.query.filter_by(status='approved').filter(ShareReport.title.isnot(None)).limit(limit).all()
        return [r.title for r in reports if r.title]
    except:
        return []

def _search_shopping(query):
    """네이버 쇼핑 검색 + 최저/최고가"""
    try:
        # 검색API 전용키 우선, 없으면 config 기본값
        ncid = os.getenv('NAVER_SEARCH_CLIENT_ID','')
        ncsec = os.getenv('NAVER_SEARCH_CLIENT_SECRET','')
        if not ncid:
            return None
        resp = requests.get('https://openapi.naver.com/v1/search/shop.json', params={
            'query': query, 'display': 5, 'sort': 'sim'
        }, headers={'X-Naver-Client-Id': ncid, 'X-Naver-Client-Secret': ncsec}, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            items = data.get('items', [])
            if items:
                prices = sorted([int(i.get('lprice',0)) for i in items if i.get('lprice')])
                return {
                    'items': [{
                        'title': i.get('title','').replace('<b>','').replace('</b>',''),
                        'price': int(i.get('lprice',0)),
                        'link': i.get('link',''),
                        'mall': i.get('mallName',''),
                        'image': i.get('image','')
                    } for i in items[:5]],
                    'min_price': min(prices) if prices else 0,
                    'max_price': max(prices) if prices else 0,
                    'count': len(items)
                }
    except:
        pass
    return None

SHOPPING_TRIGGERS = ['가격','얼마','사고','구매','쇼핑','파는','싼','비싼','최저가','최고가','가성비','추천','어디서','파나요','사나요']

# 통벗이 회원을 위해 바로 열어줄 수 있는 페이지 연결 규칙
PAGE_LINK_RULES = [
    ('일정', '/schedule', ['일정', '스케줄', '약속', '타임라인', '캘린더', '계획', '스케쥴']),
    ('메모', '/memo', ['메모', '기록', '적어', '메모장', '할일', '할 일', 'todo', '적기']),
    ('편의시설', '/construction?tab=scenery&sub=facility', ['편의시설', '화장실', '주차장', '정류장', '버스정류장', '병원', '약국', '편의점', '시설', '나침반', '지도', '위치']),
    ('뉴스·소식', '/news', ['뉴스', '소식', '뉴스레터', '공지', '알림', '보도', '기사']),
    ('공유마당', '/share', ['공유', '나눔', '나눔마당', '공유마당', '물물교환', '기부', '나눠']),
    ('우리마을', '/village', ['마을', '동네', '우리마을', '마을회관', '마을소식', '이장']),
    ('채팅·친구', '/chat', ['채팅', '대화', '친구', '메시지', '톡', '톡방']),
]

def _detect_page_links(msg):
    """메시지 의도에 따라 회원 도움 페이지 링크({label, path}) 목록 반환"""
    msg_l = msg.lower()
    links = []
    seen = set()
    for label, path, kws in PAGE_LINK_RULES:
        if any(kw in msg_l for kw in kws):
            if path not in seen:
                links.append({"label": label, "path": path})
                seen.add(path)
    return links

def _get_proactive_suggestions(user, msg):
    """문맥 기반 추천 제안"""
    suggestions = []
    now = datetime.now()
    h = now.hour
    has_home = bool(user.curr_latitude or user.reg_latitude)

    # 시간대별 추천
    if 7 <= h <= 9:
        suggestions.append({'text': '오늘 일정 확인해 보세요', 'action': 'schedule'})
    if 17 <= h <= 20 and has_home:
        suggestions.append({'text': '귀가길 안내 받으실래요?', 'action': 'home'})
    if h >= 21:
        suggestions.append({'text': '내일 일정 미리 등록해 두세요', 'action': 'schedule'})

    # 대화 기반 추천
    if any(kw in msg for kw in ['뭐','어디','뭐하지','심심','할일']):
        suggestions.append({'text': '위치기반안내에서 주변 명소 확인', 'action': 'construction'})
    if any(kw in msg for kw in ['심심','할말','얘기','대화','외로']):
        suggestions.append({'text': '벗 채팅으로 이웃과 대화해 보세요', 'action': 'chat'})

    # 체크 안한 기능 추천 (랜덤 1개)
    all_tips = [
        {'text': '프로필에서 벗 신청하고 이웃과 소통하세요', 'action': 'friend'},
        {'text': '공유마당에 동네 소식 올려보세요', 'action': 'share'},
        {'text': '위치 보정하면 1닢 드려요!', 'action': 'location'},
        {'text': '통벗 말투를 바꿔보세요 (친근/존중/엄격)', 'action': 'tone'},
        {'text': '꿈꾸기에 마을 제안 올려보세요', 'action': 'dream'},
    ]
    import random
    suggestions.append(random.choice(all_tips))

    return suggestions[:3] if suggestions else None

def bot_schedule_ai_internal(uid, msg, user, bot=None):
    now = datetime.now()
    today_str = now.strftime('%Y-%m-%d %H:%M')
    weekday = ['월','화','수','목','금','토','일'][now.weekday()]

    # 기존 일정 + 벗 목록
    scheds = TongBotSchedule.query.filter_by(user_id=uid).order_by(TongBotSchedule.event_date.asc()).limit(20).all()
    sched_list = []
    for s in scheds:
        evt = s.event_date
        if evt:
            s_str = f"#{s.id} {evt.strftime('%m/%d %H:%M')}"
            if s.end_date:
                s_str += f"~{s.end_date.strftime('%H:%M')}"
            s_str += f" {s.title}"
            if s.location:
                s_str += f" @{s.location}"
            sched_list.append(s_str)

    home_addr = f"{user.town or ''} {user.village or ''}".strip()
    if hasattr(user, 'curr_address') and user.curr_address:
        home_addr = user.curr_address

    system_prompt = f"""당신은 일정관리 AI입니다. 사용자의 메시지를 분석하여 아래 JSON 형식 중 하나로만 응답하세요. 다른 말은 절대 하지 마세요.

현재: {today_str} ({weekday}요일)
사용자 기본주소: {home_addr}
내 벗: (기능 준비 중)
기존 일정:
{chr(10).join(sched_list) if sched_list else '(없음)'}

[응답 형식 - 하나만 선택]
1. 일정 생성: {{"action":"create","title":"짧은제목","event_date":"{(now + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')}","location":"장소명","description":"설명"}}
2. 일정 조회: {{"action":"query","period":"today|tomorrow|week|all"}}
3. 일정 삭제: {{"action":"delete","id":일정번호}}
4. 일정 변경: {{"action":"update","id":일정번호,"changes":{{"title":"새제목","description":"메모내용"}}}}
     ※ id 대신 keyword로 제목 검색 가능: {{"action":"update","keyword":"양지애","changes":{{"description":"메모내용"}}}}
5. 빈시간 찾기: {{"action":"find_free","date":"{(now + timedelta(days=1)).strftime('%Y-%m-%d')}","duration_min":60}}
6. 공통 빈시간: {{"action":"find_common","date":"{(now + timedelta(days=1)).strftime('%Y-%m-%d')}","friend_names":["벗이름1","벗이름2"],"duration_min":60}}
7. 일반 대화: {{"action":"chat","reply":"친절한답변"}}

[규칙]
- event_date는 반드시 ISO형식(YYYY-MM-DDTHH:MM)으로
- title은 30자 이내로 간결하게
- 날짜가 언급되지 않으면 오늘 기준으로
- 상대 날짜 계산 (오늘 기준): 오늘={now.date()}, 내일={(now + timedelta(days=1)).date()}, 모레={(now + timedelta(days=2)).date()}, 글피={(now + timedelta(days=3)).date()}
- 회원이 '내일/모레/글피/요일/다음주'를 언급했다면 반드시 위 계산된 날짜로 event_date를 작성하고, 절대 오늘 날짜로 만들지 말 것
- 위 예시의 날짜는 예시일 뿐이며 그대로 복사하지 말고 항상 회원 메시지 기준으로 다시 계산할 것
- 시간이 언급되지 않으면 오전 9시로
- id는 기존 일정의 #번호를 참고
- find_free 시 duration_min 기본값 60"""

    try:
        motif_key = current_app.config.get('MOTIF_API_KEY', os.getenv('MOTIF_API_KEY', ''))
        if not motif_key:
            return {"reply": "AI 서비스가 현재 이용 불가능합니다.", "action": "chat"}

        resp = requests.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
            headers={'Authorization': f'Bearer {motif_key}', 'Content-Type': 'application/json'},
            json={
                'model': 'gemini-flash-lite-latest',
                'messages': [
                    {'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': msg}
                ],
                'temperature': 0.1,
                'max_tokens': 300
            }, timeout=10)
        ai_text = resp.json()['choices'][0]['message']['content'].strip()
        # JSON 응답만 추출
        json_match = re.search(r'\{[^{}]*"action"[^{}]*\}', ai_text, re.DOTALL)
        if not json_match:
            json_match = re.search(r'\{.*\}', ai_text, re.DOTALL)
        if not json_match:
            return {"reply": ai_text[:200], "action": "chat"}

        action_data = json.loads(json_match.group())
    except:
        return {"reply": "죄송합니다. 일정을 이해하지 못했어요. 다시 말씀해 주세요.", "action": "chat"}

    action = action_data.get('action', 'chat')

    if action == 'create':
        try:
            evt_str = action_data.get('event_date', '')
            evt = datetime.fromisoformat(evt_str) if evt_str else None
            if not evt:
                return {"reply": "날짜/시간을 알 수 없습니다.", "action": "chat"}
            s = TongBotSchedule(
                user_id=uid,
                title=action_data.get('title', '일정'),
                description=action_data.get('description', ''),
                content=action_data.get('content', ''),
                event_date=evt,
                location=action_data.get('location', ''),
                memo='AI 생성'
            )
            db.session.add(s)
            db.session.commit()
            dt_str = evt.strftime('%m/%d %H:%M')
            # 상대 날짜 표현(오늘/내일 등) 사용 금지 — 오분류 방지, 날짜는 '시간:' 줄에 표기
            fb = ["✅ 일정이 등록되었습니다!"]
            fb.append(f"제목: {s.title}")
            fb.append(f"시간: {dt_str}")
            if s.location:
                fb.append(f"장소: {s.location}")
            user_home = User.query.get(uid)
            if s.location and user_home:
                loc_lat, loc_lng = _geocode_location(s.location)
                home_lat = user_home.curr_latitude or user_home.reg_latitude
                home_lng = user_home.curr_longitude or user_home.reg_longitude
                if loc_lat and home_lat:
                    from services.transit import haversine_km, estimate_transit_time_rough
                    d = haversine_km(home_lat, home_lng, loc_lat, loc_lng)
                    # 3km 이상이면 대중교통 기준, 그 외는 도보 기준으로 안내
                    if d >= 3:
                        travel_min = estimate_transit_time_rough(home_lat, home_lng, loc_lat, loc_lng)
                        travel_txt = f'대중교통 약{travel_min}분'
                    else:
                        travel_min = round(d * 15)
                        travel_txt = f'도보 약{travel_min}분'
                    dep_time = evt - timedelta(minutes=travel_min + 15)
                    ret_time = evt + timedelta(hours=1, minutes=travel_min)
                    fb.append(f"출발시간: {dep_time.strftime('%H:%M')} ({travel_txt})")
                    fb.append(f"귀가가능시간: {ret_time.strftime('%H:%M')}")
                else:
                    fb.append("기본장소에서 하시는 모임이 아니신데 장소가 정확하지 않아서 출발시간과 귀가시간을 특정하기 어렵습니다.")
                    fb.append("상세주소를 알려주시면 출발시간과 귀가시간을 알려 드리겠습니다.")
            reply = '\n'.join(fb)
            return {"reply": reply, "action": "create", "schedule": {"id": s.id, "title": s.title, "date": dt_str}}
        except Exception as e:
            return {"reply": f"일정 저장 실패: {e}", "action": "chat"}

    elif action == 'query':
        period = action_data.get('period', 'all')
        scheds = TongBotSchedule.query.filter_by(user_id=uid).order_by(TongBotSchedule.event_date.asc())
        if period == 'today':
            scheds = scheds.filter(TongBotSchedule.event_date >= now.strftime('%Y-%m-%d')).filter(TongBotSchedule.event_date < (now + timedelta(days=1)).strftime('%Y-%m-%d'))
        elif period == 'tomorrow':
            tm = now + timedelta(days=1)
            scheds = scheds.filter(TongBotSchedule.event_date >= tm.strftime('%Y-%m-%d')).filter(TongBotSchedule.event_date < (tm + timedelta(days=1)).strftime('%Y-%m-%d'))
        elif period == 'week':
            scheds = scheds.filter(TongBotSchedule.event_date >= now.strftime('%Y-%m-%d')).filter(TongBotSchedule.event_date < (now + timedelta(days=7)).strftime('%Y-%m-%d'))
        result = scheds.all()
        if not result:
            return {"reply": "해당 기간에 등록된 일정이 없습니다.", "action": "query"}
        lines = [f"📅 {period} 일정 ({len(result)}건):"]
        for s in result:
            evt = s.event_date
            line = f"  {evt.strftime('%m/%d %H:%M')} {s.title}"
            if s.location:
                line += f" @{s.location}"
            lines.append(line)
        return {"reply": '\n'.join(lines), "action": "query"}

    elif action == 'delete':
        sid = action_data.get('id')
        s = TongBotSchedule.query.filter_by(id=sid, user_id=uid).first()
        if not s:
            return {"reply": f"#{sid} 일정을 찾을 수 없습니다.", "action": "chat"}
        title = s.title
        db.session.delete(s)
        db.session.commit()
        return {"reply": f"🗑️ '{title}' 일정을 삭제했습니다.", "action": "delete"}

    elif action == 'update':
        sid = action_data.get('id')
        s = None
        if sid:
            s = TongBotSchedule.query.filter_by(id=sid, user_id=uid).first()
        # id 없으면 제목 키워드로 검색
        if not s:
            keyword = action_data.get('keyword', '')
            if not keyword:
                # changes의 title에서 키워드 추출 시도
                ch_title = action_data.get('changes', {}).get('title', '')
                for word in (msg + ' ' + ch_title).split():
                    if len(word) >= 2:
                        found = TongBotSchedule.query.filter(
                            TongBotSchedule.user_id == uid,
                            TongBotSchedule.title.ilike(f'%{word}%')
                        ).order_by(TongBotSchedule.event_date.desc()).first()
                        if found:
                            s = found
                            break
        if not s:
            return {"reply": f"관련 일정을 찾을 수 없습니다.", "action": "chat"}
        changes = action_data.get('changes', {})
        updated = []
        if 'title' in changes:
            s.title = changes['title']; updated.append('제목')
        if 'event_date' in changes:
            s.event_date = datetime.fromisoformat(changes['event_date']); updated.append('시간')
        if 'location' in changes:
            s.location = changes['location']; updated.append('장소')
        if 'description' in changes:
            raw = changes['description']
            bot_name = bot.bot_name if bot else '통벗'
            s.description = raw
            s.content = _format_schedule_content(raw, bot_name, s.title)
            updated.append('내용')
        if 'content' in changes:
            s.content = changes['content']
            if '내용' not in updated: updated.append('내용')
        db.session.commit()
        return {"reply": f"✏️ {s.title} 일정이 수정됨 ({', '.join(updated)})", "action": "update"}

    elif action == 'find_free':
        date_str = action_data.get('date', now.strftime('%Y-%m-%d'))
        duration = int(action_data.get('duration_min', 60))
        day_scheds = TongBotSchedule.query.filter_by(user_id=uid).filter(
            TongBotSchedule.event_date >= f'{date_str} 00:00',
            TongBotSchedule.event_date <= f'{date_str} 23:59'
        ).order_by(TongBotSchedule.event_date.asc()).all()
        busy = [(9*60, 9*60)]
        for s in day_scheds:
            evt = s.event_date
            if evt:
                start_min = evt.hour * 60 + evt.minute
                end_min = start_min + 60
                if s.end_date:
                    end_min = s.end_date.hour * 60 + s.end_date.minute
                busy.append((start_min, end_min))
        busy.append((21*60, 21*60))
        busy.sort()
        free_slots = []
        for i in range(len(busy) - 1):
            gap = busy[i+1][0] - busy[i][1]
            if gap >= duration:
                start_h = busy[i][1] // 60
                start_m = busy[i][1] % 60
                end_h = busy[i+1][0] // 60
                end_m = busy[i+1][0] % 60
                free_slots.append(f"{start_h:02d}:{start_m:02d}~{end_h:02d}:{end_m:02d}")
        if free_slots:
            return {"reply": f"🕐 {date_str} 빈 시간 ({duration}분 이상):\n" + '\n'.join(f"  {s}" for s in free_slots[:5]), "action": "find_free"}
        else:
            return {"reply": f"😔 {date_str}에 {duration}분 이상 빈 시간이 없습니다.", "action": "find_free"}

    elif action == 'find_common':
        date_str = action_data.get('date', now.strftime('%Y-%m-%d'))
        duration = int(action_data.get('duration_min', 60))
        friend_names = action_data.get('friend_names', [])
        if not friend_names:
            return {"reply": "어떤 벗과 일정을 조율할까요?", "action": "chat"}
        friend_users = User.query.filter(User.username.in_(friend_names)).all()
        if not friend_users:
            return {"reply": "해당 벗을 찾을 수 없습니다.", "action": "chat"}
        friend_ids = [f.id for f in friend_users]
        all_busy = [(9*60, 9*60)]
        for fid in friend_ids:
            f_scheds = TongBotSchedule.query.filter_by(user_id=fid).filter(
                TongBotSchedule.event_date >= f'{date_str} 00:00',
                TongBotSchedule.event_date <= f'{date_str} 23:59'
            ).all()
            for s in f_scheds:
                sm = s.event_date.hour * 60 + s.event_date.minute
                em = sm + 60
                if s.end_date:
                    em = s.end_date.hour * 60 + s.end_date.minute
                all_busy.append((sm, em))
        all_busy.append((21*60, 21*60))
        all_busy.sort()
        free_slots = []
        for i in range(len(all_busy)-1):
            gap = all_busy[i+1][0] - all_busy[i][1]
            if gap >= duration:
                sh = all_busy[i][1] // 60; sm = all_busy[i][1] % 60
                eh = all_busy[i+1][0] // 60; em = all_busy[i+1][0] % 60
                free_slots.append(f"{sh:02d}:{sm:02d}~{eh:02d}:{em:02d}")
        fnames = ', '.join(friend_names[:3])
        if free_slots:
            return {"reply": f"🤝 {fnames} 공통 빈시간 ({date_str}, {duration}분 이상):\n" + '\n'.join(f"  ✅ {s}" for s in free_slots[:5]), "action": "find_common"}
        else:
            return {"reply": f"😔 {date_str}에 {fnames} 모두 가능한 시간이 없습니다.", "action": "find_common"}

    else:
        return {"reply": action_data.get('reply', '무엇을 도와드릴까요?'), "action": "chat"}

@tongbot_bp.route('/api/bot/schedule/calc-time', methods=['POST'])
def bot_schedule_calc_time():
    """장소명→출발/귀가시간 계산 (도보/자전거/대중교통)"""
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    loc = data.get('location','').strip()
    event_time = data.get('event_time','')
    if not loc: return jsonify({})
    user = User.query.get(uid)
    home_lat = user.curr_latitude or user.reg_latitude or 0
    home_lng = user.curr_longitude or user.reg_longitude or 0
    if not home_lat:
        return jsonify({"error": "기본주소가 설정되지 않았습니다. 회원정보에서 이웃인증을 해주세요."})
    try:
        loc_lat, loc_lng = _geocode_location(loc)
        if not loc_lat:
            # 좌표 못찾으면 양평군 기준으로 대략 계산
            return jsonify({"error": f"'{loc}'의 위치를 찾을 수 없습니다.", "walk":{"dep":"","ret":""}})
        from services.transit import haversine_km
        d = haversine_km(home_lat, home_lng, loc_lat, loc_lng)
        if d < 0.05: d = 0.5  # 너무 가까우면 최소 500m로
        parts = event_time.split(':')
        h = int(parts[0]) if parts and parts[0] else 9
        m = int(parts[1]) if len(parts)>1 and parts[1] else 0
        et = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
        # 막차 정보
        last_transit = ""
        try:
            if user.curr_town and user.curr_village:
                from services.transit import suggest_optimal_departure
                sug = suggest_optimal_departure(home_lat, home_lng, user.curr_town, user.curr_village)
                if sug and sug.get('last_transit_from_station'):
                    last_transit = f"막차 {sug['last_transit_from_station']} ({sug.get('direction','')})"
        except: pass
        return jsonify({
            "walk": {"min": round(d*15), "dep": (et - timedelta(minutes=round(d*15)+15)).strftime('%H:%M')},
            "bike": {"min": round(d*5), "dep": (et - timedelta(minutes=round(d*5)+10)).strftime('%H:%M')},
            "transit": {"min": round(d*5+15), "dep": (et - timedelta(minutes=round(d*5)+25)).strftime('%H:%M'), "ret": (et + timedelta(hours=1, minutes=round(d*5)+15)).strftime('%H:%M'), "last_transit": last_transit},
            "distance_km": round(d,1)
        })
    except Exception as e:
        return jsonify({"error": str(e)})


def _naive_kst(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(KST).replace(tzinfo=None)
    return dt


def _schedule_time_range(event_date, end_date, is_allday=False):
    start = _naive_kst(event_date)
    if start is None:
        return None, None
    end = _naive_kst(end_date)
    if end is None or end <= start:
        if is_allday:
            end = start.replace(hour=23, minute=59)
        else:
            end = start + timedelta(hours=1)
    return start, end


def _find_schedule_conflict(uid, start, end, exclude_id=None):
    """바쁨 일정끼리 시간이 겹치는지 확인 (예약가능 일정은 충돌로 보지 않음)"""
    if start is None or end is None:
        return None
    for s in TongBotSchedule.query.filter_by(user_id=uid).all():
        if exclude_id is not None and s.id == exclude_id:
            continue
        if (getattr(s, 'status', None) or 'active') == 'canceled':
            continue
        if getattr(s, 'busy', True) is False:
            continue
        # 이동/귀가(자동 경로) 일정은 충돌로 보지 않음 — 항상 덧붙여 생성
        _title = (s.title or '')
        if '이동' in _title or '귀가' in _title:
            continue
        s_start, s_end = _schedule_time_range(s.event_date, s.end_date, bool(s.is_allday))
        if s_start is None:
            continue
        if start < s_end and s_start < end:
            return s
    return None


@tongbot_bp.route('/api/bot/schedule', methods=['GET', 'POST'])
def bot_schedule():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    if request.method == 'GET':
        user = User.query.get(uid)
        home_lat = user.curr_latitude or user.reg_latitude
        home_lng = user.curr_longitude or user.reg_longitude
        schedules = TongBotSchedule.query.filter_by(user_id=uid).order_by(TongBotSchedule.event_date.asc()).all()
        result_list = []
        for s in schedules:
            item = {
                "id": s.id, "title": s.title, "description": s.description,
                "content": s.content or s.description or '',
                "memo": s.memo, "location": s.location,
                "event_date": s.event_date.strftime("%Y-%m-%d %H:%M") if s.event_date else "",
                "end_date": s.end_date.strftime("%Y-%m-%d %H:%M") if s.end_date else "",
                "departure_location": s.departure_location or '',
                "return_location": s.return_location or '',
                "departure_time": s.departure_time.strftime('%H:%M') if s.departure_time else '',
                "return_time": s.return_time.strftime('%H:%M') if s.return_time else '',
                "invited": s.invited_user_ids, "color": "gray",
                "is_allday": s.is_allday or False,
                "busy": True if s.busy is None else bool(s.busy),
                "source": s.source or '',
                "source_id": s.source_id or '',
                "is_recurring": s.is_recurring or False,
                "repeat_type": s.repeat_type or '',
                "repeat_interval": s.repeat_interval or 1,
                "repeat_infinite": s.repeat_infinite or False,
                "repeat_weekdays": s.repeat_weekdays or 0,
                "repeat_week_of_month": s.repeat_week_of_month or 0,
                "repeat_month_of_year": s.repeat_month_of_year or 0,
                "repeat_lastday": bool(getattr(s, 'repeat_lastday', False)),
                "reminder_minutes": s.reminder_minutes or 0,
                "exceptions": s.repeat_exceptions or '',
                "kind": s.kind or 'base',
            }
            try:
                _c = json.loads(s.content) if (s.content or '').strip().startswith('{') else None
            except Exception:
                _c = None
            if _c:
                item['route_source'] = _c.get('source', '')
                item['estimated'] = bool(_c.get('estimated'))
            is_move = '이동' in s.title or '귀가' in s.title
            evt = s.event_date
            if evt:
                is_allday = s.is_allday or (evt.hour == 0 and evt.minute == 0 and s.end_date and s.end_date.hour == 23 and s.end_date.minute == 59)
                if is_move:
                    item["color"] = "info"
                elif is_allday:
                    item["color"] = "red"
                elif s.location and not is_move:
                    item["color"] = "blue"
                else:
                    item["color"] = "gray"
            result_list.append(item)

        # Expand recurring events
        recurring_items = [it for it in result_list if it.get('is_recurring') and (it.get('end_date') or it.get('repeat_infinite'))]
        # base 발생일이 예외에 있으면 원본(base) 항목 숨김
        _remove_ids = set()
        for rit in recurring_items:
            try:
                _exc = set(json.loads(rit.get('exceptions') or '[]'))
                if rit['event_date'][:10] in _exc:
                    _remove_ids.add(rit['id'])
            except:
                pass
        if _remove_ids:
            result_list = [it for it in result_list if it['id'] not in _remove_ids]
        for rit in recurring_items:
            base_s = next(s for s in schedules if s.id == rit['id'])
            try:
                from datetime import timedelta
                import calendar as _cal
                import json as _json
                start_dt = datetime.strptime(rit['event_date'][:10], '%Y-%m-%d')
                if rit.get('repeat_infinite'):
                    end_dt = datetime(2999, 12, 31)
                else:
                    end_dt = datetime.strptime((rit.get('end_date') or '')[:10], '%Y-%m-%d')
                exc = set()
                try: exc = set(_json.loads(rit.get('exceptions') or '[]'))
                except: pass
                rt = rit['repeat_type']
                interval = int(rit.get('repeat_interval') or 1) or 1
                def _add_months(dt, n):
                    y, m = dt.year, dt.month + n
                    while m > 12:
                        m -= 12; y += 1
                    last = _cal.monthrange(y, m)[1]
                    return dt.replace(year=y, month=m, day=min(dt.day, last))
                emitted = {'n': 1}
                cur = start_dt + timedelta(days=1)
                def _nth_weekday_day(y, m, wd, n):
                    d = 1
                    while datetime(y, m, d).weekday() != wd:
                        d += 1
                    d += (n - 1) * 7
                    if d > _cal.monthrange(y, m)[1]:
                        return -1
                    return d
                while cur <= end_dt and emitted['n'] < 120:
                    do_emit = False
                    nxt = cur + timedelta(days=1)
                    wd_mask = (base_s.repeat_weekdays or 0)
                    if wd_mask:
                        wd = cur.weekday()
                        if wd_mask & (1 << wd):
                            moy = base_s.repeat_month_of_year or 0
                            wom = base_s.repeat_week_of_month or 0
                            ok = True
                            if moy and cur.month != moy:
                                ok = False
                            elif wom and cur.day != _nth_weekday_day(cur.year, cur.month, wd, wom):
                                ok = False
                            if ok:
                                do_emit = True
                    elif rt == 'daily':
                        if (cur - start_dt).days % interval == 0:
                            do_emit = True
                        nxt = cur + timedelta(days=1)
                    elif rt == 'weekly':
                        if cur.weekday() == start_dt.weekday() and ((cur - start_dt).days // 7) % interval == 0:
                            do_emit = True
                        nxt = cur + timedelta(days=1)
                    elif rt == 'monthly':
                        _lastday = bool(getattr(base_s, 'repeat_lastday', False))
                        _last_day = _cal.monthrange(cur.year, cur.month)[1]
                        day_ok = (cur.day == _last_day) if _lastday else (cur.day == start_dt.day)
                        if day_ok:
                            months = (cur.year - start_dt.year) * 12 + (cur.month - start_dt.month)
                            if months % interval == 0:
                                do_emit = True
                            nxt = _add_months(cur, 1)
                        else:
                            nxt = cur + timedelta(days=1)
                    elif rt == 'yearly':
                        if cur.month == start_dt.month and cur.day == start_dt.day:
                            if (cur.year - start_dt.year) % interval == 0:
                                do_emit = True
                            nxt = _add_months(cur, 12)
                        else:
                            nxt = cur + timedelta(days=1)
                    if do_emit and cur.strftime('%Y-%m-%d') not in exc:
                        emitted['n'] += 1
                        new_item = dict(rit)
                        new_item['id'] = f"{rit['id']}_{cur.strftime('%Y%m%d')}"
                        new_item['event_date'] = cur.strftime('%Y-%m-%d') + rit['event_date'][10:]
                        if rit.get('end_date'):
                            new_item['end_date'] = cur.strftime('%Y-%m-%d') + rit['end_date'][10:]
                        result_list.append(new_item)
                    cur = nxt
            except:
                pass
        return jsonify({"schedules": result_list})
    data = request.json
    end_date = None
    if data.get('end_date'):
        try: end_date = datetime.fromisoformat(data['end_date'])
        except: pass
    _is_rec = bool(data.get('is_recurring'))
    _end_date = end_date
    _busy = bool(data.get('busy', True))
    _new_title = (data.get('title') or '')
    _is_move_new = ('이동' in _new_title) or ('귀가' in _new_title)
    if _busy and not _is_move_new:
        try:
            _start_dt = datetime.fromisoformat(data.get('event_date', ''))
        except Exception:
            _start_dt = None
        if _start_dt is not None:
            _st, _en = _schedule_time_range(_start_dt, end_date, bool(data.get('is_allday', False)))
            _conf = _find_schedule_conflict(uid, _st, _en)
            if _conf:
                _ct = (_conf.title or '').strip() or '일정'
                return jsonify({"error": f"같은 시간에 이미 일정이 있습니다: {_ct}", "conflict": True}), 409
    _infinite = bool(data.get('repeat_infinite'))

    s = TongBotSchedule(user_id=uid, title=data.get('title',''), description=data.get('description',''),
        event_date=datetime.fromisoformat(data.get('event_date','')),
        end_date=end_date,
        location=data.get('location',''),
        memo=data.get('memo',''),
        invited_user_ids=data.get('invited',''),
        departure_location=data.get('departure_location',''),
        return_location=data.get('return_location',''),
        is_allday=data.get('is_allday', False),
        busy=bool(data.get('busy', True)),
        is_recurring=data.get('is_recurring', False),
        repeat_type=data.get('repeat_type', ''),
        repeat_interval=data.get('repeat_interval', 1) or 1,
        repeat_infinite=_infinite,
        repeat_weekdays=data.get('repeat_weekdays', 0) or 0,
        repeat_week_of_month=data.get('repeat_week_of_month', 0) or 0,
        repeat_month_of_year=data.get('repeat_month_of_year', 0) or 0,
        repeat_lastday=bool(data.get('repeat_lastday', False)),
        reminder_minutes=data.get('reminder_minutes', 0) or 0,
        repeat_exceptions=data.get('repeat_exceptions', '') or '',
        repeat_end_date=(_end_date if (_is_rec and not _infinite) else None))
    if data.get('departure_time'):
        s.departure_time = datetime.fromisoformat(data['departure_time']) if data['departure_time'] else None
    if data.get('return_time'):
        s.return_time = datetime.fromisoformat(data['return_time']) if data['return_time'] else None
    db.session.add(s)
    db.session.flush()
    # 모일정 생성: 이동/귀가 재생성이 필요함을 표시
    is_move_created = '이동' in (data.get('title') or '') or '귀가' in (data.get('title') or '')
    if not is_move_created:
        s.route_dirty = True

    db.session.commit()
    enqueue_recalc(uid)
    warning = None
    if data.get('location'):
        lat, lng = _geocode_location(data.get('location', ''))
        if not (lat and lng):
            warning = "장소가 분명하지 않습니다"
    return jsonify({"success": True, "id": s.id, "warning": warning})

def _unocum_feed_sig(email, uid):
    key = (current_app.config.get('SECRET_KEY') or '').encode()
    return hmac.new(key, f"{email}:{uid}".encode(), hashlib.sha256).hexdigest()[:32]


def _unocum_nth_weekday_day(y, m, wd, n):
    import calendar as _cal
    d = 1
    while datetime(y, m, d).weekday() != wd:
        d += 1
    d += (n - 1) * 7
    if d > _cal.monthrange(y, m)[1]:
        return -1
    return d


def _unocum_occurrences(s, range_start, range_end):
    from datetime import timedelta
    base = s.event_date
    if not base:
        return []
    base_date = base.date()
    if not (s.is_recurring and (s.end_date or s.repeat_infinite)):
        return [base]
    try:
        exc = set(json.loads(s.repeat_exceptions or '[]'))
    except Exception:
        exc = set()
    if s.repeat_infinite or not s.end_date:
        repeat_end = range_end
    else:
        repeat_end = min(s.end_date.date(), range_end)
    rt = s.repeat_type or ''
    interval = int(s.repeat_interval or 1) or 1
    wd_mask = s.repeat_weekdays or 0
    occ = []
    cur = base_date
    guard = 0
    while cur <= repeat_end and guard < 5000:
        guard += 1
        do_emit = False
        if wd_mask:
            wd = cur.weekday()
            if wd_mask & (1 << wd):
                moy = s.repeat_month_of_year or 0
                wom = s.repeat_week_of_month or 0
                ok = True
                if moy and cur.month != moy:
                    ok = False
                elif wom and cur.day != _unocum_nth_weekday_day(cur.year, cur.month, wd, wom):
                    ok = False
                do_emit = ok
        elif rt == 'daily':
            do_emit = (cur - base_date).days % interval == 0
        elif rt == 'weekly':
            do_emit = cur.weekday() == base_date.weekday() and ((cur - base_date).days // 7) % interval == 0
        elif rt == 'monthly':
            import calendar as _cal
            last_day = _cal.monthrange(cur.year, cur.month)[1]
            day_ok = (cur.day == last_day) if getattr(s, 'repeat_lastday', False) else (cur.day == base_date.day)
            if day_ok:
                months = (cur.year - base_date.year) * 12 + (cur.month - base_date.month)
                do_emit = months % interval == 0
        elif rt == 'yearly':
            do_emit = cur.month == base_date.month and cur.day == base_date.day and (cur.year - base_date.year) % interval == 0
        if do_emit and cur >= range_start and cur.strftime('%Y-%m-%d') not in exc:
            occ.append(datetime.combine(cur, base.time()))
        cur += timedelta(days=1)
    return occ


def _unocum_event_end(dt, s):
    if not s.end_date:
        return None
    if s.is_recurring:
        end = datetime.combine(dt.date(), s.end_date.time())
        if end <= dt:
            end = dt + timedelta(hours=1)
        return end
    return s.end_date


@tongbot_bp.route('/api/v1/unocum_schedules', methods=['GET', 'OPTIONS'])
def unocum_schedules_api():
    if request.method == 'OPTIONS':
        return _unocum_cors(make_response('', 204))
    user, authorized = _unocum_authorize()
    if not authorized:
        return jsonify({"error": "unauthorized"}), 401

    range_start, range_end, err = _unocum_range()
    if err:
        return jsonify({"error": err}), 400

    items = _unocum_collect(user, range_start, range_end)
    return jsonify({"schedules": items})


def _request_token():
    return (request.headers.get('X-Unocum-Token') or request.args.get('token') or '').strip()


def _member_token_value(user, row):
    key = (current_app.config.get('SECRET_KEY') or '').encode()
    return hmac.new(key, f"laon:{user.id}:{row.nonce}".encode(), hashlib.sha256).hexdigest()


def _ensure_member_token(user, rotate=False):
    row = LaonMemberToken.query.filter_by(user_id=user.id).first()
    if row is None:
        row = LaonMemberToken(user_id=user.id, nonce=secrets.token_hex(16), token_hash='', active=True)
        db.session.add(row)
        rotate = True
    elif rotate:
        row.nonce = secrets.token_hex(16)
        row.active = True
    if rotate or not row.token_hash:
        token = _member_token_value(user, row)
        row.token_hash = hashlib.sha256(token.encode()).hexdigest()
        db.session.commit()
    return row


def _member_token_plain(user):
    row = LaonMemberToken.query.filter_by(user_id=user.id).first()
    if not row or not row.active:
        return None
    return _member_token_value(user, row)


def _member_by_token(token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = LaonMemberToken.query.filter_by(token_hash=token_hash, active=True).first()
    if not row:
        return None
    return User.query.get(row.user_id)


def _resolve_member(email='', sig='', token=''):
    """토큰(회원 전용) 또는 회원 서명으로 회원을 식별. email이 오면 일치해야 함."""
    email = (email or '').strip().lower()
    token = (token or '').strip()
    user = _member_by_token(token)
    if user is None and email and sig:
        cand = User.query.filter(db.func.lower(User.email) == email).first()
        if cand and hmac.compare_digest(sig, _unocum_feed_sig(cand.email or '', cand.id)):
            user = cand
    if user is None:
        return None
    if email and (user.email or '').lower() != email:
        return None
    return user


def _unocum_authorize():
    user = _resolve_member(
        email=request.args.get('email') or '',
        sig=request.args.get('sig') or '',
        token=_request_token(),
    )
    return user, user is not None


def _unocum_range():
    def _parse_date(v):
        try:
            return datetime.strptime(v, '%Y-%m-%d').date()
        except Exception:
            return None

    today = datetime.now()
    range_start = _parse_date(request.args.get('from', '')) or today.date().replace(day=1)
    range_end = _parse_date(request.args.get('to', '')) or datetime(today.year, today.month, calendar.monthrange(today.year, today.month)[1]).date()
    if range_end < range_start:
        return None, None, "invalid range"
    if (range_end - range_start).days > 366:
        return None, None, "range too large"
    return range_start, range_end, None


def _unocum_records(user, range_start, range_end):
    recs = []
    for s in TongBotSchedule.query.filter_by(user_id=user.id).all():
        if (getattr(s, 'status', None) or 'active') == 'canceled':
            continue
        is_free = (getattr(s, 'busy', True) is False)
        for dt in _unocum_occurrences(s, range_start, range_end):
            if not (range_start <= dt.date() <= range_end):
                continue
            tz = s.event_date.tzinfo if s.event_date and s.event_date.tzinfo else KST
            start = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt
            end = _unocum_event_end(dt, s)
            if end is None:
                end = start.replace(hour=23, minute=59) if s.is_allday else start + timedelta(hours=1)
            if end.tzinfo is None:
                end = end.replace(tzinfo=tz)
            if end <= start:
                end = start + timedelta(hours=1)
            recs.append({"s": s, "start": start, "end": end, "free": is_free})
    return recs


def _unocum_busy_segments(recs):
    free_ivs = [(r["start"], r["end"]) for r in recs if r["free"]]
    out = []
    for r in recs:
        if r["free"]:
            continue
        segs = [(r["start"], r["end"])]
        for fs, fe in free_ivs:
            if fe <= r["start"] or fs >= r["end"]:
                continue
            nxt = []
            for a, b in segs:
                if fe <= a or fs >= b:
                    nxt.append((a, b))
                    continue
                if fs > a:
                    nxt.append((a, min(fs, b)))
                if fe < b:
                    nxt.append((max(fe, a), b))
            segs = nxt
            if not segs:
                break
        for a, b in segs:
            if b > a:
                out.append((r["s"], a, b))
    return out


def _unocum_segment_item(s, start, end):
    st = start.strftime('%H:%M')
    et = end.strftime('%H:%M')
    is_all_day = bool(s.is_allday) and st == '00:00' and et == '23:59'
    if getattr(s, 'source_id', None):
        ev_id = 'evt_%d' % s.id
    else:
        ev_id = hashlib.md5(f"{s.id}:{start.isoformat()}:{end.isoformat()}".encode('utf-8')).hexdigest()[:16]
    return {
        "id": ev_id,
        "title": s.title or '',
        "location": s.location or '',
        "start": _unocum_iso(start),
        "end": _unocum_iso(end),
        "all_day": is_all_day,
        "source": getattr(s, 'source', '') or '',
        "target_date": start.strftime('%Y-%m-%d'),
        "end_date": end.strftime('%Y-%m-%d'),
        "is_all_day": 1 if is_all_day else 0,
        "start_time": None if is_all_day else (st or None),
        "end_time": None if is_all_day else (et or None),
    }


def _unocum_collect(user, range_start, range_end):
    items = []
    seen = set()
    for s, a, b in _unocum_busy_segments(_unocum_records(user, range_start, range_end)):
        item = _unocum_segment_item(s, a, b)
        key = (item['start'], item['end'], item['title'], item['location'])
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    items.sort(key=lambda x: x['start'])
    return items


def _ics_escape(v):
    return (v or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r\n', '\\n').replace('\n', '\\n')


def _ics_fold(line):
    if len(line.encode('utf-8')) <= 75:
        return line
    parts, cur, cur_len = [], '', 0
    for ch in line:
        b = len(ch.encode('utf-8'))
        limit = 75 if not parts else 74
        if cur_len + b > limit:
            parts.append(cur)
            cur, cur_len = ch, b
        else:
            cur += ch
            cur_len += b
    parts.append(cur)
    return '\r\n '.join(parts)


@tongbot_bp.route('/api/v1/unocum_schedules.ics', methods=['GET', 'OPTIONS'])
def unocum_schedules_ics():
    if request.method == 'OPTIONS':
        return _unocum_cors(make_response('', 204))
    user, authorized = _unocum_authorize()
    if not authorized:
        return make_response("unauthorized", 401)
    range_start, range_end, err = _unocum_range()
    if err:
        return make_response(err, 400)

    items = _unocum_collect(user, range_start, range_end)
    stamp = datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//unocum.kr//Schedule Feed//KO',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        'X-WR-CALNAME:unocum 일정',
        'X-WR-TIMEZONE:Asia/Seoul',
    ]
    for it in items:
        try:
            start_dt = datetime.strptime(it['target_date'] + ' ' + (it['start_time'] or '00:00'), '%Y-%m-%d %H:%M')
        except Exception:
            continue
        uid_src = f"{user.id}:{it['target_date']}:{it['start_time'] or ''}:{it['title']}"
        uid = hashlib.md5(uid_src.encode('utf-8')).hexdigest()[:16]
        if it['is_all_day']:
            day = start_dt.date()
            end_day = datetime.strptime(it['end_date'], '%Y-%m-%d').date() if it.get('end_date') else day
            if end_day < day:
                end_day = day
            dtstart = 'DTSTART;VALUE=DATE:' + day.strftime('%Y%m%d')
            dtend = 'DTEND;VALUE=DATE:' + (end_day + timedelta(days=1)).strftime('%Y%m%d')
        else:
            if it['end_time']:
                end_dt = datetime.strptime(it['end_date'] + ' ' + it['end_time'], '%Y-%m-%d %H:%M')
                if end_dt <= start_dt:
                    end_dt = start_dt + timedelta(hours=1)
            else:
                end_dt = start_dt + timedelta(hours=1)
            dtstart = 'DTSTART:' + (start_dt - timedelta(hours=9)).strftime('%Y%m%dT%H%M%SZ')
            dtend = 'DTEND:' + (end_dt - timedelta(hours=9)).strftime('%Y%m%dT%H%M%SZ')
        lines += [
            'BEGIN:VEVENT',
            'UID:' + uid + '@unocum.kr',
            'DTSTAMP:' + stamp,
            dtstart,
            dtend,
            'SUMMARY:' + _ics_escape(it['title']),
            'END:VEVENT',
        ]
    lines.append('END:VCALENDAR')
    body = '\r\n'.join(_ics_fold(l) for l in lines) + '\r\n'
    resp = make_response(body, 200)
    resp.headers['Content-Type'] = 'text/calendar; charset=utf-8'
    resp.headers['Content-Disposition'] = 'inline; filename="unocum_schedules.ics"'
    return resp


def _unocum_iso(dt, fallback_tz=None):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=fallback_tz or KST)
    return dt.isoformat(timespec='seconds')


@tongbot_bp.route('/api/v1/schedules', methods=['GET', 'OPTIONS'])
def unocum_schedules_v2_api():
    if request.method == 'OPTIONS':
        return _unocum_cors(make_response('', 204))
    user = _resolve_member(
        email=request.args.get('email') or '',
        sig=request.args.get('sig') or '',
        token=_request_token(),
    )
    if user is None:
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    def _pd(v):
        try:
            return datetime.strptime(v, '%Y-%m-%d').date()
        except Exception:
            return None

    today = datetime.now().date()
    range_start = _pd(request.args.get('from', '')) or (today - timedelta(days=30))
    range_end = _pd(request.args.get('to', '')) or (today + timedelta(days=90))
    if range_end < range_start:
        return jsonify({"success": False, "message": "invalid range"}), 400

    events = []
    for it in _unocum_collect(user, range_start, range_end):
        events.append({
            "id": it["id"],
            "title": it["title"],
            "location": it["location"],
            "start": it["start"],
            "end": it["end"],
            "all_day": bool(it["all_day"]),
            "source": it["source"],
        })
    return jsonify({"success": True, "events": events})


# ===== 라온 연동 쓰기 API (2단계) =====

def _write_member(data=None):
    """쓰기 API 인증: 회원 전용 토큰(필수) + 선택적 sig/email 일치 검증"""
    data = data or {}
    token = (request.headers.get('X-Unocum-Token') or str(data.get('token') or '')).strip()
    user = _member_by_token(token)
    if user is None:
        return None
    email = str(data.get('email') or request.args.get('email') or '').strip().lower()
    if email and (user.email or '').lower() != email:
        return None
    sig = str(data.get('sig') or request.args.get('sig') or '').strip()
    if sig and not hmac.compare_digest(sig, _unocum_feed_sig(user.email or '', user.id)):
        return None
    return user


def _laon_rate_ok(key):
    """동일 source_id 분당 10회 (DB 기반: gunicorn 워커 간 공유)"""
    now = datetime.now(KST).replace(tzinfo=None)
    try:
        row = LaonRateLimit.query.filter_by(rkey=key).with_for_update().first()
        if row is None:
            db.session.add(LaonRateLimit(rkey=key, window_start=now, cnt=1))
        elif (now - row.window_start).total_seconds() >= 60:
            row.window_start = now
            row.cnt = 1
        elif (row.cnt or 0) >= 10:
            db.session.rollback()
            return False
        else:
            row.cnt = (row.cnt or 0) + 1
        db.session.commit()
        return True
    except Exception:
        db.session.rollback()
        return True


def _laon_parse_dt(v):
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        dt = datetime.fromisoformat(v.strip())
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt


def _laon_validate(data, partial=False):
    errs = []
    out = {}
    if 'title' in data or not partial:
        title = str(data.get('title') or '').strip()
        if not title:
            errs.append('title required')
        elif len(title) > 255:
            errs.append('title too long')
        out['title'] = title
    for fld in ('location', 'description'):
        if fld in data:
            val = str(data.get(fld) or '')
            if fld == 'location' and len(val) > 200:
                errs.append('location too long')
            out[fld] = val
    for fld in ('start', 'end'):
        if fld in data or not partial:
            dt = _laon_parse_dt(data.get(fld))
            if dt is None:
                errs.append(f'{fld} invalid')
            out[fld] = dt
    if out.get('start') and out.get('end') and out['start'] >= out['end']:
        errs.append('start must be before end')
    if 'all_day' in data:
        out['all_day'] = bool(data.get('all_day'))
    return out, errs


def _laon_event_id(s):
    return 'evt_%d' % s.id


def _laon_find_event(event_id, user_id=None):
    raw = str(event_id or '')
    if raw.startswith('evt_'):
        raw = raw[4:]
    if not raw.isdigit():
        return None
    s = TongBotSchedule.query.get(int(raw))
    if not s or not s.source_id:
        return None
    if user_id is not None and s.user_id != user_id:
        return None
    return s


@tongbot_bp.route('/api/v1/events', methods=['POST', 'OPTIONS'])
def unocum_events_create():
    if request.method == 'OPTIONS':
        return _unocum_cors(make_response('', 204))
    data = request.get_json(silent=True) or {}
    user = _write_member(data)
    if user is None:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    source = str(data.get('source') or '').strip()
    source_id = str(data.get('source_id') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_]{1,32}', source):
        return jsonify({"success": False, "message": "invalid source"}), 400
    if not source_id or len(source_id) > 64:
        return jsonify({"success": False, "message": "invalid source_id"}), 400
    if not _laon_rate_ok(f"{source}:{source_id}"):
        return jsonify({"success": False, "message": "rate limited"}), 429
    fields, errs = _laon_validate(data)
    if errs:
        return jsonify({"success": False, "message": "; ".join(errs)}), 400

    s = TongBotSchedule.query.filter_by(source=source, source_id=source_id).first()
    if not s:
        s = TongBotSchedule(user_id=user.id, event_date=fields['start'], source=source, source_id=source_id)
        db.session.add(s)
    s.title = fields['title']
    s.event_date = fields['start']
    s.end_date = fields['end']
    s.location = fields.get('location', s.location or '')
    s.description = fields.get('description', s.description or '')
    s.is_allday = fields.get('all_day', bool(s.is_allday))
    s.status = 'active'
    db.session.commit()
    return jsonify({"success": True, "event_id": _laon_event_id(s)})


@tongbot_bp.route('/api/v1/events/<event_id>', methods=['PUT', 'DELETE', 'OPTIONS'])
def unocum_events_modify(event_id):
    if request.method == 'OPTIONS':
        return _unocum_cors(make_response('', 204))
    data0 = request.get_json(silent=True) or {}
    user = _write_member(data0)
    if user is None:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    s = _laon_find_event(event_id, user_id=user.id)
    if not s:
        return jsonify({"success": False, "message": "event not found"}), 404

    if request.method == 'DELETE':
        s.status = 'canceled'
        db.session.commit()
        return jsonify({"success": True, "event_id": _laon_event_id(s)})

    data = data0
    fields, errs = _laon_validate(data, partial=True)
    if errs:
        return jsonify({"success": False, "message": "; ".join(errs)}), 400
    if 'title' in fields:
        s.title = fields['title']
    if 'location' in fields:
        s.location = fields['location']
    if 'description' in fields:
        s.description = fields['description']
    if 'start' in fields and fields['start']:
        s.event_date = fields['start']
    if 'end' in fields and fields['end']:
        s.end_date = fields['end']
    if 'all_day' in fields:
        s.is_allday = fields['all_day']
    if s.end_date and s.event_date and s.event_date >= s.end_date:
        return jsonify({"success": False, "message": "start must be before end"}), 400
    db.session.commit()
    return jsonify({"success": True, "event_id": _laon_event_id(s)})



@tongbot_bp.route('/api/bot/schedule/share-feed', methods=['GET'])
def schedule_share_feed():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user or not user.email:
        return jsonify({"error": "이메일이 없습니다."}), 400
    sig = _unocum_feed_sig(user.email, user.id)
    rotate = request.args.get('rotate') in ('1', 'true', 'yes')
    row = _ensure_member_token(user, rotate=rotate)
    token = _member_token_value(user, row)
    base = f"{request.url_root.rstrip('/')}/api/v1/unocum_schedules"
    qs = f"?email={user.email}&sig={sig}&token={token}"
    return jsonify({
        "url": base + ".ics" + qs,
        "ics_url": base + ".ics" + qs,
        "json_url": base + qs,
        "token": token,
        "rotated": rotate,
    })


@tongbot_bp.route('/api/bot/schedule/reminders', methods=['GET'])
def bot_schedule_reminders():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    # 클라이언트 폴링마다 알림 대상 계산(백그라운드 스레드 불안정 시 보완)
    try:
        run_notification_check()
    except Exception:
        pass
    from models import ScheduleReminderLog
    logs = ScheduleReminderLog.query.filter_by(user_id=uid, seen=False).order_by(ScheduleReminderLog.event_date.asc()).all()
    out = []
    for l in logs:
        out.append({"id": l.id, "title": l.title, "event_date": l.event_date.strftime('%Y-%m-%d %H:%M') if l.event_date else '', "occ_date": l.occ_date, "kind": l.kind or 'schedule'})
    return jsonify({"reminders": out})

@tongbot_bp.route('/api/bot/schedule/reminder/seen', methods=['POST'])
def bot_schedule_reminder_seen():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    data = request.get_json() or {}
    ids = data.get('ids') or []
    from models import ScheduleReminderLog
    for l in ScheduleReminderLog.query.filter(ScheduleReminderLog.id.in_(ids), ScheduleReminderLog.user_id == uid).all():
        l.seen = True
    db.session.commit()
    return jsonify({"success": True})


# ---- 편지 알림 ----
@tongbot_bp.route('/api/bot/messages/unread', methods=['GET'])
def bot_messages_unread():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import Message, MessageReminderLog
    unread = Message.query.filter_by(receiver_id=uid, is_read=False).order_by(Message.created_at.desc()).all()
    # 이미 알림 보낸 쪽지 제외
    already_notified = {r.message_id for r in MessageReminderLog.query.filter_by(user_id=uid).all()}
    out = []
    for m in unread:
        if m.id not in already_notified:
            log = MessageReminderLog(user_id=uid, message_id=m.id, sender_name=m.sender_name, subject=m.subject or '(제목 없음)', sent_at=datetime.now(), seen=False)
            db.session.add(log)
            out.append({"id": log.id, "sender": m.sender_name or '알 수 없음', "subject": m.subject or '(제목 없음)', "created_at": m.created_at.strftime('%Y-%m-%d %H:%M') if m.created_at else ''})
    if out:
        db.session.commit()
    # 이미 알림 받은 미확인 쪽지도 목록에 포함 (토스트 갱신용)
    existing = MessageReminderLog.query.filter_by(user_id=uid, seen=False).order_by(MessageReminderLog.sent_at.desc()).limit(10).all()
    for r in existing:
        if not any(x['id'] == r.id for x in out):
            out.append({"id": r.id, "sender": r.sender_name or '알 수 없음', "subject": r.subject or '(제목 없음)', "created_at": r.sent_at.strftime('%Y-%m-%d %H:%M') if r.sent_at else ''})
    return jsonify({"messages": out})


@tongbot_bp.route('/api/bot/messages/reminder/seen', methods=['POST'])
def bot_messages_reminder_seen():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    data = request.get_json() or {}
    ids = data.get('ids') or []
    from models import MessageReminderLog
    for r in MessageReminderLog.query.filter(MessageReminderLog.id.in_(ids), MessageReminderLog.user_id == uid).all():
        r.seen = True
    db.session.commit()
    return jsonify({"success": True})


# ---- WebPush (Service Worker) ----
@tongbot_bp.route('/sw.js')
def sw_js():
    resp = make_response(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'sw.js'), encoding='utf-8').read())
    resp.headers['Content-Type'] = 'application/javascript'
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp

@tongbot_bp.route('/api/bot/schedule/push/subscribe', methods=['POST'])
def push_subscribe():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인 필요"}), 401
    data = request.get_json() or {}
    endpoint = data.get('endpoint')
    p256dh = data.get('p256dh') or (data.get('keys') or {}).get('p256dh')
    auth = data.get('auth') or (data.get('keys') or {}).get('auth')
    if not (endpoint and p256dh and auth):
        return jsonify({"error": "invalid subscription"}), 400
    from models import PushSubscription
    sub = PushSubscription.query.filter_by(user_id=uid, endpoint=endpoint).first()
    if not sub:
        sub = PushSubscription(user_id=uid, endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.session.add(sub)
    else:
        sub.p256dh = p256dh; sub.auth = auth
    db.session.commit()
    return jsonify({"success": True})

@tongbot_bp.route('/api/bot/schedule/push/unsubscribe', methods=['POST'])
def push_unsubscribe():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인 필요"}), 401
    data = request.get_json() or {}
    endpoint = data.get('endpoint')
    from models import PushSubscription
    if endpoint:
        PushSubscription.query.filter_by(user_id=uid, endpoint=endpoint).delete()
    else:
        PushSubscription.query.filter_by(user_id=uid).delete()
    db.session.commit()
    return jsonify({"success": True})

def run_notification_check():
    from datetime import datetime, timezone, timedelta
    import calendar as _cal
    from run import app
    from models import TongBotSchedule, ScheduleReminderLog
    with app.app_context():
        now = datetime.now()  # KST
        scheds = TongBotSchedule.query.filter(TongBotSchedule.reminder_minutes != 0).all()
        def _add_months(dt, n):
            y, m = dt.year, dt.month + n
            while m > 12:
                m -= 12; y += 1
            last = _cal.monthrange(y, m)[1]
            return dt.replace(year=y, month=m, day=min(dt.day, last))
        def nth_wd(y, m, wd, n):
            d = 1
            while datetime(y, m, d).weekday() != wd:
                d += 1
            d += (n - 1) * 7
            if d > _cal.monthrange(y, m)[1]:
                return -1
            return d
        def gen_occ(s, start_dt, end_dt):
            out = []
            ev = s.event_date
            # DB가 timestamptz(aware UTC)로 반환해도 앱 관례(naive KST 벽시계)에 맞춰 tz 제거
            if ev and ev.tzinfo:
                ev = ev.replace(tzinfo=None)
            if not s.is_recurring:
                if start_dt <= ev <= end_dt:
                    out.append(ev)
                return out
            end = s.repeat_end_date or (datetime(2999, 12, 31) if s.repeat_infinite else ev)
            if end > end_dt:
                end = end_dt
            rt = s.repeat_type or ''
            interval = s.repeat_interval or 1
            wd_mask = s.repeat_weekdays or 0
            wom = s.repeat_week_of_month or 0
            moy = s.repeat_month_of_year or 0
            cur = max(ev, datetime(start_dt.year, start_dt.month, start_dt.day))
            while cur <= end:
                if wd_mask:
                    wd = cur.weekday()
                    if wd_mask & (1 << wd):
                        ok = True
                        if moy and cur.month != moy:
                            ok = False
                        elif wom and cur.day != nth_wd(cur.year, cur.month, wd, wom):
                            ok = False
                        if ok:
                            out.append(datetime(cur.year, cur.month, cur.day, ev.hour, ev.minute))
                    cur += timedelta(days=1)
                elif rt == 'daily':
                    if (cur - ev).days % interval == 0:
                        out.append(datetime(cur.year, cur.month, cur.day, ev.hour, ev.minute))
                    cur += timedelta(days=1)
                elif rt == 'weekly':
                    if cur.weekday() == ev.weekday() and ((cur - ev).days // 7) % interval == 0:
                        out.append(datetime(cur.year, cur.month, cur.day, ev.hour, ev.minute))
                    cur += timedelta(days=1)
                elif rt == 'monthly':
                    is_lastday = bool(getattr(s, 'repeat_lastday', False))
                    last_day = _cal.monthrange(cur.year, cur.month)[1]
                    day_ok = (cur.day == last_day) if is_lastday else (cur.day == ev.day)
                    if day_ok:
                        months = (cur.year - ev.year) * 12 + (cur.month - ev.month)
                        if months % interval == 0:
                            out.append(datetime(cur.year, cur.month, cur.day, ev.hour, ev.minute))
                        cur = _add_months(cur, 1)
                    else:
                        cur += timedelta(days=1)
                elif rt == 'yearly':
                    if cur.month == ev.month and cur.day == ev.day:
                        if (cur.year - ev.year) % interval == 0:
                            out.append(datetime(cur.year, cur.month, cur.day, ev.hour, ev.minute))
                        cur = _add_months(cur, 12)
                    else:
                        cur += timedelta(days=1)
                else:
                    cur += timedelta(days=1)
            return out
        for s in scheds:
            minutes = s.reminder_minutes or 0
            if minutes == 0:
                continue
            # minutes == -1 -> '정각'(예약된 시간 그 자체에 알림)
            is_exact = (minutes == -1)
            eff_minutes = 0 if is_exact else minutes
            window_end = now + timedelta(minutes=eff_minutes)
            occs = gen_occ(s, now - timedelta(days=2), window_end)
            for dt in occs:
                reminder_t = dt - timedelta(minutes=eff_minutes)
                # 창(reminder_t~dt)을 놓쳐도 복구 시점까지 최대 1시간 내 알림 생성
                if reminder_t <= now < dt + timedelta(minutes=60):
                    occ_date = dt.strftime('%Y-%m-%d')
                    exists = ScheduleReminderLog.query.filter_by(schedule_id=s.id, occ_date=occ_date).first()
                    if not exists:
                        log = ScheduleReminderLog(user_id=s.user_id, schedule_id=s.id, occ_date=occ_date, title=s.title, event_date=dt, seen=False)
                        db.session.add(log)
                        db.session.flush()
                        # WebPush 전송 (탭이 닫혀 있어도 OS 알림)
                        try:
                            from models import PushSubscription
                            from services.push import send_push
                            subs = PushSubscription.query.filter_by(user_id=s.user_id).all()
                            for sub in subs:
                                ok = send_push(sub, s.title or '알림', (dt.strftime('%Y-%m-%d %H:%M') if dt else '') + ' 일정 알림')
                                if not ok:
                                    db.session.delete(sub)
                        except Exception:
                            pass
        # 메모 리마인더: reminder_at 예약 시각이 됐거나 최대 1시간 내 놓친 메모 → 알림 로그 생성
        from models import TongBotMemo
        memos = TongBotMemo.query.filter(
            TongBotMemo.user_id.isnot(None),
            TongBotMemo.reminder_at.isnot(None),
            TongBotMemo.done != True,
        ).all()
        for mem in memos:
            ra = mem.reminder_at
            if ra and ra.tzinfo:
                ra = ra.replace(tzinfo=None)
            if not ra:
                continue
            # 예약 시각이 지났고, 아직 알림 로그가 없다면 생성 (복구 시 60분 내)
            if ra <= now < ra + timedelta(minutes=60):
                exists = ScheduleReminderLog.query.filter_by(memo_id=mem.id, kind='memo').first()
                if not exists:
                    title = (mem.content or '메모')[:50]
                    log = ScheduleReminderLog(user_id=mem.user_id, memo_id=mem.id, kind='memo',
                                              occ_date=ra.strftime('%Y-%m-%d'), title=title,
                                              event_date=ra, seen=False)
                    db.session.add(log)
                    db.session.flush()
                    try:
                        from models import PushSubscription
                        from services.push import send_push
                        subs = PushSubscription.query.filter_by(user_id=mem.user_id).all()
                        for sub in subs:
                            ok = send_push(sub, title + ' 메모 알림', (ra.strftime('%Y-%m-%d %H:%M') if ra else '') + ' 메모 알림')
                            if not ok:
                                db.session.delete(sub)
                    except Exception:
                        pass
        db.session.commit()

@tongbot_bp.route('/api/bot/schedule/attachment', methods=['POST'])
def bot_schedule_attachment():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    files = request.files.getlist('file')
    if not files:
        return jsonify({"error": "파일이 없습니다."}), 400
    from flask import current_app
    import os, uuid
    from services.security import secure_save
    base_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'schedules', str(uid))
    if not os.path.exists(base_dir):
        os.makedirs(base_dir)
    IMG_EXTS = {'png','jpg','jpeg','gif','webp'}
    DOC_MAGIC = {b'%PDF': True, b'PK\x03\x04': True, b'\xd0\xcf\x11\xe0': True}
    urls = []
    for f in files:
        if not f or not f.filename:
            continue
        ext = f.filename.rsplit('.', 1)[1].lower() if '.' in f.filename else ''
        try:
            if ext in IMG_EXTS:
                p = secure_save(f, base_dir)
                fname = p.rsplit('/', 1)[1]
                urls.append('/static/uploads/schedules/%s/%s' % (uid, fname))
            else:
                f.seek(0, os.SEEK_END); size = f.tell(); f.seek(0)
                if size > 30 * 1024 * 1024:
                    continue
                if ext in ('txt','csv','md','hwp'):
                    ok = True
                else:
                    header = f.read(8); f.seek(0)
                    ok = any(header[:len(m)] == m for m in DOC_MAGIC)
                if not ok:
                    continue
                safe = '%s.%s' % (uuid.uuid4().hex, ext)
                f.seek(0)
                f.save(os.path.join(base_dir, safe))
                urls.append('/static/uploads/schedules/%s/%s' % (uid, safe))
        except Exception:
            continue
    if not urls:
        return jsonify({"error": "업로드 실패"}), 400
    return jsonify({"urls": urls})

@tongbot_bp.route('/api/bot/schedule/update', methods=['POST'])
def bot_schedule_update():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    s = TongBotSchedule.query.get(data.get('id'))
    if not s or s.user_id != uid: return jsonify({"error":"권한없음"}),403
    is_move_event = s.title and ('이동' in s.title or '귀가' in s.title)
    old_date = s.event_date
    old_end = s.end_date
    old_loc = s.location
    old_is_recurring = s.is_recurring
    old_repeat_type = s.repeat_type
    old_repeat_interval = s.repeat_interval
    old_repeat_weekdays = s.repeat_weekdays
    old_repeat_wom = s.repeat_week_of_month
    old_repeat_moy = s.repeat_month_of_year
    old_repeat_infinite = s.repeat_infinite
    old_repeat_end = s.repeat_end_date
    if data.get('title'): s.title = data['title']
    if data.get('location') is not None: s.location = data['location']
    if data.get('description'): s.description = data['description']
    memo_changed = data.get('memo') is not None and data.get('memo') != s.memo
    if 'memo' in data:
        s.memo = data['memo'] or ''
    # 사용자가 이동/귀가 일정의 메모(경로)를 직접 편집하면 자동 재생성 대상에서 제외
    if memo_changed and is_move_event and s.kind == 'route':
        s.kind = 'custom_route'
    if data.get('departure_location') is not None: s.departure_location = data['departure_location']
    if data.get('return_location') is not None: s.return_location = data['return_location']
    if data.get('event_date'):
        try: s.event_date = datetime.fromisoformat(data['event_date'])
        except: pass
    if data.get('end_date'):
        try: s.end_date = datetime.fromisoformat(data['end_date'])
        except: pass
    if 'is_allday' in data: s.is_allday = data['is_allday']
    if 'busy' in data: s.busy = bool(data['busy'])
    if 'is_recurring' in data: s.is_recurring = data['is_recurring']
    if data.get('repeat_type') is not None: s.repeat_type = data['repeat_type']
    if data.get('repeat_weekdays') is not None: s.repeat_weekdays = data.get('repeat_weekdays') or 0
    if data.get('repeat_week_of_month') is not None: s.repeat_week_of_month = data.get('repeat_week_of_month') or 0
    if data.get('repeat_month_of_year') is not None: s.repeat_month_of_year = data.get('repeat_month_of_year') or 0
    if 'repeat_lastday' in data: s.repeat_lastday = bool(data.get('repeat_lastday', False))
    if data.get('reminder_minutes') is not None: s.reminder_minutes = data.get('reminder_minutes') or 0
    if data.get('repeat_exceptions') is not None: s.repeat_exceptions = data.get('repeat_exceptions') or ''
    if data.get('is_recurring'):
        _u_end = s.end_date
        if data.get('end_date'):
            try: _u_end = datetime.fromisoformat(data['end_date'])
            except Exception: pass
        if not _u_end:
            s.repeat_infinite = True
            s.repeat_end_date = None
        elif s.event_date and _u_end < s.event_date:
            s.repeat_infinite = True
            s.repeat_end_date = None
        else:
            s.repeat_infinite = False
            s.repeat_end_date = _u_end
    else:
        s.repeat_infinite = False
        s.repeat_end_date = None
    _busy_now = True if s.busy is None else bool(s.busy)
    _is_move_now = ('이동' in (s.title or '')) or ('귀가' in (s.title or ''))
    if _busy_now and not _is_move_now:
        _st, _en = _schedule_time_range(s.event_date, s.end_date, bool(s.is_allday))
        _conf = _find_schedule_conflict(uid, _st, _en, exclude_id=s.id)
        if _conf:
            db.session.rollback()
            _ct = (_conf.title or '').strip() or '일정'
            return jsonify({"error": f"같은 시간에 이미 일정이 있습니다: {_ct}", "conflict": True}), 409
    db.session.commit()
    parsed = False
    if is_move_event and memo_changed and s.memo:
        try:
            ai_steps = _parse_memo_to_steps(s.memo, s.title, s.departure_location or '', s.return_location or s.location or '')
            if ai_steps and isinstance(ai_steps, list) and ai_steps:
                steps = []
                for st in ai_steps:
                    if not isinstance(st, dict): continue
                    mode = _normalize_mode(st.get('mode', ''))
                    steps.append({
                        'mode': mode,
                        'from': st.get('from') or '',
                        'to': st.get('to') or '',
                        'time_min': max(0, int(float(st.get('time_min', 0) or 0))),
                        'detail': st.get('detail') or '',
                        'subway_name': st.get('subway_name') or '',
                        'bus_no': st.get('bus_no') or '',
                    })
                if steps:
                    total = sum(x['time_min'] for x in steps)
                    dest_name = s.return_location or s.location or '목적지'
                    narrative = _memo_narrative(steps, dest_name)
                    route_data = json.loads(s.content) if s.content else {}
                    route_data['steps'] = steps
                    route_data['total_min'] = total
                    route_data['narrative'] = narrative
                    route_data.pop('estimate', None)
                    route_data.pop('from_lat', None); route_data.pop('from_lng', None)
                    route_data.pop('to_lat', None); route_data.pop('to_lng', None)
                    s.content = json.dumps(route_data, ensure_ascii=False)
                    s.description = narrative
                    parsed = True
        except Exception:
            parsed = False
    db.session.commit()
    if not is_move_event:
        new_date = s.event_date
        new_loc = s.location
        new_end = s.end_date
        loc_changed = data.get('location') is not None and new_loc != old_loc
        date_changed = data.get('event_date') is not None and new_date != old_date
        end_changed = data.get('end_date') is not None and new_end != old_end
        if loc_changed or date_changed or end_changed or (old_is_recurring != s.is_recurring) or (old_repeat_type != s.repeat_type) or (old_repeat_weekdays != s.repeat_weekdays) or (old_repeat_wom != s.repeat_week_of_month) or (old_repeat_moy != s.repeat_month_of_year) or (old_repeat_infinite != s.repeat_infinite) or (old_repeat_end != s.repeat_end_date):
            # 모일정 변경: 이동/귀가 재생성이 필요함을 표시 후 백그라운드 재계산
            s.route_dirty = True
            db.session.commit()
            enqueue_recalc(uid)
    warning = None
    if s.location and not is_move_event:
        _lat, _lng = _geocode_location(s.location)
        if not (_lat and _lng):
            warning = "장소가 분명하지 않습니다"
    return jsonify({"success": True, "warning": warning, "route_parsed": parsed, "estimate": parsed})

@tongbot_bp.route('/api/bot/schedule/delete', methods=['POST'])
def bot_schedule_delete():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    s = TongBotSchedule.query.get(data.get('id'))
    if not s or s.user_id != uid: return jsonify({"error":"권한없음"}),403
    mode = data.get('mode', 'all')
    occ_date = data.get('date')
    is_move = s.title and ('이동' in s.title or '귀가' in s.title)
    # 반복 일정 분할 삭제
    if s.is_recurring and occ_date and mode in ('this_after', 'this_only'):
        try:
            occ = datetime.strptime(occ_date[:10], '%Y-%m-%d')
        except:
            occ = None
        start = s.event_date
        if mode == 'this_only' and occ:
            import json as _json
            exc = []
            try: exc = _json.loads(s.repeat_exceptions or '[]')
            except: exc = []
            if occ_date[:10] not in exc:
                exc.append(occ_date[:10])
            s.repeat_exceptions = _json.dumps(exc, ensure_ascii=False)
            if not is_move and occ:
                _ensure_day_routes(uid, datetime(occ.year, occ.month, occ.day, s.event_date.hour, s.event_date.minute))
            db.session.commit()
            return jsonify({"success": True})
        if mode == 'this_after':
            if not occ or (start and occ <= start):
                pass  # 시작일 포함 이후 = 전체 삭제로 진행
            else:
                s.end_date = occ - timedelta(days=1)
                s.repeat_infinite = False
                db.session.commit()
                if not is_move:
                    _tail_end = s.repeat_end_date.date() if s.repeat_end_date else (occ + timedelta(days=730)).date()
                    _cur = occ.date()
                    _g = 0
                    while _cur <= _tail_end and _g < 2000:
                        _g += 1
                        _ensure_day_routes(uid, datetime(_cur.year, _cur.month, _cur.day))
                        _cur += timedelta(days=1)
                return jsonify({"success": True})
    # 전체 삭제 (기본)
    evt_date = s.event_date
    _was_recurring = s.is_recurring
    _rec_type = s.repeat_type
    _rec_interval = s.repeat_interval
    _rec_weekdays = s.repeat_weekdays
    _rec_wom = s.repeat_week_of_month
    _rec_moy = s.repeat_month_of_year
    _rec_infinite = s.repeat_infinite
    _rec_end = s.repeat_end_date
    # 삭제 대상 날짜 수집 (모일정 삭제 시 해당 날짜의 잔여 이동/귀가 정리용)
    _affected_days = set()
    if evt_date:
        _affected_days.add(evt_date.date())
    if _was_recurring and evt_date:
        try:
            for _o in _gen_occurrences(s):
                _a = _o if (hasattr(_o, 'year') and not hasattr(_o, 'hour')) else _o.date()
                _affected_days.add(_a)
        except Exception:
            pass
    db.session.delete(s)
    db.session.flush()
    db.session.commit()
    if not is_move and _affected_days:
        # 해당 날짜들의 이동/귀가만 재계산 (모일정 제거 반영)
        enqueue_recalc(uid, days=sorted(_affected_days))
    return jsonify({"success":True})

@tongbot_bp.route('/schedule')
@tongbot_bp.route('/schedule2')
def schedule_page():
    if not session.get('user_id'):
        return redirect(url_for('auth.login', next=request.path))
    return _serve_spa()

@tongbot_bp.route('/memo')
def memo_page():
    if not session.get('user_id'):
        return redirect(url_for('auth.login', next=request.path))
    return _serve_spa()

@tongbot_bp.route('/api/bot/schedule/common', methods=['POST'])
def schedule_common():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    date = data.get('date','')
    duration = data.get('duration',60)
    friend_ids = data.get('friend_ids',[])
    if not date: return jsonify({"slots":[]})
    all_ids = [uid] + friend_ids
    all_busy = {}
    import json
    for fid in all_ids:
        schedules = TongBotSchedule.query.filter_by(user_id=fid).all()
        busy_times = []
        for s in schedules:
            if s.event_date and str(s.event_date)[:10] == date:
                t = str(s.event_date)[11:16]
                busy_times.append(t)
        all_busy[fid] = set(busy_times)
    # Find common free slots
    slots = []
    for h in range(6, 23):
        for m in range(0, 60, 30):
            time = f"{h:02d}:{m:02d}"
            if any(time in busy for busy in all_busy.values()):
                continue
            # Count consecutive free minutes
            free_min = 0
            tm = h*60 + m
            while tm < 23*60:
                ct = f"{tm//60:02d}:{tm%60:02d}"
                if any(ct in busy for busy in all_busy.values()):
                    break
                free_min += 30
                tm += 30
                if free_min >= duration:
                    break
            if free_min >= duration:
                slots.append({"time":time,"free_min":free_min})
    return jsonify({"slots":slots,"friend_count":len(all_ids),"date":date})

@tongbot_bp.route('/api/bot/schedule/invite', methods=['POST'])
def schedule_invite():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    title = data.get('title','약속')
    date = data.get('date','')
    time = data.get('time','')
    duration = data.get('duration',60)
    friend_ids = data.get('friend_ids',[])
    if not date or not time: return jsonify({"error":"날짜/시간 필요"})
    sender = User.query.get(uid)
    event_date = f"{date} {time}:00"
    for fid in friend_ids:
        msg = f'<div style="text-align:center;padding:10px;"><strong>📅 약속 제안: {title}</strong><br><small>{sender.username}님의 제안</small><br>🕐 {date} {time} ({duration}분)<hr style="margin:5px 0;"><a href="https://unocum.kr/schedule?accept={uid}&date={event_date}&title={title}" style="display:inline-block;padding:6px 12px;background:#198754;color:#fff;border-radius:6px;text-decoration:none;margin:2px;">✅ 수락</a> <a href="https://unocum.kr/schedule?decline={uid}" style="display:inline-block;padding:6px 12px;background:#dc3545;color:#fff;border-radius:6px;text-decoration:none;margin:2px;">❌ 거절</a></div>'
        db.session.add(Message(sender_id=uid, sender_name=sender.username, receiver_id=fid,
            subject=f'📅 약속 제안: {title}', content=msg, sender_role='member'))
    db.session.commit()
    return jsonify({"success":True,"msg":f"{len(friend_ids)}명에게 약속 제안을 보냈습니다!"})

@tongbot_bp.route('/api/bot/schedule/plan', methods=['POST'])
def schedule_plan():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    data = request.get_json()
    date = data.get('date','')
    items = data.get('items',[])
    user = User.query.get(uid)
    from_loc = data.get('from','') or f"{user.town or ''} {user.village or ''}".strip() or '양평'
    to_loc = data.get('to','') or from_loc
    from services.transit import haversine_km, geocode_address, estimate_transit_time_rough
    from config import Config
    s = geocode_address(from_loc, Config.KAKAO_REST_API_KEY) if from_loc else None
    start_coords = (s['lat'], s['lng']) if s else (37.49, 127.49)
    e = geocode_address(to_loc, Config.KAKAO_REST_API_KEY) if to_loc else None
    end_coords = (e['lat'], e['lng']) if e else start_coords
    plan = []
    prev_coords = start_coords
    for item in items:
        g = geocode_address(item.get('loc',''), Config.KAKAO_REST_API_KEY) if item.get('loc') else None
        coords = (g['lat'], g['lng']) if g else None
        travel = estimate_transit_time_rough(prev_coords[0], prev_coords[1], coords[0] if coords else prev_coords[0], coords[1] if coords else prev_coords[1])
        if item.get('time'):
            arr_min = int(item['time'].split(':')[0])*60 + int(item['time'].split(':')[1])
        else:
            arr_min = 540
        dep_prev = arr_min - travel
        dep_str = f"{dep_prev//60:02d}:{dep_prev%60:02d}"
        end_min = arr_min + item.get('dur',60)
        end_str = f"{end_min//60:02d}:{end_min%60:02d}"
        plan.append({'title':item['title'],'arrive':item.get('time','--:--'),'dur':item.get('dur',60),'travel_min':travel,'leave_when':end_str,'depart_prev':dep_str})
        prev_coords = coords if coords else prev_coords
    last_end = end_min if items else 540
    travel_home = estimate_transit_time_rough(prev_coords[0], prev_coords[1], end_coords[0], end_coords[1])
    arrive_home = f"{(last_end+travel_home)//60:02d}:{(last_end+travel_home)%60:02d}"
    first_leave = plan[0]['depart_prev'] if plan else '09:00'
    return jsonify({'date':date,'from':from_loc,'to':to_loc,'leave_time':first_leave,'plan':plan,'arrive_home':arrive_home})

@tongbot_bp.route('/admin/tongbot/monitor')
def admin_tongbot_monitor():
    if session.get('role') not in ('admin', 'leader'):
        return "권한 없음", 403
    bots = TongBot.query.order_by(TongBot.updated_at.desc()).limit(50).all()
    result = []
    for b in bots:
        u = User.query.get(b.user_id)
        result.append({
            "bot_name": b.bot_name, "user": u.username if u else '?',
            "level": b.level, "intimacy": b.intimacy, "chat_count": b.chat_count,
            "mood": b.mood, "tone": b.tone,
            "last_active": b.updated_at.strftime("%m/%d %H:%M") if b.updated_at else '',
            "memory_len": len(b.memory or ''),
        })
    return jsonify({"bots": result})

@tongbot_bp.route('/api/bot/upload', methods=['POST'])
def bot_upload():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    f = request.files.get('file')
    if not f:
        return jsonify({"error": "파일이 없습니다."})
    from services.security import validate_upload, secure_save
    ok, msg = validate_upload(f)
    if not ok:
        return jsonify({"error": msg})
    try:
        upload_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'tongbot')
        os.makedirs(upload_dir, exist_ok=True)
        url = secure_save(f, upload_dir)
        return jsonify({"url": url, "filename": os.path.basename(url)})
    except Exception as e:
        return jsonify({"error": str(e)})

# ─── 벗 채팅 ───

@tongbot_bp.route('/api/chat/friends')
def chat_friends():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    import json
    cache = FriendCache.query.get(uid)
    if cache:
        friend_ids = json.loads(cache.friend_ids or '[]')
    else:
        from models import Friend
        f1 = Friend.query.filter_by(requester_id=uid, status='accepted').all()
        f2 = Friend.query.filter_by(receiver_id=uid, status='accepted').all()
        friend_ids = list(set([f.receiver_id for f in f1] + [f.requester_id for f in f2]))
        db.session.add(FriendCache(user_id=uid, friend_ids=json.dumps(friend_ids)))
        db.session.commit()
    users = User.query.filter(User.id.in_(friend_ids)).all() if friend_ids else []
    return jsonify({"friends":[{"id":u.id,"username":u.username,"email":view_email(u.id, u.email),"name":view_email(u.id, u.email) or u.username,"town":u.town or "","village":u.village or ""} for u in users]})

def _rebuild_friend_cache(uid):
    from models import Friend
    import json
    f1 = Friend.query.filter_by(requester_id=uid, status='accepted').all()
    f2 = Friend.query.filter_by(receiver_id=uid, status='accepted').all()
    friend_ids = set()
    for f in f1: friend_ids.add(f.receiver_id)
    for f in f2: friend_ids.add(f.requester_id)
    cache = FriendCache.query.get(uid)
    if cache:
        cache.friend_ids = json.dumps(list(friend_ids))
        cache.updated_at = datetime.now()
    else:
        db.session.add(FriendCache(user_id=uid, friend_ids=json.dumps(list(friend_ids))))
    db.session.commit()

@tongbot_bp.route('/api/chat/rooms', methods=['GET','POST'])
def chat_rooms():
    uid = session.get('user_id')
    if not uid: return jsonify({"error": "로그인"}), 401
    if request.method == 'POST':
        data = request.json
        name = data.get('name','채팅방')
        friends = data.get('friends',[])
        schedule = data.get('schedule')
        if not friends: return jsonify({"error":"벗을 선택하세요"})
        import json, datetime as _dt
        pids = [uid] + friends
        status_map = {str(uid): 'joined'}
        for f in friends: status_map[str(f)] = 'invited'
        room = ChatRoom(name=name, creator_id=uid, participants=json.dumps(pids),
                       status_map=json.dumps(status_map),
                       expires_at=datetime.now() + _dt.timedelta(hours=2))
        db.session.add(room)
        db.session.flush()
        # 일정 연결
        if schedule and schedule.get('title') and schedule.get('event_date'):
            try:
                s = TongBotSchedule(user_id=uid, title=schedule['title'],
                    description=schedule.get('description',''),
                    event_date=datetime.fromisoformat(schedule['event_date']),
                    invited_user_ids=json.dumps(friends))
                db.session.add(s)
            except: pass
        # 초대 쪽지 발송
        creator = User.query.get(uid)
        invite_msg = f'<div style="text-align:center;padding:10px;"><strong>💬 채팅 초대: {name}</strong><br><small>{creator.username}님이 초대했습니다</small><hr style="margin:5px 0;"><a href="https://unocum.kr/chat?room={room.id}&action=join" style="display:inline-block;padding:6px 12px;background:#198754;color:#fff;border-radius:6px;text-decoration:none;margin:2px;">✅ 입장</a> <a href="https://unocum.kr/chat?room={room.id}&action=decline" style="display:inline-block;padding:6px 12px;background:#dc3545;color:#fff;border-radius:6px;text-decoration:none;margin:2px;">❌ 거절</a> <a href="https://unocum.kr/chat?room={room.id}&action=monitor" style="display:inline-block;padding:6px 12px;background:#6c757d;color:#fff;border-radius:6px;text-decoration:none;margin:2px;">👁️ 모니터링</a></div>'
        for fid in friends:
            db.session.add(Message(sender_id=uid, sender_name=creator.username, receiver_id=fid,
                subject=f'💬 채팅 초대: {name}', content=invite_msg, sender_role='member'))
        # 통벗 입장
        bot = _get_bot(uid)
        db.session.add(ChatMessage(room_id=room.id, user_id=None, username=bot.bot_name,
            message=f"채팅방이 개설되었습니다! {len(friends)}명의 벗을 초대했습니다. 💕", is_bot=True))
        db.session.commit()
        return jsonify({"id": room.id, "name": name})
    import json
    # 만료된 방 정리
    ChatRoom.query.filter(ChatRoom.is_active==True, ChatRoom.expires_at < datetime.now()).update({"is_active":False}, synchronize_session=False)
    db.session.commit()
    rooms = ChatRoom.query.filter(ChatRoom.is_active==True, ChatRoom.participants.contains(str(uid))).order_by(ChatRoom.created_at.desc()).limit(20).all()
    result = []
    for r in rooms:
        pids = json.loads(r.participants or '[]')
        names = []
        for pid in pids:
            u = User.query.get(pid)
            names.append(u.username if u else str(pid))
        result.append({"id": r.id, "name": r.name, "participants": names, "created": r.created_at.strftime("%H:%M") if r.created_at else ''})
    return jsonify({"rooms": result})

@tongbot_bp.route('/api/chat/messages/<int:room_id>', methods=['GET','POST'])
def chat_messages(room_id):
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    import json
    room = ChatRoom.query.get_or_404(room_id)
    pids = json.loads(room.participants or '[]')
    if uid not in pids: return jsonify({"error":"권한없음"}),403
    if request.method == 'POST':
        msg = request.json.get('message','').strip()
        if not msg: return jsonify({"error":"내용입력"})
        # 비방 감지
        bad_words = ['바보','멍청','죽어','꺼져','XX','시발','병신']
        is_bad = any(w in msg for w in bad_words)
        db.session.add(ChatMessage(room_id=room_id, user_id=uid, username=session.get('username',''), message=msg))
        if is_bad:
            bot = _get_bot(uid)
            db.session.add(ChatMessage(room_id=room_id, user_id=None, username=bot.bot_name,
                message=f"⚠️ 부적절한 표현이 감지되었습니다. 서로 존중하는 대화를 부탁드려요.", is_bot=True))
        db.session.commit()
        # 통벗 조율 (5회마다)
        count = ChatMessage.query.filter_by(room_id=room_id, is_bot=False).count()
        if count % 5 == 0:
            _moderate_chat(room_id)
    return jsonify({"ok":True})

@tongbot_bp.route('/api/bot/trip/plan', methods=['POST'])
def bot_trip_plan():
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    msg = request.json.get('message','').strip()
    if not msg: return jsonify({"error":"메시지를 입력하세요."})
    user = User.query.get(uid)
    if not user: return jsonify({"error":"사용자 없음"}), 404

    def _hm_to_min(t):
        p=t.split(':'); return int(p[0])*60+int(p[1]) if len(p)>1 else int(p[0])

    home_addr = f"{user.town or ''} {user.village or ''}".strip()
    if user.curr_address: home_addr = user.curr_address
    home_lat = user.curr_latitude
    home_lng = user.curr_longitude

    office_addr = user.office_address or ''
    office_lat = user.office_latitude
    office_lng = user.office_longitude
    work_start = user.work_start_time or '09:00'

    motif_key = current_app.config.get('MOTIF_API_KEY', os.getenv('MOTIF_API_KEY',''))
    if not motif_key: return jsonify({"error":"AI 서비스 불가"})

    # Step 1: Parse date first
    today = datetime.now()
    date_prompt = f"""Extract the date from this Korean text as YYYY-MM-DD format. If "오늘" → {today.strftime('%Y-%m-%d')}. If "내일" → {(today+timedelta(days=1)).strftime('%Y-%m-%d')}. If month/day given like "7월11일" → 2026-07-11.
Output ONLY the date in YYYY-MM-DD format, nothing else.
Text: {msg}"""
    try:
        dr = requests.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
            headers={'Authorization':f'Bearer {motif_key}','Content-Type':'application/json'},
            json={'model':'gemini-flash-lite-latest','messages':[{'role':'user','content':date_prompt}],'temperature':0,'max_tokens':20}, timeout=10)
        event_date_str = dr.json()['choices'][0]['message']['content'].strip()
        import re as _re
        dm = _re.search(r'\d{4}-\d{2}-\d{2}', event_date_str)
        if dm: event_date_str = dm.group()
        else: event_date_str = today.strftime('%Y-%m-%d')
    except:
        event_date_str = today.strftime('%Y-%m-%d')

    # Step 2: Parse itinerary stops
    system_prompt = f"""Parse the user's Korean itinerary into a JSON array of stops with format:
[{{"title":"리얼리스트 미팅","name":"리얼리스트","time":"10:00","location":"양평읍 리얼리스트","type":"meeting"}}]

Rules:
- "title" is schedule title including activity (미팅, 방문, 모임 etc.)
- "name" is short place name for 이동 schedule naming
- "time" is arrival time in HH:MM format. 오전10시→10:00, 오후2시→14:00, 저녁7시→19:00
- "location" is full location for geocoding (include town/area prefix like 양평읍, 옥천, 용문)
- "type" is always "meeting"
- Output ONLY JSON array, no explanation
- Include ALL stops mentioned"""
    try:
        resp = requests.post('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
            headers={'Authorization':f'Bearer {motif_key}','Content-Type':'application/json'},
            json={'model':'gemini-flash-lite-latest','messages':[
                {'role':'system','content':system_prompt},
                {'role':'user','content':msg}
            ],'temperature':0.1,'max_tokens':1000}, timeout=15)
        ai_text = resp.json()['choices'][0]['message']['content'].strip()
        import re, json as _json
        json_match = re.search(r'\[.*\]', ai_text, re.DOTALL)
        if not json_match: return jsonify({"error":"일정을 파싱하지 못했습니다","ai_raw":ai_text})
        stops = _json.loads(json_match.group())
    except Exception as e:
        return jsonify({"error":f"AI 파싱 오류: {str(e)}"})

    if not stops: return jsonify({"error":"일정이 없습니다."})

    # Check temp accommodation for this date
    try:
        evt_date = datetime.strptime(event_date_str, '%Y-%m-%d')
        if user.temp_address and user.temp_latitude and user.temp_longitude and user.temp_start_date and user.temp_end_date:
            if user.temp_start_date <= evt_date <= user.temp_end_date:
                home_addr = f"[임시] {user.temp_address}"
                home_lat = user.temp_latitude
                home_lng = user.temp_longitude
    except:
        pass

    from services.directions import plan_segment, format_itinerary, format_memo_compact, format_memo_narrative, haversine_km
    import json as _json
    naver_id = current_app.config.get('NAVER_CLIENT_ID', os.getenv('NAVER_CLIENT_ID', ''))
    naver_secret = current_app.config.get('NAVER_CLIENT_SECRET', os.getenv('NAVER_CLIENT_SECRET', ''))
    odsay_key = os.getenv('ODSAY_API_KEY', current_app.config.get('ODSAY_API_KEY', ''))
    google_key = os.getenv('GOOGLE_MAPS_API_KEY', current_app.config.get('GOOGLE_MAPS_API_KEY', ''))

    entries = []
    first_stop = stops[0]
    last_stop = stops[-1]

    # Step 3: Create meeting schedules
    for s in stops:
        stime = s.get('time','12:00')
        stitle = s.get('title','') or s.get('name','')
        sname = s.get('name','') or stitle
        sloc = s.get('location','') or sname
        evt_dt = datetime.strptime(f"{event_date_str} {stime}", "%Y-%m-%d %H:%M")
        evt = TongBotSchedule(user_id=uid, title=stitle,
            event_date=evt_dt, location=sloc, memo="")
        db.session.add(evt)
        db.session.flush()
        entries.append({"id":evt.id,"title":stitle,"date":event_date_str,"time":stime,"location":sloc,"type":"meeting"})

    # Step 4: Check if first stop is at office → can we go from office?
    need_home_start = False
    origin_label = f"회사({office_addr})"
    origin_lat = office_lat
    origin_lng = office_lng

    if office_addr and office_lat:
        fs_loc = first_stop.get('location','') or first_stop.get('name','')
        loc_lat, loc_lng = _geocode_location(fs_loc)
        if loc_lat and office_lat:
            d = haversine_km(office_lat, office_lng, loc_lat, loc_lng)
            if d > 1.0:
                ws = _hm_to_min(work_start)
                arr = _hm_to_min(first_stop.get('time','10:00'))
                avail_min = arr - ws
                travel_need = round(d / 20 * 60) + 25
                if travel_need > avail_min:
                    need_home_start = True

    if need_home_start or not office_addr or not office_lat:
        origin_label = f"집({home_addr})"
        origin_lat = home_lat
        origin_lng = home_lng

    # Step 5: Create 이동 schedules between consecutive stops
    prev_lat = origin_lat
    prev_lng = origin_lng
    prev_name = origin_label

    for i, stop in enumerate(stops):
        sname = stop.get('name','')
        sloc = stop.get('location','') or sname
        stime = stop.get('time','12:00')
        loc_lat, loc_lng = _geocode_location(sloc)
        if not loc_lat:
            loc_lat = prev_lat or home_lat
            loc_lng = prev_lng or home_lng

        if prev_lat and loc_lat:
            plan = plan_segment(prev_name, prev_lat, prev_lng, sname, loc_lat, loc_lng, stime,
                              home_town=user.town or '', home_village=user.village or '',
                              naver_id=naver_id, naver_secret=naver_secret, odsay_key=odsay_key, google_key=google_key)
            plan.update({"from_lat":prev_lat,"from_lng":prev_lng,"to_lat":loc_lat,"to_lng":loc_lng})
            _compact = format_memo_compact(plan)
            _narrative = format_memo_narrative(plan, origin_name=prev_name, dest_name=sname or sloc)
            plan["compact"] = _compact
            plan["narrative"] = _narrative
            arr_dt = datetime.strptime(f"{event_date_str} {stime}", "%Y-%m-%d %H:%M")
            dep_dt = datetime.strptime(f"{event_date_str} {plan['departure']}", "%Y-%m-%d %H:%M")
            move_title = f"{sname} 이동"
            plan_json = _json.dumps(plan, ensure_ascii=False)
            mov = TongBotSchedule(user_id=uid, title=move_title, description=_narrative,
                content=plan_json, event_date=arr_dt, departure_time=dep_dt, location=sloc,
                memo=_narrative,
                departure_location=prev_name, return_location=sloc)
            db.session.add(mov)
            db.session.flush()
            entries.append({"id":mov.id,"title":move_title,"date":event_date_str,
                "time":stime,"departure_time":plan['departure'],"arrival":stime,"total_min":plan['total_min'],
                "memo":_narrative,"type":"move"})

        prev_lat = loc_lat
        prev_lng = loc_lng
        prev_name = sname

    # Step 6: 귀가
    if home_lat:
        ret_time = "20:00"
        if last_stop.get('time'):
            ret_min = _hm_to_min(last_stop['time']) + 120
            if ret_min < 24*60:
                ret_time = f"{ret_min//60:02d}:{ret_min%60:02d}"
        plan_home = plan_segment(prev_name, prev_lat, prev_lng, f"집({home_addr})", home_lat, home_lng, ret_time,
                               home_town=user.town or '', home_village=user.village or '',
                               naver_id=naver_id, naver_secret=naver_secret, odsay_key=odsay_key, google_key=google_key)
        plan_home.update({"from_lat":prev_lat,"from_lng":prev_lng,"to_lat":home_lat,"to_lng":home_lng})
        _compact_home = format_memo_compact(plan_home)
        _narrative_home = format_memo_narrative(plan_home, origin_name=prev_name, dest_name=f"집({home_addr})")
        plan_home["compact"] = _compact_home
        plan_home["narrative"] = _narrative_home
        memo_home = f"🏠 귀가\n{_narrative_home}"
        dep_dt = datetime.strptime(f"{event_date_str} {plan_home['departure']}", "%Y-%m-%d %H:%M")
        # 외출일에 고정: 자정을 넘어 다음 날로 밀리지 않도록 클램프
        _ed = datetime.strptime(event_date_str, '%Y-%m-%d')
        if dep_dt.date() != _ed.date():
            dep_dt = datetime(_ed.year, _ed.month, _ed.day, 23, 59)
        plan_json = _json.dumps(plan_home, ensure_ascii=False)
        sh = TongBotSchedule(user_id=uid, title="집으로 이동", description=memo_home,
            content=plan_json, event_date=dep_dt, location=home_addr,
            memo=memo_home,
            departure_location=prev_name, return_location=home_addr)
        db.session.add(sh)
        db.session.flush()
        entries.append({"id":sh.id,"title":"집으로 이동","date":event_date_str,
            "time":plan_home['departure'],"arrival":plan_home['arrival'],
            "total_min":plan_home['total_min'],"memo":memo_home,"type":"return"})

    db.session.commit()

    return jsonify({"status":"success","entries":entries,"date":event_date_str,
        "parsed_stops":stops,"origin":origin_label,"need_home_start":need_home_start})

def _moderate_chat(room_id):
    bot = _get_bot(session.get('user_id'))
    msgs = ChatMessage.query.filter_by(room_id=room_id, is_bot=False).order_by(ChatMessage.created_at.desc()).limit(10).all()
    if not msgs: return
    recent = ' | '.join([f"{m.username}:{m.message[:30]}" for m in msgs])
    try:
        from config import Config
        import requests
        key = getattr(Config, 'MOTIF_API_KEY', '')
        if not key: return
        prompt = f"""당신은 채팅 중재자입니다. 다음 대화를 보고 분위기를 판단하세요.
긍정적이면 칭찬, 부정적이면 부드럽게 조율하는 한 문장을 쓰세요.
대화: {recent}"""
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": f"Bearer {key}"}, json={"model":"gemini-flash-lite-latest","messages":[{"role":"user","content":prompt}],"max_tokens":100}, timeout=15)
        if r.status_code == 200:
            reply = r.json()["choices"][0]["message"]["content"]
            db.session.add(ChatMessage(room_id=room_id, user_id=None, username=bot.bot_name, message=f"💬 {reply}", is_bot=True))
            db.session.commit()
    except: pass

@tongbot_bp.route('/api/chat/invite/<int:room_id>', methods=['POST'])
def chat_invite(room_id):
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인"}),401
    import json
    room = ChatRoom.query.get_or_404(room_id)
    pids = json.loads(room.participants or '[]')
    if uid not in pids: return jsonify({"error":"권한없음"}),403
    friend_id = request.json.get('friend_id')
    if not friend_id or friend_id in pids: return jsonify({"error":"불가"})
    pids.append(int(friend_id))
    room.participants = json.dumps(pids)
    db.session.commit()
    return jsonify({"ok":True})

@tongbot_bp.route('/api/chat/warn/<int:room_id>', methods=['POST'])
def chat_warn(room_id):
    room = ChatRoom.query.get_or_404(room_id)
    bot = _get_bot(room.creator_id)
    db.session.add(ChatMessage(room_id=room_id, user_id=None, username='⏰',
        message=f"⚠️ 채팅방이 10분 후에 종료됩니다. 중요한 내용은 미리 저장해 주세요!", is_bot=True))
    db.session.commit()
    return jsonify({"ok":True})

@tongbot_bp.route('/api/chat/close/<int:room_id>', methods=['POST'])
def chat_close(room_id):
    room = ChatRoom.query.get_or_404(room_id)
    room.is_active = False
    bot = _get_bot(room.creator_id)
    db.session.add(ChatMessage(room_id=room_id, user_id=None, username='⏰',
        message=f"🛑 2시간이 지나 채팅방이 종료되었습니다. 다음에 또 만나요! 💕", is_bot=True))
    db.session.commit()
    return jsonify({"ok":True})

@tongbot_bp.route('/api/bot/route/<int:schedule_id>')
def bot_route_detail(schedule_id):
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    s = TongBotSchedule.query.get_or_404(schedule_id)
    if s.user_id != uid: return jsonify({"error":"권한 없음"}), 403
    route_data = None
    if s.content:
        try: route_data = json.loads(s.content)
        except: route_data = None
    evt = s.event_date.strftime("%Y-%m-%d %H:%M") if s.event_date else ""
    schedule_info = {"id":s.id,"title":s.title,"event_date":evt,
        "location":s.location,"departure_location":s.departure_location,
        "return_location":s.return_location,"memo":s.memo,"description":s.description}
    # 기차/도보 구간에 실제 시각표·도보 정보 부여 (상세보기를 유용하게)
    train_times = {}
    walk_stops = {}
    bus_stops = {}
    if route_data and isinstance(route_data.get("steps"), list):
        try:
            from services.directions import next_trains_for_station, bus_stop_timetable
            odsay_key = os.getenv('ODSAY_API_KEY', current_app.config.get('ODSAY_API_KEY', ''))
            steps = route_data["steps"]
            now = datetime.now()
            prev_walk_end = now.hour * 60 + now.minute
            for i, step in enumerate(steps):
                mode = step.get("mode", "")
                if '도보' in mode:
                    wdur = step.get("time_min") or 0
                    walk_stops[i] = {"from": step.get("from") or "", "to": step.get("to") or "",
                                     "time_min": wdur, "after_min": prev_walk_end}
                    prev_walk_end += wdur
                elif '지하철' in mode or '전철' in mode or '기차' in mode or '열차' in mode:
                    board = step.get("from") or ""
                    # 상행(서울/용산 방면) 탑승이라 가정, 도보 종착 시각 이후 기차 3대
                    trains = next_trains_for_station(board, prev_walk_end, "up", odsay_key)
                    train_times[i] = {"station": board, "to": step.get("to") or "",
                                      "after_walk_min": prev_walk_end, "trains": trains or []}
                elif '버스' in mode or 'BUS' in mode:
                    stop = step.get("from") or ""
                    dest = step.get("to") or ""
                    if stop:
                        info = bus_stop_timetable(stop, dest)
                        if info:
                            bus_stops[i] = {"stop": stop, "to": dest,
                                            "after_walk_min": prev_walk_end, "info": info}
        except Exception:
            pass
    return jsonify({"schedule":schedule_info, "route":route_data,
                    "train_times":train_times, "walk_stops":walk_stops, "bus_stops":bus_stops})

@tongbot_bp.route('/api/bot/route/<int:schedule_id>/refresh', methods=['POST'])
def bot_route_refresh(schedule_id):
    """저장된 경로를 최신 엔진(버스 시간표·정류장)으로 다시 계산해 갱신한다."""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인 필요"}), 401
    s = TongBotSchedule.query.get_or_404(schedule_id)
    if s.user_id != uid:
        return jsonify({"error": "권한 없음"}), 403
    try:
        content = json.loads(s.content or '{}') or {}
    except Exception:
        content = {}

    flat, flng = content.get('from_lat'), content.get('from_lng')
    tlat, tlng = content.get('to_lat'), content.get('to_lng')
    from_name = s.departure_location or '출발지'
    to_name = s.location or '도착지'

    if not (flat and flng and tlat and tlng):
        try:
            from config import Config
            from services.transit import geocode_address
            for nm, is_from in ((from_name, True), (to_name, False)):
                g = geocode_address(nm, Config.KAKAO_REST_API_KEY,
                                    Config.NAVER_SEARCH_CLIENT_ID or Config.NAVER_CLIENT_ID,
                                    Config.NAVER_SEARCH_CLIENT_SECRET or Config.NAVER_CLIENT_SECRET)
                if g and g.get('lat'):
                    if is_from:
                        flat, flng = g['lat'], g['lng']
                    else:
                        tlat, tlng = g['lat'], g['lng']
        except Exception:
            pass
    if not (flat and flng and tlat and tlng):
        return jsonify({"error": "좌표를 찾지 못했습니다."}), 400

    arrival = '09:00'
    if s.end_date:
        arrival = s.end_date.strftime('%H:%M')
    elif content.get('arrival'):
        arrival = str(content['arrival'])[:5]
    date = s.event_date.strftime('%Y%m%d') if s.event_date else None

    from services.directions import plan_segment, format_memo_compact, format_memo_narrative
    plan = plan_segment(from_name, flat, flng, to_name, tlat, tlng, arrival,
                        naver_id=os.getenv('NAVER_CLIENT_ID'),
                        naver_secret=os.getenv('NAVER_CLIENT_SECRET'),
                        odsay_key=os.getenv('ODSAY_API_KEY'), date=date)
    if not plan or not plan.get('steps'):
        return jsonify({"error": "경로를 찾지 못했습니다."}), 404
    plan.update({'from_lat': flat, 'from_lng': flng, 'to_lat': tlat, 'to_lng': tlng})
    try:
        plan['compact'] = format_memo_compact(plan)
        plan['narrative'] = format_memo_narrative(plan, origin_name=from_name, dest_name=to_name)
    except Exception:
        pass
    s.content = json.dumps(plan, ensure_ascii=False)
    if s.kind in ('route', 'base', None):
        s.kind = 'custom_route'
    db.session.commit()
    return jsonify({"success": True, "route": plan})


@tongbot_bp.route('/api/bot/route/<int:schedule_id>/save', methods=['POST'])
def bot_route_save(schedule_id):
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    s = TongBotSchedule.query.get_or_404(schedule_id)
    if s.user_id != uid: return jsonify({"error":"권한 없음"}), 403
    data = request.get_json() or {}
    steps = data.get('steps',[])
    route_data = {"steps":steps,"total_min":data.get('total_min',0),"distance_km":data.get('distance_km',0),
                  "departure":data.get('departure',''),"arrival":data.get('arrival','')}
    if data.get('narrative'): route_data["narrative"] = data['narrative']
    if data.get('compact'): route_data["compact"] = data['compact']
    if data.get('from_lat') is not None: route_data["from_lat"] = data['from_lat']
    if data.get('from_lng') is not None: route_data["from_lng"] = data['from_lng']
    if data.get('to_lat') is not None: route_data["to_lat"] = data['to_lat']
    if data.get('to_lng') is not None: route_data["to_lng"] = data['to_lng']
    if data.get('estimate'): route_data["estimate"] = True
    s.content = json.dumps(route_data, ensure_ascii=False)
    if data.get('title'): s.title = data['title']
    if data.get('departure_location'): s.departure_location = data['departure_location']
    if data.get('return_location'):
        s.return_location = data['return_location']
        # 이동/귀가 일정은 목적지 필드도 함께 맞춰야 상세·지도 링크가 일치한다
        if (s.kind in ('route', 'custom_route')
                or ('이동' in (s.title or '')) or ('귀가' in (s.title or ''))):
            s.location = data['return_location']
    if data.get('narrative'):
        s.description = data['narrative']
        s.memo = data['narrative']
    # 출발 고정 / 도착 자동 조정: 경로 일정의 출발·도착 시각을 함께 갱신
    if s.event_date and (data.get('departure') or data.get('arrival')):
        def _hm_to_dt(hm, base):
            try:
                hh, mm = [int(x) for x in str(hm).split(':')[:2]]
                if not (0 <= hh < 24 and 0 <= mm < 60):
                    return None
                return datetime(base.year, base.month, base.day, hh, mm)
            except Exception:
                return None
        dep_dt = _hm_to_dt(data.get('departure'), s.event_date)
        if dep_dt is not None:
            s.event_date = dep_dt
        arr_dt = _hm_to_dt(data.get('arrival'), s.event_date)
        if arr_dt is not None:
            if dep_dt is not None and arr_dt <= dep_dt:
                arr_dt = arr_dt + timedelta(days=1)
            s.end_date = arr_dt
    # 사용자가 수정한 경로는 자동 재계산에서 보호
    if s.kind in ('route', 'base', None):
        s.kind = 'custom_route'
    s.route_dirty = False
    db.session.commit()
    return jsonify({"success":True,"route":route_data})


@tongbot_bp.route('/api/bot/route/<int:schedule_id>/reset', methods=['POST'])
def bot_route_reset(schedule_id):
    """수정 경로를 삭제하고 해당 일자의 자동 경로를 다시 생성한다."""
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    s = TongBotSchedule.query.get_or_404(schedule_id)
    if s.user_id != uid: return jsonify({"error":"권한 없음"}), 403
    if s.kind != 'custom_route':
        return jsonify({"success": True, "reset": False, "message": "수정 경로가 아닙니다."})
    evt_date = s.event_date
    db.session.delete(s)
    db.session.commit()
    try:
        from services.route_recalc import _ensure_day_routes
        _ensure_day_routes(uid, evt_date)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "자동 경로 재생성 실패", "detail": str(e)[:120]}), 500
    return jsonify({"success": True, "reset": True})


def _line_map_norm(value):
    s = re.sub(r'\s+', '', value or '')
    s = re.sub(r'(버스정류장|정류장|정류소|역)$', '', s)
    return s


def _line_map_cache_key(mode, line, fname, tname):
    raw = f'{mode}|{_line_map_norm(line)}|{_line_map_norm(fname)}|{_line_map_norm(tname)}'
    return 'line_map:' + hashlib.sha1(raw.encode('utf-8')).hexdigest()


def _line_map_cache_get(mode, line, fname, tname):
    from models import PublicDataCache
    key = _line_map_cache_key(mode, line, fname, tname)
    row = PublicDataCache.query.filter_by(key=key).first()
    if not row:
        return None
    try:
        if row.fetched_at and (datetime.now() - row.fetched_at).days > 30:
            return None
        payload = json.loads(row.payload or 'null')
        # 전체 목록을 못 가져온 fallback은 1시간만 유효 (한도 회복 후 다시 조회)
        if isinstance(payload, dict) and payload.get('source') == 'fallback' and row.fetched_at:
            if (datetime.now() - row.fetched_at).total_seconds() > 3600:
                return None
        return payload
    except Exception:
        return None


def _line_map_cache_set(mode, line, fname, tname, payload):
    from models import PublicDataCache
    key = _line_map_cache_key(mode, line, fname, tname)
    row = PublicDataCache.query.filter_by(key=key).first()
    text = json.dumps(payload, ensure_ascii=False)
    if row:
        row.payload = text
        row.fetched_at = datetime.now()
    else:
        db.session.add(PublicDataCache(key=key, payload=text, fetched_at=datetime.now()))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()


def _odsay_subway_station_id(name):
    """역명 → ODsay 지하철역 ID (type=1). 실패 시 None."""
    name = (name or '').strip().rstrip('역').strip()
    if not name:
        return None
    try:
        from services.directions import ODSAY_STATION_IDS
        sid = ODSAY_STATION_IDS.get(name)
        if sid:
            return sid
    except Exception:
        pass
    try:
        from services import route_guard as rg
        if not rg.can_call('ODSAY') or not rg.is_available('ODSAY'):
            return None
        rg.incr_usage('ODSAY')
        d = requests.get('https://api.odsay.com/v1/api/searchStation',
                         params={'apiKey': os.getenv('ODSAY_API_KEY', ''), 'stationName': name,
                                 'lang': 0, 'output': 'json'}, timeout=8).json()
    except Exception:
        return None
    if d.get('error'):
        try:
            from services import route_guard as rg
            rg.mark_health('ODSAY', False, str(d.get('error'))[:100])
        except Exception:
            pass
        return None
    rows = (d.get('result') or {}).get('station') or []
    if isinstance(rows, dict):
        rows = [rows]
    exact, any_subway = None, None
    for row in rows:
        try:
            if str(row.get('CID')) != '1000' or int(row.get('type') or 0) != 1:
                continue
        except Exception:
            continue
        nm = (row.get('stationName') or '').replace('역', '').strip()
        if nm == name:
            exact = row
            break
        if any_subway is None:
            any_subway = row
    row = exact or any_subway
    try:
        return int(row.get('stationID')) if row else None
    except Exception:
        return None


def _subway_line_map(fname, tname, line, time_min, detail=''):
    sid = _odsay_subway_station_id(fname)
    eid = _odsay_subway_station_id(tname)
    if sid and eid and sid != eid:
        try:
            from services import route_guard as rg
            if rg.can_call('ODSAY') and rg.is_available('ODSAY'):
                rg.incr_usage('ODSAY')
                d = requests.get('https://api.odsay.com/v1/api/subwayPath',
                                 params={'apiKey': os.getenv('ODSAY_API_KEY', ''), 'CID': 1000,
                                         'SID': sid, 'EID': eid, 'Sopt': 1, 'lang': 0, 'output': 'json'},
                                 timeout=10).json()
                if d.get('error'):
                    rg.mark_health('ODSAY', False, str(d.get('error'))[:100])
                if not d.get('error'):
                    res = d.get('result') or {}
                    rows = ((res.get('stationSet') or {}).get('stations') or [])
                    if isinstance(rows, dict):
                        rows = [rows]
                    stops = []
                    if rows:
                        first = (rows[0].get('startName') or fname).strip()
                        stops.append({'name': first, 'time_min': 0})
                        for row in rows:
                            end = (row.get('endName') or '').strip()
                            if not end:
                                continue
                            try:
                                t = int(float(row.get('travelTime') or 0))
                            except Exception:
                                t = 0
                            stops.append({'name': end, 'time_min': max(0, t)})
                    if len(stops) >= 2:
                        drive = ((res.get('driveInfoSet') or {}).get('driveInfo') or [])
                        lane = ''
                        if drive:
                            lane = (drive[0].get('laneName') or '').strip()
                        return {
                            'mode': 'subway',
                            'line': lane or line or '지하철',
                            'from': stops[0]['name'],
                            'to': stops[-1]['name'],
                            'stops': stops,
                            'time_min': int(res.get('globalTravelTime') or (stops[-1]['time_min'] or time_min or 0)),
                            'station_count': int(res.get('globalStationCount') or max(0, len(stops) - 1)),
                            'source': 'odsay',
                            'note': '',
                        }
        except Exception:
            pass
    m = re.search(r'(\d+)\s*정거장', detail or '')
    count = int(m.group(1)) if m else None
    return {
        'mode': 'subway',
        'line': line or '지하철',
        'from': fname,
        'to': tname,
        'stops': [{'name': fname, 'time_min': 0}, {'name': tname, 'time_min': int(time_min or 0)}],
        'time_min': int(time_min or 0),
        'station_count': count,
        'source': 'fallback',
        'note': '정류장 전체 목록을 불러오지 못해 현재 구간만 표시합니다.',
    }


def _bus_line_map(fname, tname, line, time_min, detail=''):
    # 1) 양평군 버스 시간표(무료) 우선
    try:
        from services import yangpyeong_bus as yb
        routes = yb.find_routes(fname, tname, limit=10)
        for row in routes:
            stops = yb._stops(row)
            keys = [yb._norm(x) for x in stops]
            f, t = yb._norm(fname), yb._norm(tname)
            fi = next((i for i, x in enumerate(keys) if x and x == f), -1)
            ti = next((i for i, x in enumerate(keys) if x and x == t), -1)
            if fi >= 0 and ti > fi:
                seg = stops[fi:ti + 1]
                ratio = max(0, len(seg) - 1) / max(1, len(stops) - 1)
                bus_no = (row.get('노선번호') or '').strip('[] ')
                return {
                    'mode': 'bus',
                    'line': bus_no or line or '버스',
                    'from': seg[0],
                    'to': seg[-1],
                    'stops': [
                        {'name': nm, 'time_min': int(round((time_min or 0) * ratio * (i / max(1, len(seg) - 1))))}
                        for i, nm in enumerate(seg)
                    ],
                    'time_min': int(round((time_min or 0) * ratio)) or int(time_min or 0),
                    'station_count': max(0, len(seg) - 1),
                    'source': 'yp_bus',
                    'note': '양평군 버스 시간표 기준 정류장 목록입니다.',
                }
    except Exception:
        pass

    # 2) ODsay 버스 노선 상세 (한도 내)
    try:
        from services import route_guard as rg
        bus_no = re.sub(r'번$', '', (line or '')).strip()
        if bus_no and rg.can_call('ODSAY') and rg.is_available('ODSAY'):
            rg.incr_usage('ODSAY')
            d = requests.get('https://api.odsay.com/v1/api/searchBusLane',
                             params={'apiKey': os.getenv('ODSAY_API_KEY', ''), 'busNo': bus_no,
                                     'CID': 1000, 'displayCnt': 5, 'lang': 0, 'output': 'json'},
                             timeout=8).json()
            if d.get('error'):
                rg.mark_health('ODSAY', False, str(d.get('error'))[:100])
            lanes = (d.get('result') or {}).get('lane') or []
            if isinstance(lanes, dict):
                lanes = [lanes]
            lane = next((x for x in lanes if str(x.get('busNo')).replace('번', '') == bus_no), lanes[0] if lanes else None)
            if lane and lane.get('busID') and rg.can_call('ODSAY') and rg.is_available('ODSAY'):
                rg.incr_usage('ODSAY')
                bd = requests.get('https://api.odsay.com/v1/api/busLaneDetail',
                                  params={'apiKey': os.getenv('ODSAY_API_KEY', ''), 'busID': lane['busID'],
                                          'lang': 0, 'output': 'json'}, timeout=10).json()
                if bd.get('error'):
                    rg.mark_health('ODSAY', False, str(bd.get('error'))[:100])
                if not bd.get('error'):
                    rows = (bd.get('result') or {}).get('station') or []
                    if isinstance(rows, dict):
                        rows = [rows]
                    names = [(r.get('stationName') or '').strip() for r in rows]
                    keys = [re.sub(r'\s+', '', n) for n in names]
                    f = re.sub(r'\s+', '', fname or '')
                    t = re.sub(r'\s+', '', tname or '')
                    def _find(q):
                        exact = next((i for i, k in enumerate(keys) if k == q), -1)
                        if exact >= 0:
                            return exact
                        return next((i for i, k in enumerate(keys) if q and (q in k or k in q)), -1)
                    fi, ti = _find(f), _find(t)
                    if fi >= 0 and ti > fi:
                        seg = rows[fi:ti + 1]
                        dist = []
                        for r in seg:
                            try:
                                dist.append(float(r.get('stationDistance') or 0))
                            except Exception:
                                dist.append(0.0)
                        total_dist = sum(dist[1:]) or 1.0
                        cum = [0.0]
                        for x in dist[1:]:
                            cum.append(cum[-1] + x)
                        stops = []
                        for i, r in enumerate(seg):
                            stops.append({
                                'name': (r.get('stationName') or '').strip(),
                                'time_min': int(round((time_min or 0) * cum[i] / total_dist)),
                                'lat': float(r.get('y')) if r.get('y') is not None else None,
                                'lng': float(r.get('x')) if r.get('x') is not None else None,
                            })
                        return {
                            'mode': 'bus',
                            'line': (lane.get('busNo') or bus_no),
                            'from': stops[0]['name'],
                            'to': stops[-1]['name'],
                            'stops': stops,
                            'time_min': int(time_min or 0),
                            'station_count': max(0, len(stops) - 1),
                            'source': 'odsay_bus',
                            'note': '',
                        }
    except Exception:
        pass

    m = re.search(r'(\d+)\s*(?:개\s*)?(?:정류장|정거장)', detail or '')
    count = int(m.group(1)) if m else None
    return {
        'mode': 'bus',
        'line': line or '버스',
        'from': fname,
        'to': tname,
        'stops': [{'name': fname, 'time_min': 0}, {'name': tname, 'time_min': int(time_min or 0)}],
        'time_min': int(time_min or 0),
        'station_count': count,
        'source': 'fallback',
        'note': '정류장 전체 목록을 불러오지 못해 현재 구간만 표시합니다.',
    }


@tongbot_bp.route('/api/bot/route/line-map', methods=['POST'])
def bot_route_line_map():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    d = request.get_json(silent=True) or {}
    mode = (d.get('mode') or '').strip().lower()
    if mode not in ('subway', 'bus'):
        return jsonify({'error': '지하철 또는 버스만 지원합니다.'}), 400
    fname = (d.get('from_name') or '').strip()
    tname = (d.get('to_name') or '').strip()
    if not fname or not tname:
        return jsonify({'error': '출발/도착 정류장이 필요합니다.'}), 400
    line = (d.get('line') or '').strip()
    detail = (d.get('detail') or '').strip()
    try:
        time_min = int(float(d.get('time_min') or 0))
    except Exception:
        time_min = 0

    cached = _line_map_cache_get(mode, line, fname, tname)
    if cached:
        cached['cached'] = True
        return jsonify(cached)

    data = (_subway_line_map(fname, tname, line, time_min, detail)
            if mode == 'subway' else _bus_line_map(fname, tname, line, time_min, detail))
    if data.get('source') != 'fallback':
        _line_map_cache_set(mode, line, fname, tname, data)
    return jsonify(data)


@tongbot_bp.route('/api/bot/place/search')
def bot_place_search():
    """장소 후보 검색 (네이버 지역검색 → 지오코딩 fallback). q가 없으면 최근 장소."""
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    q = (request.args.get('q') or '').strip()
    lat = request.args.get('lat', type=float)
    lng = request.args.get('lng', type=float)

    if not q:
        rows = TongBotSchedule.query.filter(
            TongBotSchedule.user_id == uid,
            TongBotSchedule.location.isnot(None),
            TongBotSchedule.location != '',
        ).order_by(TongBotSchedule.event_date.desc()).limit(60).all()
        seen, items = set(), []
        for r in rows:
            name = (r.location or '').strip()
            if not name or name in seen:
                continue
            seen.add(name)
            items.append({'name': name, 'address': '', 'lat': None, 'lng': None, 'category': 'recent'})
            if len(items) >= 8:
                break
        return jsonify({'items': items, 'source': 'recent'})

    items = []
    naver_id = (current_app.config.get('NAVER_SEARCH_CLIENT_ID') or
                current_app.config.get('NAVER_CLIENT_ID') or os.getenv('NAVER_SEARCH_CLIENT_ID') or
                os.getenv('NAVER_CLIENT_ID') or '')
    naver_secret = (current_app.config.get('NAVER_SEARCH_CLIENT_SECRET') or
                    current_app.config.get('NAVER_CLIENT_SECRET') or os.getenv('NAVER_SEARCH_CLIENT_SECRET') or
                    os.getenv('NAVER_CLIENT_SECRET') or '')
    if naver_id and naver_secret:
        try:
            params = {'query': q, 'display': 10}
            if lat and lng:
                params['x'] = str(lng)
                params['y'] = str(lat)
            resp = requests.get(
                'https://openapi.naver.com/v1/search/local.json',
                headers={'X-Naver-Client-Id': naver_id, 'X-Naver-Client-Secret': naver_secret},
                params=params, timeout=8,
            )
            if resp.status_code == 200:
                for it in (resp.json().get('items') or []):
                    try:
                        mx = int(it.get('mapx') or 0) / 1e7
                        my = int(it.get('mapy') or 0) / 1e7
                    except Exception:
                        mx = my = None
                    items.append({
                        'name': (it.get('title') or '').replace('<b>', '').replace('</b>', ''),
                        'address': it.get('roadAddress') or it.get('address') or '',
                        'lat': my, 'lng': mx,
                        'category': it.get('category') or '',
                    })
        except Exception:
            pass

    if not items:
        try:
            from services.transit import geocode_address
            geo = geocode_address(
                q,
                current_app.config.get('KAKAO_REST_API_KEY') or os.getenv('KAKAO_REST_API_KEY', ''),
                naver_id, naver_secret,
            )
            if geo and geo.get('lat'):
                items.append({
                    'name': geo.get('address') or q,
                    'address': geo.get('address') or '',
                    'lat': geo.get('lat'), 'lng': geo.get('lng'),
                    'category': 'geocode',
                })
        except Exception:
            pass

    seen, out = set(), []
    for it in items:
        key = (it.get('name') or '', it.get('address') or '')
        if not it.get('name') or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return jsonify({'items': out[:10], 'source': 'search'})



@tongbot_bp.route('/api/bot/route/<int:schedule_id>/share', methods=['POST'])
def bot_route_share(schedule_id):
    uid = session.get('user_id')
    if not uid: return jsonify({"error":"로그인 필요"}), 401
    s = TongBotSchedule.query.get_or_404(schedule_id)
    if s.user_id != uid: return jsonify({"error":"권한 없음"}), 403
    if not s.content: return jsonify({"error":"경로 데이터 없음"})
    try: route_data = json.loads(s.content)
    except: return jsonify({"error":"경로 파싱 실패"})
    sr = SharedRoute(from_name=s.departure_location or '', to_name=s.return_location or s.location or '',
                     from_lat=0, from_lng=0, to_lat=0, to_lng=0,
                     steps=s.content, total_min=route_data.get('total_min'), distance_km=route_data.get('distance_km'),
                     creator_id=uid, source_schedule_id=schedule_id)
    db.session.add(sr)
    db.session.commit()
    return jsonify({"success":True,"shared_id":sr.id})

@tongbot_bp.route('/api/bot/route/shared')
def bot_route_shared_list():
    kw = request.args.get('q','').strip()
    q = SharedRoute.query
    if kw:
        q = q.filter(or_(SharedRoute.from_name.ilike(f'%{kw}%'), SharedRoute.to_name.ilike(f'%{kw}%')))
    routes = q.order_by(SharedRoute.updated_at.desc()).limit(50).all()
    return jsonify({"routes":[{
        "id":r.id,"from_name":r.from_name,"to_name":r.to_name,
        "total_min":r.total_min,"distance_km":r.distance_km,
        "creator_id":r.creator_id
    } for r in routes]})

@tongbot_bp.route('/api/route/usage')
def route_usage():
    if not session.get('user_id'):
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from services import route_guard as rg
    from models import ProviderHealth
    health = [{
        'provider': h.provider, 'ok': h.ok_count or 0, 'fail': h.fail_count or 0,
        'last_error': h.last_error or '',
    } for h in ProviderHealth.query.all()]
    return jsonify({'usage': rg.usage_summary(), 'health': health})

@tongbot_bp.route('/api/transit/subway')
def transit_subway():
    if not session.get('user_id'):
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from services.seoul_subway import arrivals
    st = (request.args.get('station') or '').strip()
    lines = (request.args.get('lines') or '').strip()
    sub = set(lines.split(',')) if lines else None
    return jsonify({'items': arrivals(st, limit=5, subway_ids=sub)})


@tongbot_bp.route('/api/transit/train')
def transit_train():
    if not session.get('user_id'):
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from services.tago_train import search_trains
    f = (request.args.get('from') or '').strip()
    t = (request.args.get('to') or '').strip()
    d = (request.args.get('date') or '').strip() or None
    return jsonify({'items': search_trains(f, t, d)})

# ---------------------------------------------------------------- 구간별 경로 설계
def _hm_min(t):
    try:
        h, m = str(t).split(':')[:2]
        return int(h) * 60 + int(m)
    except Exception:
        return None


def _leg_meta(steps):
    transfers = 0
    walk = 0
    for st in steps or []:
        m = st.get('mode') or ''
        if ('버스' in m) or ('지하철' in m) or ('전철' in m) or ('열차' in m):
            transfers += 1
        if '도보' in m:
            try:
                walk += int(st.get('time_min') or 0)
            except Exception:
                pass
    return {'transfers': max(0, transfers - 1), 'walk_min': walk}


@tongbot_bp.route('/api/bot/route/segment-options', methods=['POST'])
def route_segment_options():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    d = request.get_json(silent=True) or {}
    try:
        flat = float(d.get('from_lat')); flng = float(d.get('from_lng'))
        tlat = float(d.get('to_lat')); tlng = float(d.get('to_lng'))
    except Exception:
        return jsonify({"error": "좌표가 필요합니다."}), 400
    fname = (d.get('from_name') or '').strip() or '출발지'
    tname = (d.get('to_name') or '').strip() or '도착지'
    arr = (d.get('arrival') or '').strip()
    if ':' not in arr:
        from datetime import datetime as _dt
        arr = _dt.now().strftime('%H:%M')
    try:
        ah, am = [int(x) for x in arr.split(':')[:2]]
        arrival_min = ah * 60 + am
    except Exception:
        arrival_min = 9 * 60
    date = (d.get('date') or '').strip() or None

    from services.directions import plan_segment, haversine_km
    from services import yangpyeong_bus as yb
    from services import seoul_transit as st
    from services import train_route as tr

    from services.directions import haversine_km as _hkm
    km = haversine_km(flat, flng, tlat, tlng)
    pref = _load_pref(uid)
    items = []

    def _ride_hint(plan):
        for st in (plan.get('steps') or []):
            if '버스' in (st.get('mode') or '') and (st.get('bus_no') or st.get('from')):
                no = str(st.get('bus_no') or '').replace('번', '')
                eta = st.get('eta_min')
                if eta is not None:
                    etc = f"({eta}분 후)"
                elif st.get('departure'):
                    etc = f"({st['departure']} 출발)"
                else:
                    etc = ''
                return f"{no + '번' if no else ''}{etc} {st.get('from') or ''}→{st.get('to') or ''}"
            if ('지하철' in (st.get('mode') or '') or '전철' in (st.get('mode') or '')) and st.get('subway_name'):
                return f"{st['subway_name']} {st.get('from') or ''}→{st.get('to') or ''}"
        return ''

    def add(source, label, plan):
        if not plan or not plan.get('steps'):
            return
        try:
            from services.directions import stamp_steps
            stamp_steps(plan, arr)
        except Exception:
            pass
        # 탑승 준비: 정류장 도착 시각(마지막 도보 도착)과 여유 시간
        # 직전 '대기'를 제외한 마지막 도착 시각 (도보/버스/지하철). 없으면 출발시각.
        _last_arr = plan.get('departure') or None
        for _st in plan['steps']:
            _mode = _st.get('mode') or ''
            if ('버스' in _mode or '지하철' in _mode or '전철' in _mode) and _st.get('departure'):
                _ready = _last_arr
                _dm = _hm_min(_st['departure'])
                _pm = _hm_min(_ready) if _ready else None
                if _dm is not None and _pm is not None:
                    _slack = _dm - _pm
                    if _slack < 0:
                        _slack += 24 * 60
                    _st['ready_at'] = _ready
                    _st['slack_min'] = int(_slack)
                    _st['wait_guide'] = 10
            if _st.get('arrival') and '대기' not in _mode:
                _last_arr = _st['arrival']
        meta = _leg_meta(plan['steps'])
        items.append({
            'source': source, 'label': label,
            'total_min': plan.get('total_min') or 0,
            'steps': plan.get('steps') or [],
            'transfers': meta['transfers'], 'walk_min': meta['walk_min'],
            'distance_km': plan.get('distance_km') or round(km, 1),
            'estimated': bool(plan.get('estimated')),
            'departure': plan.get('departure') or '',
            'arrival': plan.get('arrival') or '',
            'late_min': int(plan.get('late_min') or 0),
            'pref_rank': 0, 'violations': [],
            'from_name': fname, 'to_name': tname,
            'to_lat': tlat, 'to_lng': tlng,
        })

    # 0) 자체엔진 (양평 버스 시간표 기반)
    try:
        from services import transit_graph as tg
        if tg.in_yangpyeong(flat, flng) and tg.in_yangpyeong(tlat, tlng):
            for _i, _o in enumerate(tg.plan_options(flat, flng, tlat, tlng, arrival_min,
                                                    limit=5, from_name=fname, to_name=tname)):
                _hint = _ride_hint(_o)
                _lbl = f"{_o.get('region') or ''} 버스 {_i + 1}".strip() + (f' · {_hint}' if _hint else '')
                if _o.get('late_min'):
                    _lbl += f" ({_o['late_min']}분 늦음)"
                add('yp_graph', _lbl, _o)
    except Exception:
        pass

    # 1) 공공자전거 (설정에서 사용 + 브랜드 선택 시)
    if pref.get('bike_enabled') and 0.8 <= km <= 8.0:
        try:
            from services import public_bike as pb
            bm = pb.brand_map()
            for bid in (pref.get('bike_brands') or []):
                br = bm.get(bid)
                if not br or not br.get('available'):
                    continue
                sa = pb.near(flat, flng, 0.8, 1)
                sb = pb.near(tlat, tlng, 0.8, 1)
                if not sa or not sb:
                    continue
                a, b = sa[0], sb[0]
                wa = max(1, int(round(a['distance_m'] / 1000 / 4.5 * 60)) + 1)
                wb = max(1, int(round(b['distance_m'] / 1000 / 4.5 * 60)) + 1)
                ride_km = max(0.3, _hkm(a['lat'], a['lng'], b['lat'], b['lng']) * 1.25)
                ride = max(3, int(round(ride_km / 13 * 60)) + 3)
                steps = [
                    {'mode': '🚶 도보', 'from': fname, 'to': a['name'],
                     'detail': f"대여소까지 {a['distance_m']}m", 'time_min': wa},
                    {'mode': '🚲 자전거', 'from': a['name'], 'to': b['name'],
                     'detail': f"{br['name']} {ride_km:.1f}km · 대여 {a['bikes']}대",
                     'time_min': ride, 'bike_brand': br['name'],
                     'bike_from': a['name'], 'bike_to': b['name']},
                    {'mode': '🚶 도보', 'from': b['name'], 'to': tname,
                     'detail': f"도착지까지 {b['distance_m']}m", 'time_min': wb},
                ]
                total = wa + ride + wb
                add('bike', f"공공자전거({br['name']}) {total}분 · {a['name']}→{b['name']}", {
                    'steps': steps, 'total_min': total,
                    'distance_km': round(ride_km + (a['distance_m'] + b['distance_m']) / 1000, 1),
                    'estimated': True,
                })
        except Exception:
            pass

    # 1-1) 내 자전거 (자전거도로 기반, 설정에서 사용 시)
    if pref.get('bike_enabled') and 1.0 <= km <= 40.0:
        try:
            from services import bike_graph as bg
            br = bg.route(flat, flng, tlat, tlng)
            if br:
                wa = max(1, int(round(br['access_km'] / 4.5 * 60)) + 1)
                wb = max(1, int(round(br['egress_km'] / 4.5 * 60)) + 1)
                nm = (br['names'][0] if br.get('names') else '자전거도로')
                steps = [
                    {'mode': '🚶 도보', 'from': fname, 'to': f"{nm} 진입",
                     'detail': f"자전거도로까지 {int(br['access_km'] * 1000)}m", 'time_min': wa},
                    {'mode': '🚲 자전거', 'from': f"{nm} 진입", 'to': f"{tname} 방면",
                     'detail': (f"{nm} · {br['km']}km ({br.get('highway') or '자전거도로'})"
                                + (f" · 상승 {br.get('ascent_m', 0)}m · 최대 {br.get('max_grade_pct', 0)}%"
                                   if br.get('dem') else '')),
                     'time_min': br['min']},
                    {'mode': '🚶 도보', 'from': f"{tname} 방면", 'to': tname,
                     'detail': f"도착지까지 {int(br['egress_km'] * 1000)}m", 'time_min': wb},
                ]
                _slope = f" · 상승 {br.get('ascent_m', 0)}m" if br.get('dem') else ''
                add('bike_self', f"내 자전거 {wa + br['min'] + wb}분 · {br['km']}km ({nm}){_slope}", {
                    'steps': steps, 'total_min': wa + br['min'] + wb,
                    'distance_km': br['km'], 'estimated': True,
                })
        except Exception:
            pass

    # 1-2) 시외버스 (TAGO, 터미널 간 직통)
    if km >= 15:
        try:
            from services import tago_suburb as ts
            sp = ts.plan(flat, flng, tlat, tlng, arrival_min, date=date,
                         from_name=fname, to_name=tname)
            if sp:
                add('suburb_bus', sp.pop('label'), sp)
        except Exception:
            pass

    # 1-3) 고속버스 (TAGO, 여주↔서울경부)
    if km >= 15:
        try:
            from services import tago_express as te
            ep = te.plan(flat, flng, tlat, tlng, arrival_min, date=date,
                         from_name=fname, to_name=tname)
            if ep:
                add('express_bus', ep.pop('label'), ep)
        except Exception:
            pass

    # 2) 도보
    if km <= 5:
        wmin = max(1, int(km / 4.5 * 60) + 2)
        add('walk', f'도보 {wmin}분', {
            'steps': [{'mode': '🚶 도보', 'from': fname, 'to': tname,
                       'detail': f'도보 {wmin}분 ({km:.1f}km)', 'time_min': wmin}],
            'total_min': wmin, 'distance_km': round(km, 1), 'estimated': False,
        })

    # 2) 택시 (네이버 자동차 길찾기 키가 있으면 실제 도로 기준)
    if km >= 1:
        from services.naver_route import taxi_estimate
        te = taxi_estimate(flat, flng, tlat, tlng)
        road = float(te.get('distance_km') or round(km * 1.3, 1))
        tmin = int(te.get('duration_min') or (int(road / 40 * 60) + 5))
        fare = int(te.get('fare') or round(road * 1500 + 3800, -2))
        _src_txt = '네이버 길찾기' if te.get('source') == 'naver' else '추정'
        add('taxi', f'택시 {tmin}분 · 약 {fare:,}원', {
            'steps': [{'mode': '🚕 택시', 'from': fname, 'to': tname,
                       'detail': f'택시 {tmin}분 ({road:.1f}km, 약 {fare:,}원, {_src_txt})',
                       'time_min': tmin}],
            'total_min': tmin, 'distance_km': road,
            'estimated': te.get('source') != 'naver',
        })

    # 3) 양평 버스 시간표
    try:
        yp = yb.plan(fname, tname, arrival_min, direct_km=km)
        if yp:
            add('yp_bus', '양평 버스', yp)
    except Exception:
        pass

    # 4) 서울 대중교통
    try:
        sp = st.plan(flat, flng, tlat, tlng, arrival_min)
        if sp:
            add('seoul', '서울 대중교통', sp)
    except Exception:
        pass

    # 5) 경의중앙선 + 서울 대중교통 조합 (양평↔서울)
    try:
        from services import rail_seoul as rs
        for rp in rs.plan_all(fname, flat, flng, tname, tlat, tlng, arrival_min, date=date):
            _hint = _ride_hint(rp)
            _suffix = f' · {_hint}' if _hint else ''
            if rp.get('source') == 'bus_seoul':
                add('bus_seoul', f"광역버스+서울 {rp.get('total_min')}분{_suffix}", rp)
            else:
                add('rail_seoul', f"경의중앙선+서울 {rp.get('total_min')}분{_suffix}", rp)
    except Exception:
        pass

    # 6) 열차 (장거리)
    if km >= 60:
        try:
            tp = tr.plan(fname, flat, flng, tname, tlat, tlng, arrival_min, date=date)
            if tp:
                add('train', '열차', tp)
        except Exception:
            pass

    # 6) ODsay 대중교통 후보 여러 개 (한도 내)
    try:
        from services import route_guard as rg
        from services.directions import odsay_transit_options
        if rg.can_call('ODSAY'):
            opts = odsay_transit_options(flat, flng, tlat, tlng, os.getenv('ODSAY_API_KEY'),
                                         arrival_min=arrival_min, limit=3)
            for i, o in enumerate(opts):
                o.setdefault('departure', '')
                o.setdefault('arrival', arr)
                add(f'odsay{i+1}', f'대중교통 {i+1}', o)
            if not opts:
                p = plan_segment(fname, flat, flng, tname, tlat, tlng, arr,
                                 naver_id=os.getenv('NAVER_CLIENT_ID'), naver_secret=os.getenv('NAVER_CLIENT_SECRET'),
                                 odsay_key=os.getenv('ODSAY_API_KEY'), allow_paid=True, date=date)
                if p:
                    add(p.get('source') or 'transit', '대중교통', p)
    except Exception:
        pass

    # 7) 내 실측 기록 기반
    try:
        st_ = _actual_stats(uid, flat, flng, tlat, tlng)
        if st_ and st_.get('count', 0) >= 1:
            add('actual', f"내 기록 기반 {st_['median']}분 ({st_['count']}회)", {
                'steps': [{'mode': '🧭 내 기록', 'from': fname, 'to': tname,
                           'detail': f"실측 평균 {st_['avg']}분 ({st_['count']}회, 최근 6개월)",
                           'time_min': st_['median']}],
                'total_min': st_['median'], 'distance_km': round(km, 1), 'estimated': False,
            })
    except Exception:
        pass

    # 7-0) 선형(폴리라인) 기반 버스 연결 — 정류소 목록이 없어도 실제 지나가는 노선
    try:
        from services import bus_polyline as bp
        from datetime import datetime as _dt2, timedelta as _td2, date as _date2
        _use_rt = True
        _now = _dt2.now()
        if date:
            try:
                _use_rt = _date2.fromisoformat(str(date)[:10]) == _now.date()
            except Exception:
                _use_rt = True
        # 도착 희망 시각이 이미 지났거나 너무 멀면 실시간(지금 출발) 안내는 제외
        try:
            _nowm = _now.hour * 60 + _now.minute
            if not (-10 <= (arrival_min - _nowm) <= 240):
                _use_rt = False
        except Exception:
            pass
        for _lk in (bp.options_near(flat, flng, tlat, tlng, limit=3) if _use_rt else []):
            _dep = _dt2.now()
            _arr = _dep + _td2(minutes=int(_lk['total_min']))
            _steps = [
                {'mode': '🚶 도보', 'from': fname, 'to': _lk['stop'],
                 'detail': f"{_lk['stop_distance_m']}m", 'time_min': _lk['walk_min']},
                {'mode': '🚏 대기', 'from': _lk['stop'], 'to': _lk['stop'],
                 'detail': f"{_lk['route']}번 {_lk['eta_min']}분 후", 'time_min': _lk['eta_min']},
                {'mode': '🚌 버스', 'from': _lk['stop'], 'to': tname,
                 'detail': f"{_lk['route']}번 ({_lk['km']}km)", 'time_min': _lk['ride_min'],
                 'bus_no': f"{_lk['route']}번", 'eta_min': _lk['eta_min'],
                 'slack_min': _lk['eta_min']},
            ]
            add('bus_link', f"{_lk['route']}번({_lk['eta_min']}분 후) {_lk['stop']}→{tname}", {
                'steps': _steps, 'total_min': _lk['total_min'],
                'distance_km': _lk['km'], 'estimated': True,
                'departure': _dep.strftime('%H:%M'), 'arrival': _arr.strftime('%H:%M'),
            })
    except Exception:
        pass

    # 7-1) 대중교통 후보가 전혀 없으면 거리 기반 추정이라도 제공
    _has_transit = any((it.get('source') or '').startswith('odsay')
                       or (it.get('source') in ('seoul', 'yp_bus', 'train', 'cache', 'transit',
                                                'naver', 'google', 'yp_graph', 'rail_seoul', 'bus_seoul', 'bus_link'))
                       for it in items)
    if not _has_transit and km >= 1.0:
        try:
            from services.directions import _estimate_plan
            add('estimate', '대중교통(추정)', _estimate_plan(fname, tname, km, arrival_min))
        except Exception:
            pass

    # 중복 제거 (같은 구간 구성)
    seen = set(); out = []
    for it in items:
        sig = tuple((x.get('mode'), x.get('from'), x.get('to'), x.get('time_min')) for x in it['steps'])
        if sig in seen:
            continue
        seen.add(sig); out.append(it)
    # 8) 회원 설정 반영 (도보 한도·수단 선호 순서)
    walk_max = int(pref.get('walk_max_min') or 10)
    order = list(pref.get('mode_order') or [])
    if pref.get('bike_enabled') and '자전거' not in order:
        order.append('자전거')

    def _mode_of(st):
        m = st.get('mode') or ''
        if '자전거' in m:
            return '자전거'
        if '택시' in m:
            return '택시'
        if '버스' in m:
            return '버스'
        if ('지하철' in m) or ('전철' in m):
            return '지하철'
        if ('기차' in m) or ('열차' in m) or ('KTX' in m):
            return '기차'
        if '도보' in m:
            return '도보'
        return None

    for it in out:
        modes = [_mode_of(x) for x in it['steps']]
        modes = [m for m in modes if m]
        rides = [m for m in modes if m != '도보']
        viol = []
        if int(it.get('walk_min') or 0) > walk_max:
            viol.append(f"도보 {it.get('walk_min')}분 (설정 {walk_max}분 초과)")
        first = rides[0] if rides else ('도보' if modes else '')
        pref_id = '지하철' if first == '기차' else first
        rank = order.index(pref_id) if (order and pref_id in order) else (99 if rides else 0)
        if rides and order and pref_id not in order:
            viol.append(f"선호 순서에 없는 수단: {first}")
        for m in rides[1:]:
            pid = '지하철' if m == '기차' else m
            if order and pid not in order:
                viol.append(f"포함된 수단: {m}")
                break
        it['pref_rank'] = rank
        it['violations'] = viol

    # 설정 위반 → 선호 순위 → 소요시간 순
    out.sort(key=lambda x: (len(x['violations']), x['pref_rank'], x['total_min']))
    return jsonify({'items': out, 'distance_km': round(km, 1), 'pref': pref,
                    'walk_max_min': walk_max})

# ---------------------------------------------------------------- 이동 기록 (실측)
def _actual_stats(uid, flat, flng, tlat, tlng, months=6):
    """같은 구간(약 150m 허용)의 실측 기록 통계"""
    from datetime import timedelta
    from models import RouteActual
    since = datetime.now() - timedelta(days=30 * months)
    rows = RouteActual.query.filter(
        RouteActual.user_id == uid,
        RouteActual.created_at >= since,
        RouteActual.duration_min > 0,
        RouteActual.from_lat.isnot(None),
        RouteActual.to_lat.isnot(None),
    ).all()
    def near(a, b):
        return a is not None and b is not None and abs(float(a) - float(b)) <= 0.0015
    same = [r for r in rows if near(r.from_lat, flat) and near(r.from_lng, flng)
            and near(r.to_lat, tlat) and near(r.to_lng, tlng)]
    if not same:
        return None
    ds = sorted(r.duration_min for r in same)
    med = ds[len(ds) // 2]
    return {'count': len(ds), 'median': med, 'avg': round(sum(ds) / len(ds), 1),
            'min': ds[0], 'max': ds[-1]}


@tongbot_bp.route('/api/bot/route/<int:sid>/track/start', methods=['POST'])
def route_track_start(sid):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import RouteActual
    s = TongBotSchedule.query.get_or_404(sid)
    if s.user_id != uid:
        return jsonify({"error": "권한 없음"}), 403
    d = request.get_json(silent=True) or {}
    row = RouteActual(
        user_id=uid, schedule_id=sid,
        from_name=(d.get('from_name') or s.departure_location or '')[:100],
        to_name=(d.get('to_name') or s.location or '')[:100],
        from_lat=d.get('from_lat'), from_lng=d.get('from_lng'),
        to_lat=d.get('to_lat'), to_lng=d.get('to_lng'),
        started_at=datetime.now(), points_json='[]',
    )
    db.session.add(row); db.session.commit()
    return jsonify({'status': 'ok', 'id': row.id})


@tongbot_bp.route('/api/bot/route/track/<int:rid>/append', methods=['POST'])
def route_track_append(rid):
    uid = session.get('user_id')
    from models import RouteActual
    row = RouteActual.query.get_or_404(rid)
    if row.user_id != uid:
        return jsonify({"error": "권한 없음"}), 403
    d = request.get_json(silent=True) or {}
    try:
        pts = json.loads(row.points_json or '[]')
    except Exception:
        pts = []
    for p in (d.get('points') or []):
        if len(pts) >= 2000:
            break
        try:
            pts.append([float(p.get('lat')), float(p.get('lng')), int(p.get('ts') or 0)])
        except Exception:
            continue
    row.points_json = json.dumps(pts, ensure_ascii=False)
    db.session.commit()
    return jsonify({'status': 'ok', 'count': len(pts)})


@tongbot_bp.route('/api/bot/route/track/<int:rid>/stop', methods=['POST'])
def route_track_stop(rid):
    uid = session.get('user_id')
    from models import RouteActual
    row = RouteActual.query.get_or_404(rid)
    if row.user_id != uid:
        return jsonify({"error": "권한 없음"}), 403
    from services.directions import haversine_km
    try:
        pts = json.loads(row.points_json or '[]')
    except Exception:
        pts = []
    dist = 0.0
    for i in range(1, len(pts)):
        dist += haversine_km(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1])
    row.ended_at = datetime.now()
    row.duration_min = max(1, int((row.ended_at - row.started_at).total_seconds() // 60))
    row.distance_km = round(dist, 2)
    # 저장 용량 절감: 5점 간격으로 단순화
    row.points_json = json.dumps(pts[::5], ensure_ascii=False)
    db.session.commit()
    return jsonify({'status': 'ok', 'duration_min': row.duration_min, 'distance_km': row.distance_km})


@tongbot_bp.route('/api/bot/route/<int:sid>/actuals')
def route_actuals(sid):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import RouteActual
    s = TongBotSchedule.query.get_or_404(sid)
    if s.user_id != uid:
        return jsonify({"error": "권한 없음"}), 403
    try:
        c = json.loads(s.content or 'null') or {}
    except Exception:
        c = {}
    stats = _actual_stats(uid, c.get('from_lat'), c.get('from_lng'), c.get('to_lat'), c.get('to_lng'))
    rows = RouteActual.query.filter_by(user_id=uid, schedule_id=sid).order_by(RouteActual.id.desc()).limit(10).all()
    return jsonify({'stats': stats, 'items': [{
        'id': r.id, 'duration_min': r.duration_min, 'distance_km': r.distance_km,
        'started_at': r.started_at.isoformat() if r.started_at else '',
        'ended_at': r.ended_at.isoformat() if r.ended_at else '',
    } for r in rows]})

# ---------------------------------------------------------------- 경로 추천 설정
DEFAULT_PREF = {
    'walk_max_min': 10,
    'bike_enabled': False,
    'bike_brands': [],
    'mode_order': ['버스', '지하철', '택시'],
}


def _load_pref(uid):
    from models import UserRoutePref
    row = UserRoutePref.query.filter_by(user_id=uid).first()
    if not row:
        return dict(DEFAULT_PREF, bike_brands=[], mode_order=list(DEFAULT_PREF['mode_order']))
    try:
        brands = json.loads(row.bike_brands or '[]')
    except Exception:
        brands = []
    try:
        order = json.loads(row.mode_order or '[]')
    except Exception:
        order = list(DEFAULT_PREF['mode_order'])
    return {
        'walk_max_min': int(row.walk_max_min or 10),
        'bike_enabled': bool(row.bike_enabled),
        'bike_brands': brands if isinstance(brands, list) else [],
        'mode_order': order if isinstance(order, list) else list(DEFAULT_PREF['mode_order']),
    }


@tongbot_bp.route('/api/bot/route/preferences', methods=['GET', 'POST'])
def route_preferences():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import db, UserRoutePref
    row = UserRoutePref.query.filter_by(user_id=uid).first()
    if request.method == 'GET':
        return jsonify({'pref': _load_pref(uid)})

    d = request.get_json(silent=True) or {}
    try:
        walk = int(d.get('walk_max_min', 10))
    except Exception:
        walk = 10
    walk = max(1, min(60, walk))
    brands = d.get('bike_brands')
    if not isinstance(brands, list):
        brands = []
    brands = [str(b)[:30] for b in brands][:10]
    order = d.get('mode_order')
    allowed = ('버스', '지하철', '택시', '자전거', '기차')
    if not isinstance(order, list):
        order = []
    order = [m for m in (str(x) for x in order) if m in allowed][:5]

    if not row:
        row = UserRoutePref(user_id=uid)
        db.session.add(row)
    row.walk_max_min = walk
    row.bike_enabled = bool(d.get('bike_enabled'))
    row.bike_brands = json.dumps(brands, ensure_ascii=False)
    row.mode_order = json.dumps(order, ensure_ascii=False)
    db.session.commit()
    return jsonify({'status': 'ok', 'pref': _load_pref(uid)})

@tongbot_bp.route('/api/bot/bike/near')
def bike_near():
    """공공자전거 브랜드/대여소 조회"""
    from services import public_bike as pb
    lat = request.args.get('lat', type=float)
    lng = request.args.get('lng', type=float)
    radius = request.args.get('radius', 0.7, type=float)
    limit = min(20, request.args.get('limit', 8, type=int))
    wanted = [x.strip() for x in (request.args.get('brands') or '').split(',') if x.strip()]
    out = {'brands': pb.brands(), 'stations': [], 'status': pb.status()}
    if lat is not None and lng is not None:
        if not wanted:
            wanted = [b['id'] for b in pb.brands() if b.get('available')]
        if 'ttaereung' in wanted:
            out['stations'] = pb.near(lat, lng, max(0.1, min(2.0, radius)), limit)
    return jsonify(out)

@tongbot_bp.route('/api/bot/bus/near')
def bus_near():
    """좌표 주변 정류장 + 실시간 도착 (경로 수정 화면용)"""
    from models import BusStopMap
    from services.directions import haversine_km
    try:
        lat = float(request.args.get('lat'))
        lng = float(request.args.get('lng'))
    except Exception:
        return jsonify({'error': '좌표가 필요합니다.'}), 400
    radius = min(2000.0, max(100.0, request.args.get('radius', 800, type=float)))
    limit = min(6, request.args.get('limit', 3, type=int))

    rows = BusStopMap.query.all()
    near = []
    for r in rows:
        if not (r.lat and r.lng):
            continue
        d = haversine_km(lat, lng, r.lat, r.lng)
        if d * 1000 <= radius:
            near.append((d, r))
    near.sort(key=lambda x: x[0])

    # 경유 노선 (양평 시간표 그래프)
    routes_by_key = {}
    try:
        from services import transit_graph as tg
        g = tg.build_graph()
        for k, ris in g.get('by_stop', {}).items():
            routes_by_key[k] = sorted({g['routes'][i]['no'] for i in ris})
    except Exception:
        pass

    out = []
    seen = set()
    for d, r in near:
        if len(out) >= limit:
            break
        key = (r.name, round(r.lat, 4), round(r.lng, 4))
        if key in seen:
            continue
        seen.add(key)
        realtime = []
        try:
            from services import tago_arrival
            realtime = tago_arrival.arrivals(r.city_code, r.node_id, limit=4) or []
        except Exception:
            realtime = []
        out.append({
            'name': r.name,
            'city_code': r.city_code,
            'node_id': r.node_id,
            'lat': r.lat, 'lng': r.lng,
            'distance_m': int(round(d * 1000)),
            'routes': routes_by_key.get(__import__('services.transit_graph', fromlist=['stop_key']).stop_key(r.name), [])[:8],
            'realtime': realtime,
        })
    return jsonify({'stops': out})

@tongbot_bp.route('/api/bot/route/providers')
def route_providers():
    """경로 추천에 사용하는 제공자 상태 (수동 확인용)"""
    from services import route_guard as rg
    out = {}
    try:
        from models import GbisRoute, GbisRouteStop
        out['public'] = {
            'name': '자체 공공데이터(경기버스정보)',
            'ok': True,
            'routes': GbisRoute.query.count(),
            'stops': GbisRouteStop.query.count(),
        }
    except Exception as e:
        out['public'] = {'name': '자체 공공데이터', 'ok': False, 'error': str(e)[:80]}

    try:
        limit = rg._limit('ODSAY')
        used = rg.usage_today('ODSAY')
        out['odsay'] = {
            'name': 'ODsay 대중교통', 'ok': rg.can_call('ODSAY'),
            'used': used, 'limit': limit, 'remaining': max(0, limit - used),
        }
    except Exception as e:
        out['odsay'] = {'name': 'ODsay', 'ok': False, 'error': str(e)[:80]}

    out['naver'] = {
        'name': '네이버 지도',
        'ok': bool(os.getenv('NAVER_MAPS_CLIENT_ID') or os.getenv('NAVER_DIRECTIONS_CLIENT_ID')),
        'transit_api': False,
        'note': '네이버는 대중교통 경로 API를 제공하지 않습니다(자동차 길찾기만, 별도 Maps 키 필요).',
    }
    out['kakao'] = {
        'name': '카카오', 'ok': bool(os.getenv('KAKAO_REST_API_KEY')),
        'note': '장소 검색용. 대중교통 경로 API 없음.',
    }
    try:
        out['tago'] = {'name': 'TAGO 열차/버스', 'ok': rg.can_call('TAGO_TRAIN'),
                       'used_train': rg.usage_today('TAGO_TRAIN'),
                       'used_arrival': rg.usage_today('TAGO_ARRIVAL')}
    except Exception:
        pass
    return jsonify({'providers': out})
