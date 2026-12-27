from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), nullable=False, default='')
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), default='user') # admin, leader, user
    
    # 이웃 자치 데이터
    real_name = db.Column(db.String(50))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(100), unique=True)       # 이메일 (고유 ID)
    email_verified = db.Column(db.Boolean, default=False)
    town = db.Column(db.String(50))                      # 읍/면 (현재)
    village = db.Column(db.String(50))                   # 리 (현재)
    # 가입 시 위치 (과거 위치)
    reg_town = db.Column(db.String(50))                  # 가입 시 읍/면
    reg_village = db.Column(db.String(50))               # 가입 시 리
    reg_latitude = db.Column(db.Float)                   # 가입 시 위도
    reg_longitude = db.Column(db.Float)                  # 가입 시 경도
    # 현재 위치 (갱신용)
    curr_latitude = db.Column(db.Float)                  # 현재 위도
    curr_longitude = db.Column(db.Float)                 # 현재 경도
    curr_offset_lat = db.Column(db.Float, default=0)     # GPS 보정 오프셋
    curr_offset_lng = db.Column(db.Float, default=0)     # GPS 보정 오프셋
    curr_town = db.Column(db.String(50))                 # 현재 읍/면
    curr_village = db.Column(db.String(50))              # 현재 리
    curr_address = db.Column(db.String(200))             # 현재 상세주소
    location_updated_at = db.Column(db.DateTime)         # 위치 갱신 일시
    
    is_verified_resident = db.Column(db.Boolean, default=False) # 주민 자치인증 완료 여부
    verified_method = db.Column(db.String(30), default='none')  # gps, bill, none
    jin_verified_at = db.Column(db.DateTime)  # 마을지기 진 인증 시각
    photo_path = db.Column(db.String(300))  # 마을지기 촬영 사진
    bill_image_path = db.Column(db.String(300))                  # 고지서 사진 경로 (인증 후 즉시 파기)
    
    points = db.Column(db.Integer, default=1000)         # 물맑은머니 닢
    is_paid = db.Column(db.Boolean, default=False)       # 유료회원 여부
    last_payout = db.Column(db.DateTime)                 # 마지막 지급일 (가입일 기준 30일 주기)
    last_login = db.Column(db.DateTime)                  # 마지막 로그인 일시
    last_logout = db.Column(db.DateTime)                 # 마지막 로그아웃 일시
    login_latitude = db.Column(db.Float)                 # 마지막 로그인 위도
    login_longitude = db.Column(db.Float)                # 마지막 로그인 경도
    login_town = db.Column(db.String(50))                # 마지막 로그인 읍/면
    login_village = db.Column(db.String(50))             # 마지막 로그인 리
    login_location_share = db.Column(db.Boolean, default=False) # 벗에게 로그인 위치 공유 동의
    location_share = db.Column(db.Boolean, default=False) # 위치 공유 동의
    village_notify = db.Column(db.Boolean, default=True) # 마을소식 알림
    is_neighbor = db.Column(db.Boolean, default=False)  # 이웃주민 (집에서 위치인증 완료)
    office_latitude = db.Column(db.Float)                 # 일터 위도
    office_longitude = db.Column(db.Float)                # 일터 경도
    office_address = db.Column(db.String(200))            # 일터 주소
    work_start_time = db.Column(db.String(5))             # 업무 시작시간 (HH:MM)
    temp_address = db.Column(db.String(200))              # 임시숙소 주소
    temp_latitude = db.Column(db.Float)                   # 임시숙소 위도
    temp_longitude = db.Column(db.Float)                  # 임시숙소 경도
    temp_start_date = db.Column(db.DateTime)              # 임시숙소 시작일
    temp_end_date = db.Column(db.DateTime)                # 임시숙소 종료일

    # SNS 연동 로그인
    social_id = db.Column(db.String(200), unique=True, nullable=True)
    social_provider = db.Column(db.String(20), nullable=True)  # google, kakao, naver
    social_email = db.Column(db.String(100), nullable=True)
    email_verification_token = db.Column(db.String(100), nullable=True)
    email_verification_sent_at = db.Column(db.DateTime, nullable=True)
    reset_token = db.Column(db.String(100), nullable=True)
    reset_token_expiry = db.Column(db.DateTime, nullable=True)
    managed_pages = db.Column(db.String(500), default='')
    block_order_profile = db.Column(db.Text, nullable=True)   # JSON: 블록 순서 (회원정보페이지)
    block_order_intro = db.Column(db.Text, nullable=True)     # JSON: 블록 순서 (인트로페이지)
    intro_page_enabled = db.Column(db.Boolean, default=False)  # 인트로페이지 활성화 여부
    password_v2 = db.Column(db.Boolean, default=False)          # True=클라이언트 해시(PBKDF2), False=기존 방식

class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    author_name = db.Column(db.String(50))
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    
    category = db.Column(db.String(50), default='일반제안')     # 일반제안, 양평소식, 마을제보
    status = db.Column(db.String(20), default='제안')           # 제안, 하고싶은, 하고있는, 했던거, 하는일
    
    # AI 지킴이 심사 데이터
    ai_score = db.Column(db.Integer, default=0)
    ai_summary = db.Column(db.Text)
    ai_reason = db.Column(db.Text)
    ai_debate_log = db.Column(db.Text, default="[]")
    ai_improvement_tip = db.Column(db.Text)
    
    # 거버넌스 채점단 가중치
    admin_score = db.Column(db.Integer, default=0)
    leader_score = db.Column(db.Integer, default=0)
    member_score = db.Column(db.Integer, default=0)
    total_score = db.Column(db.Integer, default=0)
    
    file_path = db.Column(db.String(300))                       # 주민 업로드/그림 저장 경로
    latitude = db.Column(db.Float)                              # 위치: 위도
    longitude = db.Column(db.Float)                             # 위치: 경도
    address = db.Column(db.String(300))                         # 위치: 주소/설명
    is_forced_approved = db.Column(db.Boolean, default=False)   # 지킴이 즉시 승인 여부
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)   # 수정일 (48시간 대기 리셋용)
    deadline = db.Column(db.DateTime)                           # 낙제 시 30일 수정 기한
    penalty_applied = db.Column(db.Boolean, default=False)
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    is_finalized = db.Column(db.Boolean, default=False)         # admin+leader 점수 확정

    def recalc_total(self):
        """종합점수 재계산 + 현실화 전환
        - 관리자/책임자만 점수를 줌 → is_forced_approved 설정
        - AI 30점은 자동승인 안 됨 (스케줄러에서 7일 후 자동게시)
        - 게시 시 관리자에게 통보
        - AI+관리자 ≥ 20점 → 책임자에게 리마인더
        - 현실화: 합계 ≥ 80 → 현실화 (작성자 80坭 지급·쪽지 발송)"""
        self.total_score = (self.ai_score or 0) + (self.admin_score or 0) + (self.leader_score or 0) + (self.member_score or 0)
        result = {'published': False, 'realized': False}
        # 관리자 또는 책임자가 점수를 주었으면 게시
        if not self.is_forced_approved and ((self.admin_score or 0) > 0 or (self.leader_score or 0) > 0):
            self.is_forced_approved = True
            result['published'] = True
            # 게시 시 관리자에게 통보
            author = User.query.get(self.user_id) if self.user_id else None
            admins = User.query.filter(User.role.in_(['leader', 'admin'])).all()
            for a in admins:
                if author and a.id == author.id:
                    continue
                msg = Message(
                    sender_id=None,
                    sender_name='함께사는양평',
                    sender_role='admin',
                    receiver_id=a.id,
                    subject='📢 누구의 꿈 게시 알림',
                    content=f'「{self.title}」 제안이 게시되었습니다. AI: {self.ai_score}점, 관리자: {self.admin_score or 0}점, 책임자: {self.leader_score or 0}점.',
                    is_notice=True
                )
                db.session.add(msg)
        # AI+관리자 점수 합 ≥ 20점 → 책임자에게 편지
        if (self.ai_score or 0) + (self.admin_score or 0) >= 20 and (self.leader_score or 0) == 0:
            already_notified = Message.query.filter(
                Message.subject == '📋 리뷰 요청 (20점 달성)',
                Message.content.contains(f'id={self.id}')
            ).first()
            if not already_notified:
                leaders = User.query.filter(User.role == 'leader').all()
                author = User.query.get(self.user_id) if self.user_id else None
                for leader in leaders:
                    if author and leader.id == author.id:
                        continue
                    msg = Message(
                        sender_id=None,
                        sender_name='함께사는양평',
                        sender_role='admin',
                        receiver_id=leader.id,
                        subject='📋 리뷰 요청 (20점 달성)',
                        content=f'「{self.title}」 제안이 AI+관리자 {self.ai_score + (self.admin_score or 0)}점으로 20점을 달성했습니다. 책임자 리뷰를 부탁드립니다. (id={self.id})',
                        is_notice=True
                    )
                    db.session.add(msg)
        # 현실화 전환
        if self.status == '제안' and self.total_score >= 80:
            self.status = '현실화'
            result['realized'] = True
            author = User.query.get(self.user_id) if self.user_id else None
            admin_user = User.query.filter(User.role == 'admin').first()
            if author and admin_user and admin_user.id != self.user_id:
                msg = Message(
                    sender_id=admin_user.id,
                    sender_name='함께사는양평',
                    sender_role='admin',
                    receiver_id=author.id,
                    subject='🎉 현실화 축하드립니다',
                    content='누구의 꿈에 올라 현실화 단계로 전환되었습니다. 행사 준비를 시작하며, 보상으로 80 닢이 지급되었습니다. 회의에 참석하실 수 있는 날짜와 시간을 알려 주세요. 직접 방문이나 구글미트 회의가 가능합니다. 문의: 010-2438-7953 (평일 10~18시)',
                    is_notice=True
                )
                db.session.add(msg)
            if author and admin_user and admin_user.id != self.user_id:
                author.points = (author.points or 0) + 80
                db.session.add(PointHistory(
                    user_id=author.id,
                    change_type='realize_reward',
                    amount=80,
                    balance_after=author.points,
                    description='누구의 꿈 현실화 보상',
                    related_id=self.id,
                ))
        return result

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'))
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author = db.Column(db.String(50))
    content = db.Column(db.Text, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('comment.id'), nullable=True)
    total_score = db.Column(db.Integer, default=0)              # 댓글 AI 방역용
    created_at = db.Column(db.DateTime, default=datetime.now)

    replies = db.relationship('Comment', backref=db.backref('parent', remote_side=[id]), lazy=True)

class ShareComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    share_id = db.Column(db.Integer, db.ForeignKey('share_report.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author = db.Column(db.String(50))
    content = db.Column(db.Text, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('share_comment.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    replies = db.relationship('ShareComment', backref=db.backref('parent', remote_side=[id]), lazy=True)

class NewsArticle(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(300), nullable=False)
    ai_score = db.Column(db.Integer, default=0)
    summary = db.Column(db.Text)
    content = db.Column(db.Text)
    source_url = db.Column(db.Text)
    source_name = db.Column(db.String(200))
    image_path = db.Column(db.String(300))
    category = db.Column(db.String(50), default='세계뉴스')
    is_selected = db.Column(db.Boolean, default=False)
    is_ai_generated = db.Column(db.Boolean, default=False)
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    # 승인 상태 (탭별)
    world_ai_approved = db.Column(db.Boolean, default=False)
    world_admin_approved = db.Column(db.Boolean, default=False)
    kr_yp_ai_approved = db.Column(db.Boolean, default=False)
    kr_yp_admin_approved = db.Column(db.Boolean, default=False)
    labor_only = db.Column(db.Boolean, default=False)
    ai_reason = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)
    published_at = db.Column(db.DateTime, nullable=True)

class NewsComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    news_id = db.Column(db.Integer, db.ForeignKey('news_article.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    author_name = db.Column(db.String(50))
    content = db.Column(db.Text, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('news_comment.id'))  # 답글용
    ai_score = db.Column(db.Integer, default=0)
    is_hidden = db.Column(db.Boolean, default=False)  # AI 낙제 시 숨김
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)
    
    replies = db.relationship('NewsComment', backref=db.backref('parent', remote_side=[id]), lazy=True)

class NewsRecommendation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    news_id = db.Column(db.Integer, db.ForeignKey('news_article.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    author_name = db.Column(db.String(50))
    title = db.Column(db.String(200), nullable=False)
    url = db.Column(db.String(500), nullable=False)
    description = db.Column(db.Text)
    is_approved = db.Column(db.Boolean, default=False)
    approved_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    approved_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)

class NewsVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    news_id = db.Column(db.Integer, db.ForeignKey('news_article.id'), nullable=False)
    vote = db.Column(db.String(10), default='like')  # 'like' or 'dislike'
    created_at = db.Column(db.DateTime, default=datetime.now)
    __table_args__ = (db.UniqueConstraint('user_id', 'news_id'),)

class NewsDeletedUrl(db.Model):
    """삭제한 뉴스 URL — 자동 수집 재등록 영구 차단"""
    __tablename__ = 'news_deleted_url'
    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.Text, nullable=False, unique=True)
    deleted_at = db.Column(db.DateTime, default=datetime.now)

class LaborNewsArticle(db.Model):
    __tablename__ = 'labor_news_article'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(300), nullable=False)
    summary = db.Column(db.Text)
    content = db.Column(db.Text)
    source_url = db.Column(db.Text)
    source_name = db.Column(db.String(200))
    category = db.Column(db.String(50), default='정책정보')
    is_selected = db.Column(db.Boolean, default=False)
    is_ai_generated = db.Column(db.Boolean, default=False)
    ai_reason = db.Column(db.Text)
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class LaborNewsVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    labor_news_id = db.Column(db.Integer, db.ForeignKey('labor_news_article.id'), nullable=False)
    vote = db.Column(db.String(10), default='like')
    cost = db.Column(db.Integer, default=1)
    created_at = db.Column(db.DateTime, default=datetime.now)

class PointHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    change_type = db.Column(db.String(30))  # signup, monthly, post, comment, like, admin_adjust, payment
    amount = db.Column(db.Integer, default=0)  # 양수: 적립, 음수: 차감
    balance_after = db.Column(db.Integer, default=0)
    description = db.Column(db.Text)
    related_id = db.Column(db.Integer)  # post_id, comment_id 등
    created_at = db.Column(db.DateTime, default=datetime.now)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    sender_name = db.Column(db.String(50))
    sender_role = db.Column(db.String(20))
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    reply_to_id = db.Column(db.Integer, db.ForeignKey('message.id'), nullable=True)
    subject = db.Column(db.String(200))
    content = db.Column(db.Text)
    is_read = db.Column(db.Boolean, default=False)
    is_public = db.Column(db.Boolean, default=False)
    letter_type = db.Column(db.String(20), default='private')
    attachment = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.now)
    # 관리자 편지 관련
    town = db.Column(db.String(50))
    village = db.Column(db.String(50))
    original_receiver_type = db.Column(db.String(20))  # 'global', 'village'
    moderation_status = db.Column(db.String(20), default='approved')  # 'approved', 'pending', 'rejected'
    rejection_reason = db.Column(db.Text)
    # 외부 이메일 발송 관련
    external_email = db.Column(db.String(100), nullable=True)  # 외부 수신자 이메일
    email_status = db.Column(db.String(20), default='none')  # 'none', 'sent', 'failed'
    # 스레드/회신 시스템
    thread_key = db.Column(db.String(64), nullable=True, index=True)  # 대화 스레드 묶음 키
    batch_key = db.Column(db.String(64), nullable=True, index=True)  # 1회 발송 fan-out 묶음 키
    read_at = db.Column(db.DateTime, nullable=True)  # 읽은 시각 (보관함 표시용)
    # 공지성 편지 (시스템·관리메뉴 발신) — 편지보내기 개인 발신은 False
    is_notice = db.Column(db.Boolean, nullable=False, default=False, index=True)
    # 발신자 보관 처리: 발신 공지를 발신자 쪽 보관함으로 이동 (수신자 읽음 상태와 무관)
    sender_archived = db.Column(db.Boolean, nullable=False, default=False)
    # 수신자 삭제(소프트): 발신자 보관함에는 기록 유지, 수신자 쪽 조회에서는 제외
    receiver_deleted = db.Column(db.Boolean, nullable=False, default=False)
    # 상세보기 열람 횟수 (받는 사람의 상세보기 버튼 클릭 수)
    view_count = db.Column(db.Integer, nullable=False, default=0)

class ShareReport(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author_name = db.Column(db.String(50))
    title = db.Column(db.String(200))
    description = db.Column(db.Text)
    image_path = db.Column(db.String(300))
    extra_images = db.Column(db.Text, default='')
    drawing_path = db.Column(db.String(300))
    video_path = db.Column(db.String(300))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    yard_event_id = db.Column(db.Integer)   # 마당 행사 연결 (행사후기 글)
    town = db.Column(db.String(50))
    village = db.Column(db.String(50))
    address = db.Column(db.String(200))
    status = db.Column(db.String(20), default='pending')
    admin_note = db.Column(db.Text)
    ai_category = db.Column(db.String(50))
    ai_summary = db.Column(db.Text)
    ai_confidence = db.Column(db.Float)
    ai_region_news = db.Column(db.Text)
    ai_news_links = db.Column(db.Text)
    ai_danger_alert = db.Column(db.Boolean, default=False)
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    admin_score = db.Column(db.Integer, default=0)
    leader_score = db.Column(db.Integer, default=0)
    member_score = db.Column(db.Integer, default=0)
    total_score = db.Column(db.Integer, default=0)
    is_moderated = db.Column(db.Boolean, default=False)
    moderation_result = db.Column(db.String(20), default='pending')
    moderation_reason = db.Column(db.Text)
    moderation_at = db.Column(db.DateTime)
    canonical_name = db.Column(db.String(200))
    canonical_source = db.Column(db.String(50))
    smartplace_url = db.Column(db.String(500))
    store_suggestion_id = db.Column(db.Integer, db.ForeignKey('store_suggestion.id'), nullable=True)
    sub_category = db.Column(db.String(50), default='')
    meal_note = db.Column(db.Text)                           # 경험 기록 (음식/활동/경험)
    store_name = db.Column(db.String(100))                   # 회원이 입력한 시설/가게명 (기본 정보)
    promotion_allowed = db.Column(db.Boolean, default=False)
    auto_sent = db.Column(db.Boolean, default=False)        # True=자동 발송(접수 버튼 미사용), False=수동 접수
    rejected_at = db.Column(db.DateTime)                    # 반려 시각 (30일 후 로컬 보관 이동 기준)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class ShareVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    share_id = db.Column(db.Integer, db.ForeignKey('share_report.id'), nullable=False)
    vote = db.Column(db.String(10), default='like')
    cost = db.Column(db.Integer, default=1)
    created_at = db.Column(db.DateTime, default=datetime.now)

class StoreInfo(db.Model):
    """관리자 등록 동네가게 정보"""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    town = db.Column(db.String(50))
    village = db.Column(db.String(50))
    # 링크 3종 (우선순위: our_link > store_homepage > smartplace)
    our_link = db.Column(db.String(500))     # 자체 사이트 내 가게소개 링크
    store_homepage = db.Column(db.String(500))  # 가게 자체 홈페이지
    smartplace = db.Column(db.String(500))
    phone = db.Column(db.String(30))
    category = db.Column(db.String(30), default='음식점')     # 시설 유형 (음식점/카페/병원/공원 등)
    business_hours = db.Column(db.String(200))   # 영업시간 (예: "09:00-21:00, 일요일 휴무")
    reservation_url = db.Column(db.String(500))  # 예약링크
    detail_info = db.Column(db.Text)             # 상세정보 (HTML, 리치에디터/그리기)
    last_share_at = db.Column(db.DateTime)       # 마지막 영업 공유 시간 (최근 승인 공유글 기준)
    # 시설 책임자 인증 (주민인증 회원이 신청 → 리더/관리자 승인)
    manager_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    manager_verified = db.Column(db.Boolean, default=False)
    manager_verified_at = db.Column(db.DateTime)
    manager_requested_at = db.Column(db.DateTime)   # 책임자 신청 시각 (승인 대기)
    # AI 통합 프로필 (같은 가게이름 정보 자동 수집·정리)
    ai_profile = db.Column(db.Text)          # AI가 정리한 가게 소개/특징
    ai_profile_at = db.Column(db.DateTime)   # 마지막 AI 정리 시각
    ai_sources = db.Column(db.Text)          # 어떤 소스에서 모았는지 JSON
    created_at = db.Column(db.DateTime, default=datetime.now)


class StoreInfoVote(db.Model):
    """가게 사진 맞/틀림 투표 (사진별)"""
    __tablename__ = 'store_info_vote'
    id = db.Column(db.Integer, primary_key=True)
    photo_id = db.Column(db.Integer, db.ForeignKey('share_report.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote_type = db.Column(db.String(10), nullable=False)  # 'up' or 'down'
    comment = db.Column(db.String(200))  # 틀린정보 시 실제 가게명/설명
    cost = db.Column(db.Integer, default=1)
    created_at = db.Column(db.DateTime, default=datetime.now)
    __table_args__ = (db.UniqueConstraint('photo_id', 'user_id', name='uq_photo_vote_user'),)


class StoreVote(db.Model):
    """가게 자체 좋아요/나빠요 투표 (회원별 1표)"""
    __tablename__ = 'store_vote'
    id = db.Column(db.Integer, primary_key=True)
    store_key = db.Column(db.String(100), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote_type = db.Column(db.String(10), nullable=False)  # 'up' or 'down'
    created_at = db.Column(db.DateTime, default=datetime.now)
    __table_args__ = (db.UniqueConstraint('store_key', 'user_id', name='uq_store_vote_user'),)


class BikeRide(db.Model):
    """자전거 코스 분석 저장 및 GPS 주행 기록"""
    __tablename__ = 'bike_ride'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    ride_type = db.Column(db.String(20), default='course')  # course / gps
    place_name = db.Column(db.String(200))
    place_lat = db.Column(db.Float)
    place_lng = db.Column(db.Float)
    origin_lat = db.Column(db.Float)
    origin_lng = db.Column(db.Float)
    distance_m = db.Column(db.Float)
    duration_sec = db.Column(db.Integer)
    avg_speed_kmh = db.Column(db.Float)
    bike_road_pct = db.Column(db.Float)
    dedicated_pct = db.Column(db.Float)
    lane_pct = db.Column(db.Float)
    shared_pct = db.Column(db.Float)
    max_grade_pct = db.Column(db.Float)
    max_grade_deg = db.Column(db.Float)
    max_grade_length_m = db.Column(db.Float)
    max_grade_at_m = db.Column(db.Float)
    ascent_m = db.Column(db.Float)
    descent_m = db.Column(db.Float)
    bike_friendly = db.Column(db.String(20))
    memo = db.Column(db.Text)
    track_json = db.Column(db.Text)
    started_at = db.Column(db.DateTime)
    ended_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)


class StoreInfoReview(db.Model):
    """가게 사진 정보 수정 요청 (관리자 검토 대기)"""
    __tablename__ = 'store_info_review'
    id = db.Column(db.Integer, primary_key=True)
    photo_id = db.Column(db.Integer, db.ForeignKey('share_report.id'), nullable=False)
    reporter_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    comment = db.Column(db.String(200), nullable=False)  # 제안된 가게명/설명
    status = db.Column(db.String(20), default='pending')  # pending / approved / rejected
    reviewed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    reward_given = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class StoreSuggestion(db.Model):
    """회원이 제안한 가게명 + 투표(경쟁 요소). place_id(카카오) 기준으로 묶음."""
    id = db.Column(db.Integer, primary_key=True)
    place_id = db.Column(db.String(50), nullable=False)  # 카카오 place id
    name = db.Column(db.String(200), nullable=False)     # 제안된 가게명
    suggested_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    vote_count = db.Column(db.Integer, default=1)
    lat = db.Column(db.Float)
    lon = db.Column(db.Float)
    address = db.Column(db.String(200))
    place_url = db.Column(db.String(500))
    phone = db.Column(db.String(30))
    category = db.Column(db.String(30), default='음식점')     # 시설 유형 (음식점/카페/병원/공원 등)
    created_at = db.Column(db.DateTime, default=datetime.now)

    @property
    def top_name(self):
        # 같은 place_id 중 최다 투표 이름
        from sqlalchemy import func
        row = db.session.query(StoreSuggestion.name, func.sum(StoreSuggestion.vote_count).label('v'))\
                        .filter_by(place_id=self.place_id).group_by(StoreSuggestion.name)\
                        .order_by(func.sum(StoreSuggestion.vote_count).desc()).first()
        return row[0] if row else self.name


class StoreNameVote(db.Model):
    """가게 이름 추천 투표 (위치 기반, 동일 좌표 반경 그룹)"""
    __tablename__ = 'store_name_vote'
    id = db.Column(db.Integer, primary_key=True)
    group_key = db.Column(db.String(50), nullable=False, index=True)  # "lat5_lng5" 반올림 키
    name = db.Column(db.String(200), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    __table_args__ = (db.UniqueConstraint('group_key', 'name', 'user_id', name='uq_vote_group_name_user'),)


class StoreMenu(db.Model):
    """가게 메뉴 (AI가 식사/음료/디저트/기타로 자동 분류)"""
    id = db.Column(db.Integer, primary_key=True)
    store_suggestion_id = db.Column(db.Integer, db.ForeignKey('store_suggestion.id'), nullable=True)
    place_id = db.Column(db.String(50), nullable=True)
    name = db.Column(db.String(200), nullable=False)
    sub_category = db.Column(db.String(20), default='기타')  # 식사/음료/디저트/기타
    price = db.Column(db.String(30))
    description = db.Column(db.Text)
    ai_generated = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class StoreSuggestionVote(db.Model):
    """가게명 제안 투표 이력 (회원별)"""
    id = db.Column(db.Integer, primary_key=True)
    suggestion_id = db.Column(db.Integer, db.ForeignKey('store_suggestion.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

class ConstructionNotice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text)
    location = db.Column(db.String(200))
    address = db.Column(db.String(300))  # 도로명 주소 (역지오코딩)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    source = db.Column(db.String(50))
    source_url = db.Column(db.String(500))
    notice_type = db.Column(db.String(50))
    start_date = db.Column(db.DateTime)
    end_date = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class YardPost(db.Model):
    """마당 — 양평 단체 SNS 공지 + 관리자 직접 등록 소식"""
    __tablename__ = 'yard_post'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(300), nullable=False)
    content = db.Column(db.Text)
    source_type = db.Column(db.String(20), default='manual')  # manual(직접), sns(SNS URL), sns_auto(자동수집), village_event(마을행사 링크)
    platform = db.Column(db.String(20), default='')  # instagram, facebook, kakao, naverblog, navercafe, web, ''
    source_url = db.Column(db.String(500))          # 출처링크 (원문)
    reserve_url = db.Column(db.String(500))         # 예약/신청 사이트 링크 (참여 신청용)
    contact = db.Column(db.String(100))             # 연락처 (전화/신청방법)
    author_name = db.Column(db.String(100))         # 단체명/작성자
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    event_date = db.Column(db.DateTime)             # 행사 시작 일시 (AI 추출, 정렬/지난 행사 필터용)
    event_end = db.Column(db.DateTime)              # 행사 종료 일시
    is_allday = db.Column(db.Boolean, default=False)  # 종일 행사
    event_place = db.Column(db.String(200))         # 행사 장소 (AI 추출)
    is_outside = db.Column(db.Boolean, default=False)  # 양평 외 지역 행사
    is_paid = db.Column(db.Boolean, default=False)     # 유료 행사 여부
    price = db.Column(db.String(50))                   # 참가비 (예: 10,000원)
    # 반복 일정 (매주/매월 N째주/정기장 등)
    repeat_type = db.Column(db.String(20))          # 'weekly' | 'monthly_week' | 'monthly_day' | 'tbd'
    repeat_weekdays = db.Column(db.Integer)         # 요일 비트마스크 (월=1<<0 ... 일=1<<6)
    repeat_week_of_month = db.Column(db.Integer)    # 0=매주, 1~5=N째주 (monthly_week 전용, 대표값)
    repeat_weeks = db.Column(db.String(50))         # 복수 주 "1,3" (첫째주+셋째주 등)
    repeat_days = db.Column(db.String(50))          # 월별 날짜 "1,6" (monthly_day 전용)
    repeat_start_time = db.Column(db.Time)          # 반복 일정 시작시간
    repeat_end_time = db.Column(db.Time)            # 반복 일정 종료시간
    repeat_text = db.Column(db.String(150))         # 표시용 텍스트 (예: 매월 1·3째주 토요일)
    apply_start = db.Column(db.DateTime)            # 신청기간 시작
    apply_end = db.Column(db.DateTime)              # 신청기간 종료
    apply_allday = db.Column(db.Boolean, default=False)  # 신청기간 종일 (시간 미입력 시)
    latitude = db.Column(db.Float)                  # 행사 장소 좌표 (지오코딩, 거리 정렬용)
    longitude = db.Column(db.Float)
    is_approved = db.Column(db.Boolean, default=False)  # 관리자 승인 후 공개 (자동수집건)
    is_active = db.Column(db.Boolean, default=True)
    category = db.Column(db.String(20), default='event')  # event(행사/소식), bid(입찰/공고)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class YardComment(db.Model):
    """마당 게시물 댓글 (사진/링크 첨부 지원)"""
    __tablename__ = 'yard_comment'
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('yard_post.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    author_name = db.Column(db.String(50))
    content = db.Column(db.Text)
    image_path = db.Column(db.String(300))
    link_url = db.Column(db.String(500))
    like_count = db.Column(db.Integer, default=0)
    dislike_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)


class YardOrg(db.Model):
    """마당 — 자동수집 대상 단체 등록 (블로그/카페 주소)"""
    __tablename__ = 'yard_org'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)   # 단체명 (검색어로 사용)
    url = db.Column(db.String(500))                    # 블로그/카페 주소 (참고용)
    platform = db.Column(db.String(20), default='')    # naverblog, navercafe, facebook, kakao, instagram, band
    is_active = db.Column(db.Boolean, default=True)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)


class YardSchedule(db.Model):
    """마당 소식의 추가 일정 (한 소식에 여러 일정 지원)"""
    __tablename__ = 'yard_schedule'
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('yard_post.id'), nullable=False)
    event_start = db.Column(db.DateTime, nullable=False)
    event_end = db.Column(db.DateTime)
    is_allday = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class VillageAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text)
    town = db.Column(db.String(50))
    village = db.Column(db.String(50))
    alert_type = db.Column(db.String(30), default='general')
    urgency = db.Column(db.String(20), default='normal')
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author_name = db.Column(db.String(50))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class AiBroadcast(db.Model):
    """양평AI 전체공지 (담당자 작성 → 책임자 승인 → 발행)"""
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author_name = db.Column(db.String(50))
    status = db.Column(db.String(20), default='draft')  # draft, pending, approved, published, rejected
    approver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class HeritageStamp(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    heritage_name = db.Column(db.String(200), nullable=False)
    heritage_lat = db.Column(db.Float)
    heritage_lng = db.Column(db.Float)
    stamped_at = db.Column(db.DateTime, default=datetime.now)

class PublicFacility(db.Model):
    """공중화장실 등 생활안전지도 편의시설"""
    id = db.Column(db.Integer, primary_key=True)
    facility_type = db.Column(db.String(50), default='toilet')  # toilet, shelter, ev_charger, office, ...
    name = db.Column(db.String(300), nullable=False)
    address = db.Column(db.String(300))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    open_hr = db.Column(db.String(100))
    tel = db.Column(db.String(30))
    manager = db.Column(db.String(100))
    emergency_bell = db.Column(db.Boolean, default=False)
    cctv = db.Column(db.Boolean, default=False)
    source = db.Column(db.String(50))          # gg_api, community
    source_url = db.Column(db.String(200))     # objt id / num
    town = db.Column(db.String(50))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)
    is_community = db.Column(db.Boolean, default=False)
    submitted_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    status = db.Column(db.String(20), default='active')  # active, inactive, closed
    verified_count = db.Column(db.Integer, default=0)
    reject_count = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text, default='')
    photo_url = db.Column(db.String(300))
    gender_type = db.Column(db.String(20))   # mixed, separate, male_only, female_only
    accessible = db.Column(db.Boolean, default=False)  # 장애인 가능


class TongBot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, unique=True)
    bot_id = db.Column(db.String(10), unique=True, nullable=False)
    bot_name = db.Column(db.String(30), unique=True, nullable=False)
    personality = db.Column(db.Text, default='')
    level = db.Column(db.Integer, default=1)
    exp = db.Column(db.Integer, default=0)
    intimacy = db.Column(db.Integer, default=0)
    mood = db.Column(db.String(20), default='neutral')
    chat_count = db.Column(db.Integer, default=0)
    memory = db.Column(db.Text, default='')
    tone = db.Column(db.String(20), default='friendly')
    is_active = db.Column(db.Boolean, default=True)
    recalled_at = db.Column(db.DateTime, nullable=True)
    recall_reason = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class TongBotDraft(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(200))
    content = db.Column(db.Text)
    category = db.Column(db.String(50))
    bot_review = db.Column(db.Text)
    bot_suggestion = db.Column(db.String(100))
    status = db.Column(db.String(20), default='draft')
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class Note(db.Model):
    """통벗 노트: 회원별 자유 분류로 작성한 개인 글 (추후 공개 전환 가능)"""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(200))
    category = db.Column(db.String(50))
    content = db.Column(db.Text)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    address = db.Column(db.String(300))
    yard_event_id = db.Column(db.Integer)   # 마당 행사 연결 (행사후기 글)
    is_public = db.Column(db.Boolean, default=False)
    allow_comments = db.Column(db.Boolean, default=True)  # 공개 뷰 댓글 허용 여부
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class NoteComment(db.Model):
    """노트 공개 뷰 댓글 (ShareComment 패턴)"""
    __tablename__ = 'note_comment'
    id = db.Column(db.Integer, primary_key=True)
    note_id = db.Column(db.Integer, db.ForeignKey('note.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    author = db.Column(db.String(50))
    content = db.Column(db.Text, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('note_comment.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    replies = db.relationship('NoteComment', backref=db.backref('parent', remote_side=[id]), lazy=True)

class TongBotMemo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    author = db.Column(db.String(10), default='user')
    is_shared = db.Column(db.Boolean, default=False)
    done = db.Column(db.Boolean, default=False)
    seen = db.Column(db.Boolean, default=False)
    end_date = db.Column(db.DateTime, nullable=True)  # 종료일(마감일) - 반복/요금 메모 자동 설정
    reminder_at = db.Column(db.DateTime, nullable=True)  # 메모 알림 예약 시각 ("오후 8시에 알려줘" 등)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class TongBotMemoComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    memo_id = db.Column(db.Integer, db.ForeignKey('tong_bot_memo.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

class TongBotSchedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    event_date = db.Column(db.DateTime, nullable=False)
    end_date = db.Column(db.DateTime)
    location = db.Column(db.String(200))
    memo = db.Column(db.Text)
    content = db.Column(db.Text)
    departure_location = db.Column(db.String(200))
    return_location = db.Column(db.String(200))
    departure_time = db.Column(db.DateTime)
    return_time = db.Column(db.DateTime)
    invited_user_ids = db.Column(db.Text, default='')
    linked_msg_id = db.Column(db.Integer)
    linked_chat_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.now)
    is_allday = db.Column(db.Boolean, default=False)
    is_recurring = db.Column(db.Boolean, default=False)
    repeat_type = db.Column(db.String(20), default='')
    repeat_end_date = db.Column(db.DateTime, nullable=True)
    repeat_interval = db.Column(db.Integer, default=1)
    repeat_infinite = db.Column(db.Boolean, default=False)
    repeat_weekdays = db.Column(db.Integer, default=0)  # bitmask: Mon=1<<0 .. Sun=1<<6
    repeat_week_of_month = db.Column(db.Integer, default=0)  # 0=매주, 1-5=N번째
    repeat_month_of_year = db.Column(db.Integer, default=0)  # 0=매년아님, 1-12=해당월
    repeat_lastday = db.Column(db.Boolean, default=False)  # '매달 말일': 월 마지막 날 반복
    reminder_minutes = db.Column(db.Integer, default=0)  # 0=알림안함, 10/30/60/1440(1일전)
    repeat_exceptions = db.Column(db.Text, default='')  # JSON list of 'YYYY-MM-DD' dates to skip
    # --- 모듈화: parent_id 기반 발생일/경로 추적 ---
    kind = db.Column(db.String(20), default='base')  # 'base' | 'occurrence' | 'route'
    parent_id = db.Column(db.Integer, db.ForeignKey('tong_bot_schedule.id', ondelete='CASCADE'), nullable=True)
    occ_date = db.Column(db.Date, nullable=True)  # 발생일 실제 날짜 (occurrence 전용)
    route_dirty = db.Column(db.Boolean, default=False)  # 모일정 변경 시 이동/귀가 재생성 필요 표시
    # --- 외부(라온) 연동 ---
    source = db.Column(db.String(32), default='')  # '' 직접 입력, 'laon' 라온 등록
    source_id = db.Column(db.String(64), nullable=True)  # 외부 시스템 예약 ID
    status = db.Column(db.String(16), default='active')  # active | canceled
    busy = db.Column(db.Boolean, default=True)  # True=바쁨(예약 불가), False=예약 가능(공유 제외)

class ChatRoom(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), default='')
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    participants = db.Column(db.Text, default='[]')
    status_map = db.Column(db.Text, default='{}')
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    expires_at = db.Column(db.DateTime)

class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, nullable=False)
    user_id = db.Column(db.Integer, nullable=True)
    username = db.Column(db.String(50))
    message = db.Column(db.Text)
    is_bot = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

class FriendCache(db.Model):
    user_id = db.Column(db.Integer, primary_key=True)
    friend_ids = db.Column(db.Text, default='[]')
    updated_at = db.Column(db.DateTime, default=datetime.now)

class VillageCache(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    town = db.Column(db.String(50))
    village = db.Column(db.String(50))
    data_type = db.Column(db.String(30))
    data_json = db.Column(db.Text)
    data_count = db.Column(db.Integer, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class BotKnowledge(db.Model):
    id = db.Column(db.Integer, db.Sequence('bot_knowledge_id_seq'), primary_key=True)
    topic = db.Column(db.String(100))
    content = db.Column(db.Text)
    source_bot = db.Column(db.String(30))
    useful_count = db.Column(db.Integer, default=1)
    created_at = db.Column(db.DateTime, default=datetime.now)

class BotFeedback(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    bot_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    is_positive = db.Column(db.Boolean, nullable=False)
    memo_id = db.Column(db.Integer, db.ForeignKey('tong_bot_memo.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

class LegalPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    author_name = db.Column(db.String(50), default='익명')
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    answer = db.Column(db.Text)
    comments = db.Column(db.Text)
    answered_at = db.Column(db.DateTime)
    fee = db.Column(db.Integer)
    travel_allowance = db.Column(db.Integer)
    is_public = db.Column(db.Boolean, default=False)
    ai_score = db.Column(db.Integer, default=0)
    ai_reason = db.Column(db.Text)
    status = db.Column(db.String(20), default='pending')
    labor_approved = db.Column(db.Boolean, default=False)
    file_path = db.Column(db.String(500))
    link = db.Column(db.String(500))
    viewed_at = db.Column(db.DateTime)
    flagged_decision_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)

class LegalAppointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    date = db.Column(db.Date, nullable=False)
    time_slot = db.Column(db.String(20), nullable=False)
    location = db.Column(db.String(200))
    content = db.Column(db.Text)
    status = db.Column(db.String(20), default='pending')
    fee = db.Column(db.Integer)
    travel_allowance = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.now)
    approved_at = db.Column(db.DateTime)
    approved_by = db.Column(db.Integer, db.ForeignKey('user.id'))

class LawyerSchedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    day_of_week = db.Column(db.Integer, nullable=False)
    is_available = db.Column(db.Boolean, default=True)
    start_hour = db.Column(db.Integer, default=10)
    end_hour = db.Column(db.Integer, default=16)
    slot_hours = db.Column(db.Integer, default=2)
    created_at = db.Column(db.DateTime, default=datetime.now)

class GoogleCalendarConfig(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    service_account_json = db.Column(db.Text)
    calendar_id = db.Column(db.String(200))
    is_connected = db.Column(db.Boolean, default=False)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class PsychoPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    author_name = db.Column(db.String(50), default='익명')
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    answer = db.Column(db.Text)
    comments = db.Column(db.Text)
    answered_at = db.Column(db.DateTime)
    fee = db.Column(db.Integer)
    travel_allowance = db.Column(db.Integer)
    is_public = db.Column(db.Boolean, default=False)
    ai_score = db.Column(db.Integer, default=0)
    ai_reason = db.Column(db.Text)
    status = db.Column(db.String(20), default='pending')
    flagged_decision_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)
    file_path = db.Column(db.String(500), nullable=True)
    viewed_at = db.Column(db.DateTime, nullable=True)

class PsychoAppointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    date = db.Column(db.Date, nullable=False)
    time_slot = db.Column(db.String(20), nullable=False)
    location = db.Column(db.String(200))
    content = db.Column(db.Text)
    status = db.Column(db.String(20), default='pending')
    fee = db.Column(db.Integer)
    travel_allowance = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.now)
    approved_at = db.Column(db.DateTime)
    approved_by = db.Column(db.Integer, db.ForeignKey('user.id'))

class PsychoDoctorSchedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    day_of_week = db.Column(db.Integer, nullable=False)
    is_available = db.Column(db.Boolean, default=True)
    start_hour = db.Column(db.Integer, default=10)
    end_hour = db.Column(db.Integer, default=16)
    slot_hours = db.Column(db.Integer, default=2)
    created_at = db.Column(db.DateTime, default=datetime.now)

class PsychoGoogleCalendarConfig(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    service_account_json = db.Column(db.Text)
    calendar_id = db.Column(db.String(200))
    is_connected = db.Column(db.Boolean, default=False)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class FriendGroup(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

class PostVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote_type = db.Column(db.String(10))  # 'like' or 'dislike'
    created_at = db.Column(db.DateTime, default=datetime.now)

class Friend(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    requester_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    group_id = db.Column(db.Integer, db.ForeignKey('friend_group.id'), nullable=True)
    status = db.Column(db.String(20), default='pending')  # pending, accepted, rejected
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now)

class RampApplication(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    location = db.Column(db.String(200), nullable=False)
    photo_path = db.Column(db.String(300))
    step_height = db.Column(db.String(50), nullable=False)
    ownership = db.Column(db.String(20), nullable=False)
    agree_removal = db.Column(db.Boolean, default=False)
    agree_damage = db.Column(db.Boolean, default=False)
    signed_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.now)


class RampVolunteer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.now)


class SiteSetting(db.Model):
    __tablename__ = 'site_setting'
    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.Text)


class AiKnowledge(db.Model):
    __tablename__ = 'ai_knowledge'
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.Text, nullable=False)
    answer = db.Column(db.Text, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class VillageEvent(db.Model):
    __tablename__ = 'village_event'
    id = db.Column(db.Integer, primary_key=True)
    myeon = db.Column(db.String(20))
    ri = db.Column(db.String(20))
    title = db.Column(db.String(200), nullable=False)
    event_type = db.Column(db.String(20), default='meeting')  # meeting, activity
    meeting_category = db.Column(db.String(20), default='gathering')  # gathering(간담회), conference(컨퍼런스)
    meeting_mode = db.Column(db.String(20), default='')  # online(온라인), offline(오프라인), hybrid(온오프라인) — 간담회용
    description = db.Column(db.Text)
    location = db.Column(db.String(200))
    video_url = db.Column(db.String(500))
    event_date = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='upcoming')  # upcoming, ongoing, completed, afterparty
    chat_close_date = db.Column(db.DateTime)  # 채팅방 종료 예정일 (답변 완료 후 +10일)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class VillageEventAttendee(db.Model):
    __tablename__ = 'village_event_attendee'
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('village_event.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    email = db.Column(db.String(100))
    name = db.Column(db.String(50))
    consented = db.Column(db.Boolean, default=False)
    mobile_helper = db.Column(db.String(10))  # 지원(도우미 자원) / 필요(도우미 요청) / None
    role = db.Column(db.String(50))
    status = db.Column(db.String(20), default='pending')  # pending, confirmed, attended, absent
    last_ping = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)

class VillageEventChat(db.Model):
    __tablename__ = 'village_event_chat'
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('village_event.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    author = db.Column(db.String(50))
    message = db.Column(db.Text, nullable=False)
    msg_type = db.Column(db.String(10), default='')  # question(질문), opinion(의견), ''(일반)
    like_count = db.Column(db.Integer, default=0)    # 동의(좋아요)
    dislike_count = db.Column(db.Integer, default=0) # 별로예요
    answer = db.Column(db.Text)                      # 발표자/마을지기 답변
    answered_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    answered_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)

class VillageEventChatVote(db.Model):
    __tablename__ = 'village_event_chat_vote'
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.Integer, db.ForeignKey('village_event_chat.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote = db.Column(db.String(10), nullable=False)  # like / dislike
    created_at = db.Column(db.DateTime, default=datetime.now)

class VillageEventFile(db.Model):
    __tablename__ = 'village_event_file'
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('village_event.id'), nullable=False)
    uploader_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    uploader_name = db.Column(db.String(50))
    filename = db.Column(db.String(255), nullable=False)  # 표시용 원본 파일명
    file_path = db.Column(db.String(500), nullable=False) # 저장된 URL 경로
    file_size = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.now)

class VillagePage(db.Model):
    __tablename__ = 'village_page'
    id = db.Column(db.Integer, primary_key=True)
    myeon = db.Column(db.String(20), nullable=False)
    ri = db.Column(db.String(20), nullable=False)
    title = db.Column(db.String(200))
    content = db.Column(db.Text)
    visibility = db.Column(db.String(20), default='members')  # off, members, public
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
class VillageWish(db.Model):
    __tablename__ = 'village_wish'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    content = db.Column(db.Text, nullable=False)
    village_ri = db.Column(db.String(30))
    status = db.Column(db.String(20), default='pending')
    reply = db.Column(db.Text)
    replied_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class VillageBroadcast(db.Model):
    __tablename__ = 'village_broadcast'
    id = db.Column(db.Integer, primary_key=True)
    myeon = db.Column(db.String(50), nullable=False)
    ri = db.Column(db.String(50), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    subject = db.Column(db.String(200), default='')
    content = db.Column(db.Text, nullable=False)
    attachment = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.now)

class VillagePlaceCategory(db.Model):
    """마을지기 홍보 지도 자유 카테고리"""
    __tablename__ = 'village_place_category'
    id = db.Column(db.Integer, primary_key=True)
    myeon = db.Column(db.String(20))
    ri = db.Column(db.String(20))
    name = db.Column(db.String(100), nullable=False)
    icon = db.Column(db.String(10), default='📍')  # 이모지
    color = db.Column(db.String(20), default='#6c757d')
    sort_order = db.Column(db.Integer, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)


class VillagePlace(db.Model):
    """마을지기 홍보 지도 장소/건물 (회원 제안 → 마을지기 승인)"""
    __tablename__ = 'village_place'
    id = db.Column(db.Integer, primary_key=True)
    myeon = db.Column(db.String(20))
    ri = db.Column(db.String(20))
    category_id = db.Column(db.Integer, db.ForeignKey('village_place_category.id'), nullable=True)
    name = db.Column(db.String(200), nullable=False)
    address = db.Column(db.String(300))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    description = db.Column(db.Text)   # 소개
    story = db.Column(db.Text)         # 이야기/역사
    open_hr = db.Column(db.String(100))
    tel = db.Column(db.String(30))
    website = db.Column(db.String(300))
    media = db.Column(db.Text, default='[]')  # JSON: [{"type":"image|video","url":"..."}]
    tags = db.Column(db.String(300), default='')
    status = db.Column(db.String(20), default='pending')  # pending, approved, rejected, closed
    submitted_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    approved_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    category = db.relationship('VillagePlaceCategory', foreign_keys=[category_id])


class VillagePlaceReport(db.Model):
    """마을지도 장소 방문/정보 보고 (기존 FacilityReport와 분리)"""
    __tablename__ = 'village_place_report'
    id = db.Column(db.Integer, primary_key=True)
    place_id = db.Column(db.Integer, db.ForeignKey('village_place.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    report_type = db.Column(db.String(20), nullable=False)  # confirm, fix, flag, memo
    comment = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)

    place = db.relationship('VillagePlace', backref='reports')
    user = db.relationship('User', backref='village_place_reports')


class ContentPermission(db.Model):
    __tablename__ = 'content_permission'
    id = db.Column(db.Integer, primary_key=True)
    share_id = db.Column(db.Integer, db.ForeignKey('share_report.id'), nullable=True)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=True)
    requester_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')
    message = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)
    responded_at = db.Column(db.DateTime)

