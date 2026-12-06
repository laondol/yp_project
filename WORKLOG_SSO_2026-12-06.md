# SSO / 통합회원 작업 기록 (2026-12-06)

> 이 문서는 **AI가 다음 작업에서 바로 인식**할 수 있도록 남긴 작업 기록입니다.
> 작업 위치: WSL `/root/yp_parity/yp_project` (unocum) + `/root/yp_parity/rwp/yyrbk` (조국혁신당)
> 상태: **로컬 구현·테스트 완료 / 운영 DB 통합·배포는 사용자 확인 후 진행**

---

## 1. 결정 사항

- **조국혁신당 여주·양평(rbk)과 unocum.kr은 같은 회원 DB(`yp_local`)를 사용**한다.
  - 현재 운영 rbk는 `rbk_prod`, unocum은 `yp_local`로 분리되어 있음 → 운영 DB 통합 필요.
  - 역할·권한 테이블은 그대로 분리 (`JogukAccount` / `User`).
- **조국 가입 화면에서 unocum 이메일을 확인**하고, 아래 중 하나를 선택하게 한다.
  1. **통합회원**: unocum.kr 아이디·비밀번호를 그대로 사용, 두 계정 연결
  2. **별도 회원**: 조국 사이트 전용 새 비밀번호 사용, 연결하지 않음
- **통합회원은 unocum.kr 비밀번호를 공통 사용**한다.
  - unocum에서 비밀번호를 바꾸면 조국 사이트도 같은 비밀번호로 로그인된다.
  - 조국 사이트에서 비밀번호를 바꾸면 unocum 비밀번호도 함께 바뀐다.
- 당원 승인(`pending/approved/offline`)은 통합 여부와 무관하게 **지역위원장 승인**이 필요하다.

---

## 2. 조국혁신당(rbk) 쪽 구현 내용

작업 위치: `/root/yp_parity/rwp/yyrbk`

### 2-1. 가입 화면

- `frontend/src/pages/JogukMemberPage.tsx`
  - 이메일 입력 후 `GET /api/rebuild/unocum-check?email=...` 호출
  - unocum 회원이면 안내 표시:
    - “이미 함께사는양평(unocum.kr) 회원입니다. 통합회원으로 사용하시겠습니까?”
    - **통합회원** 선택 시 `unocum.kr 비밀번호` 입력란 표시
    - **별도 회원** 선택 시 조국 사이트 새 비밀번호 입력
  - 통합회원이면 조국 비밀번호 입력란을 숨김
  - 기존 당원 확인 체크·이름·주소·동의 절차는 그대로 유지

### 2-2. 가입 API

- `route_modules/joguk_bp.py`
  - `GET /api/rebuild/unocum-check`
    - `User` 테이블(같은 DB)에서 이메일 존재 여부 확인
    - 응답: `{exists, email_verified}`
  - `POST /api/rebuild/signup`
    - `integration_mode`: `integrated` | `separate`
    - `unocum_password`: 통합회원일 때 unocum 비밀번호 검증
    - 통합회원:
      - `JogukAccount.user_id = User.id`
      - `password_hash = User.password`
      - unocum 이메일 인증이 완료된 경우 `email_verified=True`
      - `status='pending'`
    - 별도회원:
      - `user_id=None`
      - `password_hash=generate_password_hash(새 비밀번호)`
      - 이메일 인증 메일 발송
    - 위원장 알림 메일에 `통합회원: 통합/별도/해당 없음` 표시
    - 동의 항목에 `unocum_integrated` / `unocum_separate` 기록

### 2-3. 로그인 / 비밀번호

- `_check_joguk_password(acc, password)`
  - `acc.user_id`가 있으면 연결된 `User.password`를 우선 확인
  - 성공 시 `JogukAccount.password_hash`도 unocum 해시로 동기화
- `POST /api/rebuild/change-password`
  - 통합회원이면 `User.password`도 새 해시로 변경 → unocum 비밀번호도 변경
- `POST /api/rebuild/reset-confirm`
  - 통합회원이면 `User.password`도 새 해시로 변경

### 2-4. 나중에 통합회원으로 전환

- `POST /api/rebuild/integrate-account`
  - 로그인한 별도회원이 같은 이메일의 unocum 비밀번호를 입력하면 연결
- `frontend/src/pages/JogukMyPage.tsx`
  - `me.integrated === false && me.unocum_exists === true`일 때
    “함께사는양평 통합회원으로 전환” 카드 표시

### 2-5. unocum 회원 여부 응답

