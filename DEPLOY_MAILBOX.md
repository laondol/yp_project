# 관리자 메일함 서버 배포 절차

## 1. 서버 접속

```bash
ssh ubuntu@3.38.80.64
cd /home/ubuntu/yp_project
```

## 2. 최신 코드 확인 (선택)

`deploy_mailbox.sh`가 내부에서 `deploy_server.sh`를 호출해
`origin/dev` 최신을 강제 반영합니다. 미리 확인하려면:

```bash
git fetch origin
git log --oneline -5 origin/dev
```

## 3. 원클릭 배포

```bash
bash deploy_mailbox.sh
```

이 스크립트가 자동으로 수행합니다.

1. **안전 배포** (`deploy_server.sh`)
   - `origin/dev` 최신으로 동기화
   - 변경 감지 / 프론트엔드 빌드
   - DB·dist 백업
   - 서비스 재기동 (`yp_flask`, `yp_scheduler`, `yp_moderation_worker`)
   - 실행 커밋 일치 확인, HTTP 검증, 실패 시 자동 롤백
2. **메일함 DB 반영** (`scripts/ensure_mailbox_db.sh`)
   - `email_log`, `mail_seen`, `mail_archive` 테이블 생성
   - `mail_archive.kind` 컬럼 추가
3. **배포 후 자동 점검**
   - POP3 계정/수신함 연결 확인
   - `email_log`, `mail_seen`, `mail_archive` 및 `kind` 컬럼 확인
   - `/admin/mailbox`, `/api/admin/inbox`, `/api/admin/inbox/status` 응답 확인

> **nginx 설정은 수정하지 않습니다.** 배포 스크립트는 `/etc/nginx`에 쓰지 않습니다.
> 기존 리버스 프록시(`location /`)를 그대로 사용하므로 `/admin/mailbox`도 자동으로 서비스됩니다.

## 4. 옵션

```bash
bash deploy_mailbox.sh --no-build       # 프론트 빌드 생략
bash deploy_mailbox.sh --force          # 변경 없어도 강제 배포(프론트 빌드 포함)
```

### nginx (수동 작업)

이 배포 스크립트는 `/etc/nginx`를 읽거나 쓰지 않습니다.

- 현재 nginx 설정 확인, 수동 변경, 문법 검사, 롤백 절차: **`nginx/README.md`**
- 예시 설정: `nginx/unocum.kr.conf.example` (자동 적용되지 않음)
- 기존 설정이 `location /` 로 Flask를 프록시하고 있으면 `/admin/mailbox` 는 **nginx 수정 없이** 동작합니다.

## 5. 확인

```bash
# 서비스
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'yp_flask|yp_scheduler'

# 메일함 테이블
docker exec -it yp_postgres psql -U yp_dev -d yp_local -c "\dt mail_*"

# HTTP
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5000/
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5000/admin/mailbox
```

브라우저:

1. `https://unocum.kr/admin` 관리자 로그인
2. 사이드바 **📬 관리자 메일함**
3. 상단 **관리** 메뉴의 **새 메일 배지** 확인

## 6. 문제 시

- 배포 로그: `logs/deploy_*.log`
- nginx: `sudo nginx -t`, `sudo systemctl status nginx`
- DB: `docker logs yp_flask --tail=100`
- 스케줄러: `docker logs yp_scheduler --tail=100 | grep -i MAIL`
- 롤백: `deploy_server.sh`가 실패 시 자동 롤백합니다.

## 7. 주의

- `.env`는 서버에만 있고 git에 포함되지 않습니다.
- POP3 설정은 `SMTP_USERNAME`/`SMTP_PASSWORD`가 있으면 자동으로 사용합니다.
  별도 계정이면 서버 `.env`에 아래를 추가하세요.
  ```
  POP3_HOST=webmail.unocum.kr
  POP3_PORT=110
  POP3_USER=admin@unocum.kr
  POP3_PASSWORD=...
  ```
- 새 메일 알림(웹 푸시)은 관리자가 브라우저에서 **알림 켜기**를 눌러야 동작합니다.
- `sim/`, 교통 시뮬레이션 코드는 이 배포에 포함되지 않습니다.
- DB 데이터는 서버 운영 DB를 그대로 사용합니다.