class BlockedEmail(db.Model):
    __tablename__ = 'blocked_email'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), nullable=False, unique=True)
    reason = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.now)

class EmailRateLimit(db.Model):
    __tablename__ = 'email_rate_limit'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    sent_at = db.Column(db.DateTime, default=datetime.now)

class TempEmailVerify(db.Model):
    __tablename__ = 'temp_email_verify'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), nullable=False)
    token = db.Column(db.String(100), nullable=False, unique=True)
    redirect = db.Column(db.String(200), default='/legal/list')
    is_verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

class EmailLog(db.Model):
    """앱이 발송한 메일 기록 (관리자 메일함 확인용)."""
    __tablename__ = 'email_log'
    id = db.Column(db.Integer, primary_key=True)
    to_addr = db.Column(db.String(300), index=True)
    subject = db.Column(db.String(300))
    body = db.Column(db.Text)
    status = db.Column(db.String(20), default='sent')  # sent/failed/dev/not_configured
    error = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class MailSeen(db.Model):
    """POP3 수신함에서 확인한 메일 (새 메일 감지·알림·배지)."""
    __tablename__ = 'mail_seen'
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(300), unique=True, index=True, nullable=False)
    from_addr = db.Column(db.String(300))
    subject = db.Column(db.String(500))
    received_at = db.Column(db.String(100))
    priority = db.Column(db.Boolean, default=False)
    seen = db.Column(db.Boolean, default=False)
    ai_verdict = db.Column(db.String(20), default='')  # phishing|suspicious|safe
    ai_score = db.Column(db.Integer, default=0)
    ai_reason = db.Column(db.Text)
    ai_checked_at = db.Column(db.DateTime)
    notified_at = db.Column(db.DateTime)
    first_seen = db.Column(db.DateTime, default=datetime.now)


