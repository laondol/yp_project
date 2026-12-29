import os
from dotenv import load_dotenv

# Docker 컨테이너에서도 .env를 찾을 수 있도록 명시적 경로 지정
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
if os.path.exists(_env_path):
    load_dotenv(_env_path)
else:
    from dotenv import find_dotenv
    load_dotenv(find_dotenv())

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    SECRET_KEY = os.getenv('SECRET_KEY', 'fallback_dev_key')
    SQLALCHEMY_DATABASE_URI = os.getenv('DATABASE_URL', 'postgresql://yp_dev:yp_dev_pass_2026@postgres:5432/yp_local')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true'
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')
    ATTACHMENT_FOLDER = os.getenv(
        'ATTACHMENT_FOLDER',
        os.path.join(BASE_DIR, 'private_uploads', 'general_files'),
    )
    MAX_ATTACHMENT_MB = int(os.getenv('MAX_ATTACHMENT_MB', '50'))
    NAS_ONLY_ATTACHMENT_MB = int(os.getenv('NAS_ONLY_ATTACHMENT_MB', '10'))
    LOCAL_ATTACHMENT_RETENTION_DAYS = int(os.getenv('LOCAL_ATTACHMENT_RETENTION_DAYS', '30'))
    MAX_CONTENT_LENGTH = None  # 전역 제한 없음. /api/upload/file은 MAX_ATTACHMENT_MB로 제한
    JUSO_API_KEY = os.getenv('JUSO_API_KEY', '')
    DATA_GO_KR_API_KEY = os.getenv('DATA_GO_KR_API_KEY', '')
    TOUR_API_KEY = os.getenv('TOUR_API_KEY', '')
    BROUTER_URL = os.getenv('BROUTER_URL', 'https://brouter.de/brouter')
    BROUTER_PROFILE = os.getenv('BROUTER_PROFILE', 'trekking')
    GG_TRAFFIC_API_KEY = os.getenv('GG_TRAFFIC_API_KEY', '')
    GG_BUILDING_API_KEY = os.getenv('GG_BUILDING_API_KEY', '')
    ARCH_HUB_API_KEY = os.getenv('ARCH_HUB_API_KEY', '')
    SAFEMAP_API_KEY = os.getenv('SAFEMAP_API_KEY', '')
    GG_PUBLTOLT_API_KEY = os.getenv('GG_PUBLTOLT_API_KEY', '')
    EX_CONSTRUCTION_API_KEY = os.getenv('EX_CONSTRUCTION_API_KEY', '')
    # LLM 기본(Groq 전용): Gemini 사용 안 함 — .env의 GROQ_API_KEY 사용
    MOTIF_API_KEY = os.getenv('GROQ_API_KEY', '')
    MOTIF_BASE_URL = os.getenv('GROQ_BASE_URL', 'https://api.groq.com/openai/v1')
    GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
    GROQ_BASE_URL = os.getenv('GROQ_BASE_URL', 'https://api.groq.com/openai/v1')
    GROQ_MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')
    GROQ_VISION_MODEL = os.getenv('GROQ_VISION_MODEL', 'qwen/qwen3.8-27b')
    # 기능별 AI 라우팅: (모델, max_tokens)
    AI_ROUTES = {
        'general': ('openai/gpt-oss-120b', 2000),
        'judge_post': ('openai/gpt-oss-120b', 2000),
        'judge_comment': ('openai/gpt-oss-20b', 800),
        'moderate_image': ('qwen/qwen3.8-27b', 400),
        'news_translate': ('openai/gpt-oss-20b', 4000),
        'news_triage': ('openai/gpt-oss-20b', 800),
        'news_search': ('openai/gpt-oss-20b', 1500),
        'news_summary': ('openai/gpt-oss-20b', 1500),
        'news_clean': ('openai/gpt-oss-20b', 1500),
        'admin_ai': ('openai/gpt-oss-120b', 1024),
        'legal_ai': ('openai/gpt-oss-120b', 800),
        'village_ai': ('openai/gpt-oss-20b', 800),
        'discussion_ai': ('openai/gpt-oss-20b', 2000),
        'epub_ai': ('openai/gpt-oss-20b', 1000),
        'share_menu': ('openai/gpt-oss-20b', 500),
        'mail_translate': ('openai/gpt-oss-20b', 4000),
        'mail_phishing': ('openai/gpt-oss-20b', 800),
        'construction_ai': ('openai/gpt-oss-20b', 800),
        'bot_tip': ('openai/gpt-oss-20b', 150),
        'bot_chat': ('openai/gpt-oss-120b', 1024),
        'note_proofread': ('openai/gpt-oss-120b', 10000),
        'note_polish': ('openai/gpt-oss-120b', 10000),
    }
    OPENWEATHER_API_KEY = os.getenv('OPENWEATHER_API_KEY', '')

    # 외부 FTP 저장소 (이중저장: 서버 primary + ipDisk backup)
    FTP_ENABLED = os.getenv('FTP_ENABLED', 'false').lower() == 'true'
    FTP_HOST = os.getenv('FTP_HOST', '')
    FTP_PORT = int(os.getenv('FTP_PORT', '21'))
    FTP_USER = os.getenv('FTP_USER', '')
    FTP_PASS = os.getenv('FTP_PASS', '')
    FTP_REMOTE_DIR = os.getenv('FTP_REMOTE_DIR', '/')
    FTP_USE_TLS = os.getenv('FTP_USE_TLS', 'false').lower() == 'true'
    FTP_PASSIVE_MIN = int(os.getenv('FTP_PASSIVE_MIN', '50000'))
    FTP_PASSIVE_MAX = int(os.getenv('FTP_PASSIVE_MAX', '50100'))

    # NAS SFTP 저장소 (SSH 키 인증 — SFTP 호스트/키가 있으면 FTP보다 우선 사용)
    SFTP_HOST = os.getenv('SFTP_HOST', '')
    SFTP_PORT = int(os.getenv('SFTP_PORT', '22'))
    SFTP_USER = os.getenv('SFTP_USER', '')
    SFTP_KEY_PATH = os.getenv('SFTP_KEY_PATH', '')
    SFTP_KEY_PASSPHRASE = os.getenv('SFTP_KEY_PASSPHRASE', '')
    SFTP_REMOTE_DIR = os.getenv('SFTP_REMOTE_DIR', os.getenv('FTP_REMOTE_DIR', '/HDD1/unocum'))
    SFTP_KNOWN_HOSTS = os.getenv('SFTP_KNOWN_HOSTS', '')

    # RAG 독립 서비스
    RAG_URL = os.getenv('RAG_URL', 'http://localhost:8001')
    RAG_API_KEY = os.getenv('RAG_API_KEY', '')
    SMTP_HOST = os.getenv('SMTP_HOST', 'email-smtp.ap-northeast-2.amazonaws.com')
    SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
    SMTP_USERNAME = os.getenv('SMTP_USERNAME', '')
    SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
    MAIL_FROM = os.getenv('MAIL_FROM', 'yp@unocum.kr')
    # 관리자 메일함(POP3) — admin@unocum.kr
    POP3_HOST = os.getenv('POP3_HOST', 'webmail.unocum.kr')
    POP3_PORT = int(os.getenv('POP3_PORT', '110'))
    POP3_USER = os.getenv('POP3_USER', os.getenv('SMTP_USERNAME', 'admin@unocum.kr'))
    POP3_PASSWORD = os.getenv('POP3_PASSWORD', os.getenv('SMTP_PASSWORD', ''))
    VAPID_PUBLIC_KEY = os.getenv('VAPID_PUBLIC_KEY', '')
    MAIL_ADMIN_KEYWORDS = os.getenv(
        'MAIL_ADMIN_KEYWORDS', '함께사는양평,조국혁신당,당원,지역위원회,unocum.kr')
    MAIL_ALERT_INTERVAL = int(os.getenv('MAIL_ALERT_INTERVAL', '180'))
    SITE_URL = os.getenv('SITE_URL', 'https://unocum.kr')
    UNOCUM_PUBLIC_BASE = os.getenv('UNOCUM_PUBLIC_BASE', 'https://unocum.kr')
    JOGUK_PUBLIC_BASE = os.getenv('JOGUK_PUBLIC_BASE', 'https://yyrbk.rwp.kr')

    # OAuth2
    KAKAO_REST_API_KEY = os.getenv('KAKAO_REST_API_KEY', '')
    KAKAO_JAVASCRIPT_KEY = os.getenv('KAKAO_JAVASCRIPT_KEY', '')
    NAVER_CLIENT_ID = os.getenv('NAVER_CLIENT_ID', '')
    NAVER_CLIENT_SECRET = os.getenv('NAVER_CLIENT_SECRET', '')
    NAVER_MAP_CLIENT_ID = os.getenv('NAVER_SEARCH_CLIENT_ID', '')
    NAVER_SEARCH_CLIENT_ID = os.getenv('NAVER_SEARCH_CLIENT_ID', '')
    NAVER_SEARCH_CLIENT_SECRET = os.getenv('NAVER_SEARCH_CLIENT_SECRET', '')
    GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '')
    GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '')

    GOOGLE_OAUTH = {
        'client_id': GOOGLE_CLIENT_ID,
        'client_secret': GOOGLE_CLIENT_SECRET,
    } if GOOGLE_CLIENT_ID else None

    KAKAO_OAUTH = {
        'client_id': KAKAO_REST_API_KEY,
    } if KAKAO_REST_API_KEY else None

    NAVER_OAUTH = {
        'client_id': NAVER_CLIENT_ID,
        'client_secret': NAVER_CLIENT_SECRET,
    } if NAVER_CLIENT_ID else None
    ODCLOUD_API_KEY = os.getenv('ODCLOUD_API_KEY', '')
    SEOUL_SUBWAY_API_KEY = os.getenv('SEOUL_SUBWAY_API_KEY', '')

    # 모바일 앱(/api/app/*) — Bearer JWT, 웹 세션과 분리
    # APP_JWT_SECRET 미설정 시 SECRET_KEY에서 파생(별도 .env 설정 권장)
    APP_JWT_SECRET = os.getenv('APP_JWT_SECRET', '')
    APP_JWT_DAYS = int(os.getenv('APP_JWT_DAYS', '30'))
    APP_LOGIN_MAX_FAILS = int(os.getenv('APP_LOGIN_MAX_FAILS', '5'))
    APP_LOGIN_WINDOW_MIN = int(os.getenv('APP_LOGIN_WINDOW_MIN', '15'))
    APP_TRIP_RETENTION_DAYS = int(os.getenv('APP_TRIP_RETENTION_DAYS', '180'))
