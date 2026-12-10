"""이메일 발송 점검 (서버/로컬 공용).

- .env의 SMTP 설정(비밀번호 마스킹)
- DEV_MODE 여부 (1이면 실제 발송 안 함)
- 최근 발송 로그(email_log)의 status/error
- SMTP 접속·로그인 테스트 (기본은 발송하지 않음)
- --send 주소 를 주면 실제 테스트 메일 1통 발송

실행:
  docker exec -i -w /yp_project yp_flask python scripts/check_email_delivery.py
  docker exec -i -w /yp_project yp_flask python scripts/check_email_delivery.py --send 내메일@example.com
"""
import argparse
import os
import re
import smtplib
import socket
import ssl
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from run import app  # noqa: E402
from models import EmailLog  # noqa: E402


def mask(value):
    return '***' if value else '(없음)'


def show_env_file():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')
    print("== .env (SMTP 관련) ==")
    if not os.path.exists(path):
        print("  .env 파일이 없습니다:", path)
        return
    found = False
    with open(path, encoding='utf-8', errors='ignore') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            key = s.split('=', 1)[0]
            if key.startswith(('SMTP_', 'MAIL_FROM', 'DEV_MODE', 'POP3_')):
                found = True
                val = s.split('=', 1)[1] if '=' in s else ''
                if 'PASSWORD' in key:
                    val = mask(val)
                print(f"  {key}={val}")
    if not found:
        print("  SMTP 관련 설정이 없습니다.")


def smtp_login_test(cfg):
    host = cfg.get('SMTP_HOST')
    port = int(cfg.get('SMTP_PORT', 587))
    user = cfg.get('SMTP_USERNAME')
    pw = cfg.get('SMTP_PASSWORD')
    print("== SMTP 접속 테스트 ==")
    print(f"  host={host} port={port} user={mask(user)}")
    if not host or not user or not pw:
        print("  ⚠ SMTP_HOST/USERNAME/PASSWORD 중 비어 있는 값이 있습니다.")
        return False
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        print("  DNS:", infos[0][4][0])
    except Exception as e:  # noqa: BLE001
        print("  ❌ DNS 실패:", e)
        return False

    server = None
    try:
        if port == 465:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            server = smtplib.SMTP_SSL(host, port, timeout=10, context=ctx)
        else:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            if hasattr(ssl, 'OP_LEGACY_SERVER_CONNECT'):
                ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
            ctx.minimum_version = ssl.TLSVersion.TLSv1
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            ctx.set_ciphers('DEFAULT:@SECLEVEL=0')
            server = smtplib.SMTP(host, port, timeout=10)
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
        server.login(user, pw)
        print("  ✅ SMTP 접속·로그인 성공")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  ❌ SMTP 실패: {type(e).__name__}: {e}")
        return False
    finally:
        try:
            if server:
                server.quit()
        except Exception:  # noqa: BLE001
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--send', metavar='TO', help='테스트 메일을 실제 발송할 주소')
    args = ap.parse_args()

    with app.app_context():
        import services.email_service as es
        cfg = app.config

        show_env_file()
        print("== 앱 설정 ==")
        print(f"  SMTP_HOST={cfg.get('SMTP_HOST')}")
        print(f"  SMTP_PORT={cfg.get('SMTP_PORT')}")
        print(f"  SMTP_USERNAME={mask(cfg.get('SMTP_USERNAME'))}")
        print(f"  MAIL_FROM={cfg.get('MAIL_FROM')}")
        print(f"  DEV_MODE(모듈)={es._DEV_MODE}  (True면 실제 발송 안 함)")
        print(f"  DEV_MODE(env)={os.environ.get('DEV_MODE')}")

        print("== 최근 발송 로그 (email_log) ==")
        rows = EmailLog.query.order_by(EmailLog.id.desc()).limit(10).all()
        if not rows:
            print("  기록 없음")
        for r in rows:
            print(f"  #{r.id} {r.to_addr} | {r.status} | {r.created_at} | {(r.error or '')[:160]}")

        smtp_login_test(cfg)

        if args.send and not re.match(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$', args.send):
            print("== 테스트 메일 발송 ==")
            print(f"  ⚠ 유효한 이메일 주소가 아닙니다: {args.send!r}")
            print("    예시 문구가 아니라 실제 주소를 넣어 주세요. (예: --send laon.cafe@gmail.com)")
        elif args.send:
            print("== 테스트 메일 발송 ==")
            ok = es.EmailService.send(
                args.send,
                '[함께사는양평] 메일 발송 점검',
                '이 메일은 서버 메일 발송 점검용 테스트 메일입니다.',
            )
            print("  결과:", "성공" if ok else "실패")


if __name__ == '__main__':
    main()