class MailArchive(db.Model):
    """POP3 삭제/중요보관 전 보관한 메일 원문."""
    __tablename__ = 'mail_archive'
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(300), index=True)
    kind = db.Column(db.String(20), default='deleted', index=True)  # deleted|important
    from_addr = db.Column(db.String(300))
    to_addr = db.Column(db.String(300))
    subject = db.Column(db.String(500))
    received_at = db.Column(db.String(100))
    body_text = db.Column(db.Text)
    body_html = db.Column(db.Text)
    message_id = db.Column(db.String(300))
    deleted_by = db.Column(db.Integer)
    deleted_at = db.Column(db.DateTime, default=datetime.now, index=True)

class GpsCalibration(db.Model):
    """GPS 보정 데이터: 마을(리) 단위로 누적 보정값 저장"""
    __tablename__ = 'gps_calibration'
    id = db.Column(db.Integer, primary_key=True)
    town = db.Column(db.String(50), nullable=False)
    village = db.Column(db.String(50), nullable=False)
    offset_lat = db.Column(db.Float, default=0)     # 위도 보정값 (누적 평균)
    offset_lon = db.Column(db.Float, default=0)     # 경도 보정값 (누적 평균)
    sample_count = db.Column(db.Integer, default=0) # 보정 횟수
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class SharedRoute(db.Model):
    __tablename__ = 'shared_route'
    id = db.Column(db.Integer, primary_key=True)
    from_name = db.Column(db.String(200), nullable=False)
    to_name = db.Column(db.String(200), nullable=False)
    from_lat = db.Column(db.Float)
    from_lng = db.Column(db.Float)
    to_lat = db.Column(db.Float)
    to_lng = db.Column(db.Float)
    steps = db.Column(db.Text)
    total_min = db.Column(db.Integer)
    distance_km = db.Column(db.Float)
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    source_schedule_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class ScheduleReminderLog(db.Model):
    __tablename__ = 'schedule_reminder_log'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    schedule_id = db.Column(db.Integer, db.ForeignKey('tong_bot_schedule.id'))
    memo_id = db.Column(db.Integer, nullable=True)
    kind = db.Column(db.String(10), default='schedule')  # schedule | memo
    occ_date = db.Column(db.String(20))
    title = db.Column(db.String(200))
    event_date = db.Column(db.DateTime)
    sent_at = db.Column(db.DateTime, default=datetime.now)
    seen = db.Column(db.Boolean, default=False)


