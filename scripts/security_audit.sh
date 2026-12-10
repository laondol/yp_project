#!/usr/bin/env bash
# ============================================================
# 서버 침입 흔적 수집 (읽기 전용)
#
# 실행 (서버, root):
#   sudo bash scripts/security_audit.sh
#
# 결과:
#   /root/security_audit_YYYYmmdd_HHMMSS.txt
#
# 주의:
#   - 아무것도 수정/삭제하지 않습니다.
#   - 비밀번호/개인키 원문은 출력하지 않습니다.
#   - 로그가 남아 있어야 원인 추적이 가능합니다. 삭제하지 마세요.
# ============================================================
set -u

PROJECT_DIR="${PROJECT_DIR:-/home/ubuntu/yp_project}"
OUT="/root/security_audit_$(date +%Y%m%d_%H%M%S).txt"
exec > >(tee "$OUT") 2>&1

section() { echo; echo "============================================================"; echo "## $*"; echo "============================================================"; }
run() { echo "\$ $*"; timeout 30 bash -c "$*" 2>&1 || echo "(실패/권한없음)"; }

echo "보고서: $OUT"
echo "생성시각: $(date '+%Y-%m-%d %H:%M:%S %Z')"

section "1. 기본 정보"
run "hostname; uptime; uname -a; date; id"
run "cat /etc/os-release | head -5"

section "2. SSH / SFTP 설정"
run "sshd -T 2>/dev/null | grep -iE '^(port|permitrootlogin|passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication|challengeresponseauthentication|allowusers|allowgroups|denyusers|subsystem|x11forwarding|permittunnel)'"
run "ls -l --time-style=long-iso /etc/ssh/sshd_config /etc/ssh/sshd_config.d/ 2>/dev/null"
run "grep -RniE 'sftp|match|allowusers|permitrootlogin|passwordauthentication' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/ 2>/dev/null | head -50"
run "systemctl status ssh --no-pager 2>/dev/null | head -15; ss -tlnp 2>/dev/null | grep ':22'"

section "3. 로그인 기록"
run "last -a -n 40"
run "lastb -a -n 40 2>/dev/null | head -40"
run "lastlog 2>/dev/null | tail -30"
run "journalctl -u ssh --since '14 days ago' --no-pager 2>/dev/null | grep -iE 'accepted|failed|invalid|session opened|disconnected' | tail -120"
run "grep -hiE 'accepted|failed password|invalid user|session opened' /var/log/auth.log* 2>/dev/null | tail -120"

section "4. 계정 / 권한"
run "awk -F: '\$3==0{print}' /etc/passwd"
run "getent passwd | awk -F: '\$3>=1000 && \$3<65534{print}'"
run "getent group sudo docker adm 2>/dev/null"
run "ls -l --time-style=long-iso /etc/passwd /etc/shadow /etc/group /etc/sudoers 2>/dev/null"
run "ls -l --time-style=long-iso /etc/sudoers.d/ 2>/dev/null; grep -R . /etc/sudoers.d/ 2>/dev/null | head -40"
run "sudo -n -l 2>/dev/null | head -30"

section "5. SSH 키 (지문만)"
run "find /root/.ssh /home/*/.ssh -maxdepth 1 -type f -printf '%TY-%Tm-%Td %TH:%TM %m %p\n' 2>/dev/null"
run "for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do [ -f \"\$f\" ] && { echo \"-- \$f\"; ssh-keygen -lf \"\$f\" 2>/dev/null; }; done"
run "grep -RhoE 'command=\"[^\"]*\"|from=\"[^\"]*\"' /root/.ssh /home/*/.ssh 2>/dev/null | head -20"

section "6. 크론 / systemd 지속성"
run "crontab -l 2>/dev/null; for u in \$(cut -d: -f1 /etc/passwd); do c=\$(crontab -u \$u -l 2>/dev/null); [ -n \"\$c\" ] && { echo \"-- \$u\"; echo \"\$c\"; }; done"
run "ls -l --time-style=long-iso /etc/cron.d /etc/cron.daily /etc/cron.hourly 2>/dev/null"
run "systemctl list-timers --all --no-pager 2>/dev/null | head -30"
run "find /etc/systemd/system -maxdepth 2 -type f -newermt '-30 days' -printf '%TY-%Tm-%Td %TH:%TM %p\n' 2>/dev/null | sort | tail -40"
run "systemctl list-units --type=service --state=running --no-pager 2>/dev/null | tail -40"

section "7. 방화벽 / 포트"
run "ss -tunlp"
run "nft list ruleset 2>/dev/null | head -120"
run "ufw status verbose 2>/dev/null"
run "iptables -S 2>/dev/null | head -80"

