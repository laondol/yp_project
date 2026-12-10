# nginx 설정 (수동 작업 전용)

이 디렉터리의 설정 파일은 **참고용**이며, 배포 스크립트가 자동으로 적용하지 않습니다.
nginx 작업은 **서버에서 직접** 진행하세요.

> 과거 nginx 설정을 자동으로 교체해 장애가 발생한 이력이 있어,
> 저장소/배포 스크립트는 `/etc/nginx`를 읽거나 쓰지 않습니다.

## 1. 현재 상태 확인 (변경 없음)

```bash
# 어떤 설정이 어떤 도메인/포트를 쓰는지 확인
sudo nginx -T | grep -nE "server_name|proxy_pass" | head -40

# 실제 적용되는 설정 파일 경로 (심볼릭 링크 확인)
readlink -f /etc/nginx/sites-enabled/yp_project

# 메일함 접근 확인 (302/403 은 로그인·권한 때문이며 정상)
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: unocum.kr" http://127.0.0.1/admin/mailbox
curl -s -o /dev/null -w "%{http_code}\n" https://unocum.kr/admin/mailbox
```

`location /` 가 Flask로 프록시되어 있으면 `/admin/mailbox` 는 **nginx 수정 없이** 동작합니다.

## 2. 정말 변경이 필요할 때만

```bash
# 1) 현재 파일 경로 확인 (symlink면 실제 파일을 백업)
TARGET="$(readlink -f /etc/nginx/sites-enabled/yp_project)"
echo "$TARGET"

# 2) 백업
sudo cp -a "$TARGET" "/root/nginx_backup_$(date +%Y%m%d_%H%M%S)"

# 3) 직접 편집 (예시 파일 참고)
sudo nano "$TARGET"

# 4) 문법 검사 — 실패하면 reload 하지 말 것
sudo nginx -t

# 5) 문법 검사가 OK일 때만 적용
sudo systemctl reload nginx
```

## 3. 문제가 생겼을 때 (즉시 롤백)

```bash
ls -lt /root/nginx_backup_* | head
sudo cp -a /root/nginx_backup_YYYYMMDD_HHMMSS "$(readlink -f /etc/nginx/sites-enabled/yp_project)"
sudo nginx -t && sudo systemctl reload nginx
```

## 4. 하지 말 것

- 로컬 저장소의 `nginx/*.conf` 를 서버로 그대로 복사하지 마세요.
  (도메인·인증서 경로·프록시 포트가 서버와 다를 수 있습니다)
- `nginx -t` 실패 상태에서 `reload`/`restart` 하지 마세요.
- 기존 `server_name`/`ssl_certificate`/`proxy_pass` 를 확인 없이 바꾸지 마세요.
- 설정 파일을 통째로 덮어쓰지 마세요. 필요한 `location` 만 추가하는 방식이 안전합니다.

## 5. 예시 파일

- `nginx/yp_project.conf` : 기존 참고 설정 (test.unocum.kr, upstream 8000)
- `nginx/unocum.kr.conf.example` : unocum.kr 기준 예시 (자동 적용 안 됨)

예시의 **upstream 포트(5000/8000)와 인증서 도메인**은 반드시 서버 실제 값으로 맞추세요.