class MessageReminderLog(db.Model):
    __tablename__ = 'message_reminder_log'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    message_id = db.Column(db.Integer, db.ForeignKey('message.id'))
    sender_name = db.Column(db.String(50))
    subject = db.Column(db.String(200))
    sent_at = db.Column(db.DateTime, default=datetime.now)
    seen = db.Column(db.Boolean, default=False)


class PushSubscription(db.Model):
    __tablename__ = 'push_subscription'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    endpoint = db.Column(db.Text, nullable=False)
    p256dh = db.Column(db.Text, nullable=False)
    auth = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


# ═══════════════════ EPUB (위치기반 콘텐츠 에디터) ═══════════════════

class EpubBook(db.Model):
    __tablename__ = "epub_book"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text, default="")
    layout_type = db.Column(db.String(30), default="newsletter")  # newsletter/guidebook/journal
    template_id = db.Column(db.Integer, db.ForeignKey("epub_template.id"), nullable=True)
    town = db.Column(db.String(50), default="")
    village = db.Column(db.String(50), default="")
    cover_image = db.Column(db.String(500), default="")
    status = db.Column(db.String(20), default="draft")  # draft/published
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    pages = db.relationship("EpubPage", backref="book", lazy="dynamic", cascade="all, delete-orphan")


class EpubPage(db.Model):
    __tablename__ = "epub_page"
    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("epub_book.id"), nullable=False)
    order_index = db.Column(db.Integer, default=0)
    title = db.Column(db.String(200), default="")
    content = db.Column(db.Text, default="")
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    media = db.relationship("EpubMedia", backref="page", lazy="dynamic", cascade="all, delete-orphan")