section "8. Docker"
run "docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}\t{{.CreatedAt}}' 2>/dev/null"
run "docker images --format 'table {{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.CreatedAt}}\t{{.Size}}' 2>/dev/null | head -30"
run "docker volume ls 2>/dev/null; docker network ls 2>/dev/null"
run "docker inspect yp_flask --format 'Privileged={{.HostConfig.Privileged}} Network={{.HostConfig.NetworkMode}} PID={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{json .Mounts}}' 2>/dev/null"
run "ls -l /var/run/docker.sock 2>/dev/null"
run "timeout 10 docker events --since 168h 2>/dev/null | tail -60"

section "9. 프로세스 / 임시파일"
run "ps auxf --sort=-%cpu | head -50"
run "ls -la /tmp /var/tmp /dev/shm 2>/dev/null | head -80"
run "find /tmp /var/tmp /dev/shm -maxdepth 2 -type f -newermt '-14 days' -printf '%TY-%Tm-%Td %TH:%TM %m %p\n' 2>/dev/null | sort | tail -40"

section "10. 프로젝트 파일 변경 / git 무결성"
run "ls -l --time-style=long-iso $PROJECT_DIR/.env $PROJECT_DIR/config.py $PROJECT_DIR/run.py 2>/dev/null"
run "find $PROJECT_DIR -type f -newermt '-14 days' ! -path '*/logs/*' ! -path '*/uploads/*' ! -path '*/node_modules/*' ! -path '*/.git/*' ! -path '*/frontend/dist/*' -printf '%TY-%Tm-%Td %TH:%TM %p\n' 2>/dev/null | sort | tail -100"
run "cd $PROJECT_DIR && git status --short | head -40 && git log --oneline -10 && git reflog -10"
run "find $PROJECT_DIR/static/uploads $PROJECT_DIR/uploads -type f \( -iname '*.php' -o -iname '*.phtml' -o -iname '*.py' -o -iname '*.sh' -o -iname '*.jsp' -o -iname '*.html' \) -printf '%TY-%Tm-%Td %TH:%TM %p\n' 2>/dev/null | tail -40"

section "11. nginx / 웹 로그"
run "ls -l --time-style=long-iso /etc/nginx/sites-enabled /etc/nginx/conf.d 2>/dev/null"
run "nginx -T 2>/dev/null | grep -nE 'server_name|proxy_pass|root |alias |auth_basic|allow |deny ' | head -80"
for f in /var/log/nginx/access.log /var/log/nginx/error.log; do
  [ -f "$f" ] || continue
  echo "-- $f"
  grep -aiE 'admin|login|\.env|\.git|passwd|shell|cmd=|base64|/tmp/|wp-admin|phpmyadmin|\.php' "$f" 2>/dev/null | tail -60
done
run "journalctl -u docker --since '14 days ago' --no-pager 2>/dev/null | tail -60"

section "12. DB 최근 변경 (관리자 계정/로그인)"
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx yp_postgres; then
  run "docker exec yp_postgres psql -U yp_dev -d yp_local -c \"select id,email,username,role,managed_pages,created_at,last_login from \\\"user\\\" order by id desc limit 30;\""
  run "docker exec yp_postgres psql -U yp_dev -d yp_local -c \"select id,to_addr,status,left(coalesce(error,''),120) err,created_at from email_log order by id desc limit 20;\""
else
  echo "(yp_postgres 미실행)"
fi

section "13. 패키지 / 설치 이력"
run "tail -60 /var/log/apt/history.log 2>/dev/null"
run "ls -l --time-style=long-iso /usr/local/bin /usr/bin 2>/dev/null | grep -E 'sftp|ftp|nc|ncat|socat' | head -20"
run "getent passwd | grep -iE 'sftp|ftp' || true; ls -la /home 2>/dev/null"
run "command -v ausearch >/dev/null 2>&1 && ausearch -m USER_LOGIN,USER_AUTH -ts recent 2>/dev/null | tail -60 || echo '(auditd/ausearch 없음)'"

section "14. 쉘 히스토리 (의심 명령)"
for h in /root/.bash_history /home/*/.bash_history; do
  [ -f "$h" ] || continue
  echo "-- $h ($(stat -c '%y' "$h" 2>/dev/null))"
  grep -aiE 'ssh|sftp|scp|useradd|adduser|authorized_keys|chmod \+x|curl|wget|/tmp/|base64|docker|nft|ufw|iptables|passwd|crontab|systemctl|git |mysql|psql' "$h" 2>/dev/null | tail -80
done

section "15. AWS (가능한 경우)"
run "command -v aws >/dev/null 2>&1 && aws sts get-caller-identity 2>&1 || echo '(aws CLI 없음/권한 없음)'"
run "ls -l --time-style=long-iso /root/.aws /home/*/.aws 2>/dev/null"

section "16. 요약"
echo "보고서 저장: $OUT"
echo "다음 단계: 이 파일을 안전한 곳으로 복사한 뒤(민감정보 마스킹) 분석하세요."
echo "※ 로그/증거를 삭제하지 마세요. 침입이 확인되면 서버 재설치를 권장합니다."