- `_me_payload()`에 추가:
  - `integrated`: `JogukAccount.user_id` 존재 여부
  - `unocum_exists`: 같은 이메일의 `User` 존재 여부

---

## 3. unocum 쪽 구현 내용

작업 위치: `/root/yp_parity/yp_project`

- `models.py`에 추가:
  - `JogukAccount`
  - `JogukConsent`
  - `JogukSsoToken`
- `route_modules/sso_bp.py` 추가 (rbk의 SSO 블루프린트 이식)
- `run.py`에 `sso_bp` 등록
- `config.py`에 추가:
  - `JOGUK_PUBLIC_BASE` (기본 `https://yyrbk.rwp.kr`)
  - `UNOCUM_PUBLIC_BASE` (기본 `https://unocum.kr`)

### SSO 동작 (같은 DB 전제)

- unocum → 조국: `/sso/unocum/start` → Joguk `/rebuild/sso/consume`
- 조국 → unocum: `/sso/joguk/start` → unocum `/sso/consume`
- 토큰은 `joguk_sso_token` 테이블에 저장, 2분 만료, 1회용

### 로컬 테스트 결과

- unocum 로그인 세션에서 `/sso/unocum/start` → 조국 `/rebuild/sso/consume` → Joguk 세션 생성 확인
- 조국 로그인 세션에서 `/sso/joguk/start` → unocum `/sso/consume` → unocum 세션 생성 확인
- **양방향 모두 정상 동작 확인**

---

## 4. 운영 DB 통합 절차 (사용자 수행)

> `AGENTS.md` 원칙에 따라 운영 서버 SSH/배포는 사용자가 직접 수행한다.

1. 백업
   - `rbk_prod`
   - `yp_local`
2. `rbk_prod`의 Joguk 데이터 확인
   - 현재: `joguk_account` 1건(laon), `joguk_officer` 1건(top_admin), 현수막/글/댓글 0건
3. `rbk_prod`의 `joguk_account`·`joguk_officer`를 `yp_local`로 이전
   - 같은 이메일의 `user`가 있으면 `joguk_account.user_id`를 그 `user.id`로 연결
   - 비밀번호 해시는 그대로 복사
4. `/home/ubuntu/rbk/.env.prod`
   - `DATABASE_URL=postgresql://yp_dev:<비밀번호>@postgres:5432/yp_local`
   - `JOGUK_PUBLIC_BASE=https://yyrbk.rwp.kr`
   - `UNOCUM_PUBLIC_BASE=https://unocum.kr`
   - `JOGUK_TOP_ADMIN_EMAIL=laon.cafe@gmail.com`
5. rbk 재기동
   - `docker compose -f docker-compose.rbk-prod.yml up -d --build`
6. unocum 코드 배포
   - `yp_project` 변경 사항(`models.py`, `run.py`, `config.py`, `route_modules/sso_bp.py`) 반영
   - `yp_flask` 재기동
7. 확인
   - 조국 가입 화면에서 기존 unocum 이메일 입력 → 통합/별도 선택 표시
   - 통합회원 가입 → unocum 비밀번호로 조국 로그인
   - 별도회원 가입 → 조국 새 비밀번호로 로그인
   - 양방향 SSO 버튼 동작

---

## 5. 주의 사항

- **같은 비밀번호를 사용**하므로 한 사이트가 뚫리면 다른 사이트도 위험하다. 강한 비밀번호·로그인 제한 권장.
- 통합회원은 **unocum 비밀번호가 공통**이다. 조국에서 비밀번호를 바꾸면 unocum도 바뀐다.
- 별도회원은 두 사이트 비밀번호가 따로 관리된다.
- 당원 승인은 통합 여부와 별개로 **지역위원장 승인**이 필요하다.
- 운영 DB 통합 전에는 현재 코드가 `rbk_prod`를 보므로 unocum 이메일 확인이 동작하지 않는다.

---

## 6. 변경 파일 목록

### rbk
- `route_modules/joguk_bp.py`
- `frontend/src/pages/JogukMemberPage.tsx`
- `frontend/src/pages/JogukMyPage.tsx`

### unocum
- `models.py`
- `run.py`
- `config.py`
- `route_modules/sso_bp.py` (신규)

---

## 7. 다음 작업 (TODO)

- [ ] 사용자 로컬 테스트 확인
- [ ] 운영 DB `rbk_prod` → `yp_local` 통합
- [ ] unocum 코드 운영 배포
- [ ] 양방향 SSO 운영 테스트
- [ ] (선택) unocum 마이페이지에 조국 당원 상태 카드 표시