class EpubMedia(db.Model):
    __tablename__ = "epub_media"
    id = db.Column(db.Integer, primary_key=True)
    page_id = db.Column(db.Integer, db.ForeignKey("epub_page.id"), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    media_type = db.Column(db.String(20), default="image")  # image/video
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    caption = db.Column(db.String(500), default="")
    alt_text = db.Column(db.String(300), default="")
    order_index = db.Column(db.Integer, default=0)
    editor_state = db.Column(db.Text, nullable=True)  # JSON
    created_at = db.Column(db.DateTime, default=datetime.now)


class EpubTemplate(db.Model):
    __tablename__ = "epub_template"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, default="")
    layout_type = db.Column(db.String(30), default="newsletter")
    sections = db.Column(db.Text, default="[]")  # JSON array
    style_guide = db.Column(db.Text, default="{}")  # JSON object
    is_default = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class GuideSection(db.Model):
    __tablename__ = "guide_section"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, default="")
    icon = db.Column(db.String(50), default="")
    order_index = db.Column(db.Integer, default=0)
    parent_id = db.Column(db.Integer, db.ForeignKey("guide_section.id"), nullable=True)
    layout_type = db.Column(db.String(30), default="card")
    style_json = db.Column(db.Text, default="{}")
    language = db.Column(db.String(10), default="ko")
    status = db.Column(db.String(20), default="published")
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    children = db.relationship("GuideSection", backref=db.backref("parent", remote_side=[id]),
                               foreign_keys=[parent_id], order_by="GuideSection.order_index")

    def to_dict(self):
        return {
            "id": self.id, "title": self.title, "content": self.content,
            "icon": self.icon, "order_index": self.order_index, "parent_id": self.parent_id,
            "layout_type": self.layout_type, "style_json": __import__('json').loads(self.style_json or "{}"),
            "language": self.language, "status": self.status,
            "children": [c.to_dict() for c in self.children],
        }


class GuideTemplate(db.Model):
    __tablename__ = "guide_template"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, default="")
    html_content = db.Column(db.Text, default="")
    source_type = db.Column(db.String(30), default="manual")
    source_id = db.Column(db.Integer, nullable=True)
    layout_type = db.Column(db.String(30), default="card")
    style_guide = db.Column(db.Text, default="{}")
    preview_image = db.Column(db.String(500), default="")
    is_active = db.Column(db.Boolean, default=True)
    is_featured = db.Column(db.Boolean, default=False)
    use_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    def to_dict(self):
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "html_content": self.html_content, "source_type": self.source_type,
            "source_id": self.source_id, "layout_type": self.layout_type,
            "style_guide": __import__('json').loads(self.style_guide or "{}"),
            "preview_image": self.preview_image,
            "is_active": self.is_active, "is_featured": self.is_featured,
            "use_count": self.use_count,
            "created_at": self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else None,
        }

class DIDDocument(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    did = db.Column(db.String(200), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    public_key_jwk = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

class VerifiableCredential(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    vc_id = db.Column(db.String(200), unique=True, nullable=False)
    issuer_did = db.Column(db.String(200), nullable=False)
    subject_did = db.Column(db.String(200), nullable=False)
    subject_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    type = db.Column(db.String(100), default='ResidentCredential')
    vc_json = db.Column(db.Text, nullable=False)
    issued_at = db.Column(db.DateTime, default=datetime.now)
    revoked = db.Column(db.Boolean, default=False)

class QRSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(64), unique=True, nullable=False)
    issuer_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    subject_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    purpose = db.Column(db.String(50), default='issue_vc')
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.now)
    expires_at = db.Column(db.DateTime, nullable=False)


class FacilityReport(db.Model):
    """화장실 사용 보고 (가능/불가/메모)"""
    __tablename__ = 'facility_report'
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('public_facility.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    report_type = db.Column(db.String(20), nullable=False)  # verify, reject, memo
    comment = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)

    facility = db.relationship('PublicFacility', backref='reports')
    user = db.relationship('User', backref='facility_reports')


# ── 토론방 관련 모델 ──

class DiscussionRoom(db.Model):
    """토론방"""
    __tablename__ = 'discussion_room'
    id = db.Column(db.Integer, primary_key=True)
    topic = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='open')  # open, closed
    letter_root_id = db.Column(db.Integer, db.ForeignKey('message.id'), nullable=True)
    end_at = db.Column(db.DateTime, nullable=True)
    summary_text = db.Column(db.Text, default='')
    summary_confirmed = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    creator = db.relationship('User', backref='created_discussions')
    messages = db.relationship('DiscussionMessage', backref='room', lazy='dynamic')
    participants = db.relationship('DiscussionParticipant', backref='room', lazy='dynamic')


class DiscussionParticipant(db.Model):
    """토론방 참여자"""
    __tablename__ = 'discussion_participant'
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey('discussion_room.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    role = db.Column(db.String(20), default='member')  # creator, member
    invited_via = db.Column(db.String(20), default='friend_select')  # friend_select, link, thread
    joined_at = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship('User', backref='discussion_participations')

    __table_args__ = (
        db.UniqueConstraint('room_id', 'user_id', name='uq_discussion_participant'),
    )


class DiscussionMessage(db.Model):
    """토론 메시지 (이미지/파일 첨부 가능, 회신/답신 스레드)"""
    __tablename__ = 'discussion_message'
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey('discussion_room.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    content_type = db.Column(db.String(20), default='text')  # text, image, file
    reply_to_id = db.Column(db.Integer, db.ForeignKey('discussion_message.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship('User', backref='discussion_messages')
    replies = db.relationship('DiscussionMessage', backref=db.backref('parent', remote_side=[id]), lazy='dynamic')


class DiscussionVote(db.Model):
    """토론 메시지 좋아요/싫어요"""
    __tablename__ = 'discussion_vote'
    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.Integer, db.ForeignKey('discussion_message.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote = db.Column(db.String(10), nullable=False)  # like, dislike
    created_at = db.Column(db.DateTime, default=datetime.now)

    message = db.relationship('DiscussionMessage', backref='votes')

    __table_args__ = (
        db.UniqueConstraint('message_id', 'user_id', name='uq_discussion_vote'),
    )


class DiscussionProposal(db.Model):
    """토론 제안 (편지 스레드에서 토론 개설 제안)"""
    __tablename__ = 'discussion_proposal'
    id = db.Column(db.Integer, primary_key=True)
    thread_root_id = db.Column(db.Integer, db.ForeignKey('message.id'), nullable=False)
    proposed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    required_agree_count = db.Column(db.Integer, default=2)
    status = db.Column(db.String(20), default='voting')  # voting, approved, rejected, expired
    voting_end_at = db.Column(db.DateTime, nullable=True)
    room_id = db.Column(db.Integer, db.ForeignKey('discussion_room.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    proposer = db.relationship('User', backref='discussion_proposals')
    thread_root = db.relationship('Message', backref='discussion_proposals')
    room = db.relationship('DiscussionRoom', backref='proposal')


class DiscussionProposalVote(db.Model):
    """토론 제안 투표"""
    __tablename__ = 'discussion_proposal_vote'
    id = db.Column(db.Integer, primary_key=True)
    proposal_id = db.Column(db.Integer, db.ForeignKey('discussion_proposal.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    vote = db.Column(db.String(10), nullable=False)  # agree, disagree
    created_at = db.Column(db.DateTime, default=datetime.now)

    proposal = db.relationship('DiscussionProposal', backref='votes')

    __table_args__ = (
        db.UniqueConstraint('proposal_id', 'user_id', name='uq_discussion_proposal_vote'),
    )


class LaonRateLimit(db.Model):
    """라온 쓰기 API 레이트리밋 (워커 간 공유용 DB 카운터)"""
    __tablename__ = 'laon_rate_limit'
    id = db.Column(db.Integer, primary_key=True)
    rkey = db.Column(db.String(160), unique=True, nullable=False)
    window_start = db.Column(db.DateTime, nullable=False)
    cnt = db.Column(db.Integer, default=0)


class LaonMemberToken(db.Model):
    """라온 연동용 회원별 토큰 (회원 1명 = 토큰 1개, 재발급 시 기존 토큰 무효화)"""
    __tablename__ = 'laon_member_token'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    nonce = db.Column(db.String(64), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, index=True)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class NewsSource(db.Model):
    """뉴스 수집 소스 (관리자 화면에서 추가/삭제)"""
    __tablename__ = 'news_source'
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), default='world')  # world | local | official | kr_yp
    name = db.Column(db.String(100), nullable=False)
    domain = db.Column(db.String(200), default='')
    q = db.Column(db.String(200), default='')          # 추가 검색어
    lang = db.Column(db.String(10), default='en')
    max_items = db.Column(db.Integer, default=5)
    category = db.Column(db.String(50), default='')
    region_filter = db.Column(db.Boolean, default=True)
    verify_date = db.Column(db.Boolean, default=False)
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


# ---------------------------------------------------------------------------
# 모바일 앱(/api/app/*) 전용 테이블
# ---------------------------------------------------------------------------

class AppRouteActual(db.Model):
    """앱 출발/도착 체크인 실측 (계획 경로 1건당 1행)"""
    __tablename__ = 'route_actual'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('tong_bot_schedule.id', ondelete='SET NULL'), nullable=True, index=True)
    route_kind = db.Column(db.String(20), default='move')  # move | return
    depart_at = db.Column(db.DateTime, nullable=True)
    arrive_at = db.Column(db.DateTime, nullable=True)
    duration_min = db.Column(db.Integer, nullable=True)
    depart_lat = db.Column(db.Float, nullable=True)
    depart_lng = db.Column(db.Float, nullable=True)
    arrive_lat = db.Column(db.Float, nullable=True)
    arrive_lng = db.Column(db.Float, nullable=True)
    transfers = db.Column(db.Integer, nullable=True)
    walk_min = db.Column(db.Integer, nullable=True)
    wait_min = db.Column(db.Integer, nullable=True)
    source = db.Column(db.String(20), default='checkin')  # checkin | manual
    memo = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class AppTripSummary(db.Model):
    """앱이 업로드한 이동 요약 (6개월 보관, 좌표는 출발/도착 중심)"""
    __tablename__ = 'trip_summary'
    id = db.Column(db.Integer, primary_key=True)
    user_ref = db.Column(db.String(64), nullable=False, index=True)  # 익명 HMAC (user_id 원문 미저장)
    plan_id = db.Column(db.Integer, nullable=True, index=True)
    route_kind = db.Column(db.String(20), default='move')
    start_at = db.Column(db.DateTime, nullable=False)
    end_at = db.Column(db.DateTime, nullable=True)
    duration_min = db.Column(db.Integer, nullable=False, default=0)
    depart_lat = db.Column(db.Float, nullable=True)
    depart_lng = db.Column(db.Float, nullable=True)
    arrive_lat = db.Column(db.Float, nullable=True)
    arrive_lng = db.Column(db.Float, nullable=True)
    transfers = db.Column(db.Integer, nullable=True)
    walk_min = db.Column(db.Integer, nullable=True)
    wait_min = db.Column(db.Integer, nullable=True)
    quality = db.Column(db.Integer, default=0)
    segment_key = db.Column(db.String(80), nullable=True, index=True)
    polyline_simplified = db.Column(db.Text, nullable=True)  # JSON [[lat,lng], ...] 단순화
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class AppRouteStat(db.Model):
    """익명 구간 통계 (요일·시간대별 소요시간 분포). 장기 보관"""
    __tablename__ = 'route_stat'
    id = db.Column(db.Integer, primary_key=True)
    segment_key = db.Column(db.String(80), nullable=False, index=True)
    dow = db.Column(db.Integer, nullable=False, default=0)  # 0=월 ... 6=일
    hour_bucket = db.Column(db.Integer, nullable=False, default=0)  # 0~23
    median_min = db.Column(db.Integer, nullable=True)
    p25 = db.Column(db.Integer, nullable=True)
    p75 = db.Column(db.Integer, nullable=True)
    samples = db.Column(db.Integer, default=0)
    __table_args__ = (
        db.UniqueConstraint('segment_key', 'dow', 'hour_bucket', name='uq_route_stat_segment_dow_hour'),
    )


class AppRecommendation(db.Model):
    """추천 후보 스냅샷 (plan_id 최신 1건 유지)"""
    __tablename__ = 'recommendation'
    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, nullable=False, index=True)
    options_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class AppDevice(db.Model):
    """앱 푸시 토큰 (APNs/FCM)"""
    __tablename__ = 'app_device'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    platform = db.Column(db.String(16), default='ios')  # ios | android
    push_token = db.Column(db.String(512), nullable=False, unique=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class AppConsent(db.Model):
    """앱 위치정보/통계 동의 이력"""
    __tablename__ = 'app_consent'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    location = db.Column(db.Boolean, default=False)
    background = db.Column(db.Boolean, default=False)
    aggregate_use = db.Column(db.Boolean, default=False)
    version = db.Column(db.String(20), default='1.0')
    created_at = db.Column(db.DateTime, default=datetime.now)


class AppLoginAttempt(db.Model):
    """앱 로그인 실패 제한 (이메일/IP 원문 대신 해시만 저장)"""
    __tablename__ = 'app_login_attempt'
    id = db.Column(db.Integer, primary_key=True)
    email_hash = db.Column(db.String(64), nullable=False, index=True)
    ip_hash = db.Column(db.String(64), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class RouteCache(db.Model):
    """경로 API 결과 영구 캐시 (좌표 반올림 + 시간 버킷)"""
    __tablename__ = 'route_cache'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(120), unique=True, nullable=False, index=True)
    steps_json = db.Column(db.Text, default='[]')
    total_min = db.Column(db.Integer, default=0)
    distance_km = db.Column(db.Float, default=0)
    provider = db.Column(db.String(20), default='')
    created_at = db.Column(db.DateTime, default=datetime.now)


class ApiUsage(db.Model):
    """제공자별 일일 호출 수"""
    __tablename__ = 'api_usage'
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), nullable=False, index=True)
    provider = db.Column(db.String(20), nullable=False, index=True)
    count = db.Column(db.Integer, default=0)
    __table_args__ = (db.UniqueConstraint('day', 'provider', name='uq_api_usage_day_provider'),)


class ProviderHealth(db.Model):
    """경로 제공자 상태 (성공/실패 횟수, 마지막 오류)"""
    __tablename__ = 'provider_health'
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(20), unique=True, nullable=False)
    ok_count = db.Column(db.Integer, default=0)
    fail_count = db.Column(db.Integer, default=0)
    last_ok_at = db.Column(db.DateTime)
    last_fail_at = db.Column(db.DateTime)
    last_error = db.Column(db.String(200), default='')


class PublicDataCache(db.Model):
    """공공데이터 API 응답 캐시 (양평군 버스정보 등)"""
    __tablename__ = 'public_data_cache'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(120), unique=True, nullable=False, index=True)
    payload = db.Column(db.Text, default='')
    fetched_at = db.Column(db.DateTime, default=datetime.now)


class RouteEval(db.Model):
    """경로 제공자 비교 검증 결과 (하네스)"""
    __tablename__ = 'route_eval'
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.String(40), index=True)
    from_name = db.Column(db.String(100), default='')
    to_name = db.Column(db.String(100), default='')
    provider = db.Column(db.String(20), index=True)
    total_min = db.Column(db.Integer, default=0)
    transfers = db.Column(db.Integer, default=0)
    walk_min = db.Column(db.Integer, default=0)
    distance_km = db.Column(db.Float, default=0)
    estimated = db.Column(db.Boolean, default=False)
    ok = db.Column(db.Boolean, default=False)
    error = db.Column(db.String(200), default='')
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class BusStopMap(db.Model):
    """TAGO 정밀 도착용 정류장 매핑 (cityCode + nodeId)"""
    __tablename__ = 'bus_stop_map'
    id = db.Column(db.Integer, primary_key=True)
    city_code = db.Column(db.String(10), nullable=False, index=True)
    node_id = db.Column(db.String(30), nullable=False, index=True)
    name = db.Column(db.String(100), default='', index=True)
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    __table_args__ = (db.UniqueConstraint('city_code', 'node_id', name='uq_bus_stop_map'),)


class RouteActual(db.Model):
    """사용자가 실제로 이동한 기록 (경로 개선 반영용)"""
    __tablename__ = 'route_track'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    schedule_id = db.Column(db.Integer, nullable=True, index=True)
    from_name = db.Column(db.String(100), default='')
    to_name = db.Column(db.String(100), default='')
    from_lat = db.Column(db.Float)
    from_lng = db.Column(db.Float)
    to_lat = db.Column(db.Float)
    to_lng = db.Column(db.Float)
    started_at = db.Column(db.DateTime, default=datetime.now)
    ended_at = db.Column(db.DateTime, nullable=True)
    duration_min = db.Column(db.Integer, default=0)
    distance_km = db.Column(db.Float, default=0)
    points_json = db.Column(db.Text, default='[]')
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

class TransitStopGeo(db.Model):
    """양평 버스 시간표 경유지 좌표 (자체 경로엔진용)"""
    __tablename__ = 'transit_stop_geo'
    id = db.Column(db.Integer, primary_key=True)
    name_key = db.Column(db.String(100), nullable=False, unique=True, index=True)
    name = db.Column(db.String(100), default='')
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)
    source = db.Column(db.String(20), default='')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class UserRoutePref(db.Model):
    """회원별 경로 추천 설정 (도보 한도·자전거·수단 선호 순서)"""
    __tablename__ = 'user_route_pref'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, unique=True, index=True)
    walk_max_min = db.Column(db.Integer, default=10)
    bike_enabled = db.Column(db.Boolean, default=False)
    bike_brands = db.Column(db.Text, default='[]')
    mode_order = db.Column(db.Text, default='["버스","지하철","택시"]')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class GbisRoute(db.Model):
    """경기도 버스노선 (GBIS busrouteservice)"""
    __tablename__ = 'gbis_route'
    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.String(20), nullable=False, unique=True, index=True)
    route_name = db.Column(db.String(40), default='', index=True)
    route_type = db.Column(db.String(40), default='')
    start_name = db.Column(db.String(80), default='')
    end_name = db.Column(db.String(80), default='')
    region = db.Column(db.String(40), default='')
    admin = db.Column(db.String(60), default='')
    first_time = db.Column(db.String(10), default='')
    last_time = db.Column(db.String(10), default='')
    peak_alloc = db.Column(db.Integer, default=0)
    company = db.Column(db.String(60), default='')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class GbisRouteStop(db.Model):
    """GBIS 노선 경유 정류소 (순번·좌표)"""
    __tablename__ = 'gbis_route_stop'
    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.String(20), nullable=False, index=True)
    seq = db.Column(db.Integer, default=0)
    station_id = db.Column(db.String(20), default='', index=True)
    name = db.Column(db.String(100), default='', index=True)
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    __table_args__ = (db.UniqueConstraint('route_id', 'seq', name='uq_gbis_route_stop'),)


class AppAccessLog(db.Model):
    """사이트 접속 로그 — 관리자 사용량 모니터링 (90일 보관)"""
    __tablename__ = 'app_access_log'
    id = db.Column(db.BigInteger, primary_key=True)
    user_id = db.Column(db.BigInteger, index=True)
    ip = db.Column(db.String(64), index=True)
    method = db.Column(db.String(8), default='')
    path = db.Column(db.String(200), default='', index=True)
    status = db.Column(db.Integer, default=0)
    ua = db.Column(db.String(300), default='')
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class IpGeoCache(db.Model):
    """IP 접속 지역 캐시 (ip-api.com, 7일)"""
    __tablename__ = 'ip_geo_cache'
    id = db.Column(db.BigInteger, primary_key=True)
    ip = db.Column(db.String(64), unique=True, index=True)
    country = db.Column(db.String(80), default='')
    region = db.Column(db.String(80), default='')
    city = db.Column(db.String(80), default='')
    org = db.Column(db.String(120), default='')
    timezone = db.Column(db.String(64), default='')
    updated_at = db.Column(db.DateTime, default=datetime.now, index=True)


# ------------------------------------------------------------
# 조국혁신당 여주·양평 통합로그인 연결용 (unocum ↔ rbk 공유 DB)
# ------------------------------------------------------------
class JogukAccount(db.Model):
    """조국혁신당 여주·양평 당원게시판 계정 (통합회원 연결)"""
    __tablename__ = 'joguk_account'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    notify_board = db.Column(db.Boolean, default=True)
    notify_email = db.Column(db.Boolean, default=False)
    notify_phone = db.Column(db.Boolean, default=False)
    verified_email = db.Column(db.String(200), default='')
    verification_note = db.Column(db.String(300), default='')
    status = db.Column(db.String(20), default='pending', index=True)
    email_verified = db.Column(db.Boolean, default=False)
    profile_submitted = db.Column(db.Boolean, default=True)
    integration_requested = db.Column(db.Boolean, default=False)
    must_change_password = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    verified_at = db.Column(db.DateTime)
    approved_at = db.Column(db.DateTime)
    approved_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    approved_note = db.Column(db.String(200), default='')


class JogukConsent(db.Model):
    """조국혁신당 통합로그인/가입 동의 기록"""
    __tablename__ = 'joguk_consent'
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), default='signup', index=True)
    account_id = db.Column(db.Integer, nullable=True, index=True)
    comment_id = db.Column(db.Integer, nullable=True, index=True)
    version = db.Column(db.String(20), default='2026-11-23')
    items = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)


class JogukSsoToken(db.Model):
    """함께사는양평 ↔ 조국혁신당 1회용 통합로그인 토큰"""
    __tablename__ = 'joguk_sso_token'
    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    direction = db.Column(db.String(20), nullable=False)
    next_url = db.Column(db.String(500), default='')
    expires_at = db.Column(db.DateTime)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now)
