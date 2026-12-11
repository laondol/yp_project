# AI 처리 위탁·국외 이전 고지 (Groq) — 개인정보처리방침 반영용

> 2026-12-11 기준. 개인정보처리방침 전면 개편 시 아래 내용을 반영하세요.

## 1. 처리 위탁 / 국외 이전

| 항목 | 내용 |
|---|---|
| 수탁자 | Groq, LLC (미국) |
| 이전 국가 | 미국 (Google Cloud Platform US 버킷) |
| 이전 항목 | 회원이 작성한 글·댓글, 업로드 이미지, 상담·문의 내용, 관리자 메일 본문 등 AI 기능에 입력된 데이터 |
| 이전 목적 | AI 콘텐츠 심사·번역·요약·이미지 모더레이션 |
| 이전 방법 | HTTPS API 호출 (서버 → GroqCloud) |
| 보관 기간 | **Zero Data Retention(ZDR) 설정 시 미보관** / 미설정 시 장애·남용 대응 로그 최대 30일 |
| 학습 이용 | **하지 않음** (Groq Services Agreement §4.2) |
| 계약 | Groq Services Agreement + DPA(Data Processing Addendum), 필요 시 SCC |

### 방침 문안(예시)

> 회사는 AI 기능 제공을 위해 아래와 같이 개인정보 처리 업무를 위탁하고 개인정보를 국외로 이전합니다.
>
> - 수탁자: Groq, LLC (미국)
> - 이전 항목: 회원 작성 글·댓글, 업로드 이미지, 상담 내용, 관리자 메일 본문
> - 이전 목적: AI 콘텐츠 심사, 번역·요약, 이미지 모더레이션
> - 이전 방법·국가: HTTPS API, 미국
> - 보관 기간: Zero Data Retention 설정으로 미보관 (미설정 시 장애·남용 로그 최대 30일)
> - 학습 이용: 하지 않음
>
> 정보주체는 국외 이전을 거부할 수 있으며, 거부 시 해당 AI 기능 이용이 제한될 수 있습니다.

## 2. Groq 설정 (필수)

1. https://console.groq.com → Settings → **Data Controls**
2. **Zero Data Retention(ZDR)** 켜기 (조직 전체)
3. Batch / Fine-tuning 기능 사용 안 함 (보관 대상)
4. DPA 확인·보관: https://console.groq.com/docs/legal

## 3. 기능별 라우팅 (config.py `AI_ROUTES`)

| 기능 키 | 모델 | 용도 | 데이터 성격 |
|---|---|---|---|
| `judge_post` | gpt-oss-120b | 게시글 AI 심사 | 개인 |
| `judge_comment` | gpt-oss-20b | 댓글 AI 심사 | 개인 |
| `moderate_image` | qwen3.8-27b (비전) | 이미지 모더레이션 | 민감(얼굴·번호판) |
| `news_translate` | gpt-oss-20b | 소식 번역 | 공개 |
| `news_triage` | gpt-oss-20b | 소식 선별 | 공개 |
| `admin_ai` | gpt-oss-120b | 관리자 AI | 집계/개인 혼합 |
| `legal_ai` | gpt-oss-120b | 법률 초안 | 민감 |
| `mail_translate` | gpt-oss-20b | 관리자 메일 번역 | 민감(제3자) |
| `village_ai` | gpt-oss-20b | 마을 채팅 | 개인 |
| `discussion_ai` | gpt-oss-20b | 토론 요약 | 개인 |
| `epub_ai` | gpt-oss-20b | EPUB 작성 | 개인 |
| `share_menu` | gpt-oss-20b | 메뉴 분류 | 공개/개인 |
| `construction_ai` | gpt-oss-20b | 공사 정보 요약 | 공개 |
| `bot_tip` / `bot_chat` | 20b / 120b | 통벗 | 개인 |

- 모델 변경: `.env`에 `AI_MODEL_<FEATURE>` (예: `AI_MODEL_JUDGE_POST=openai/gpt-oss-20b`)
- 사용량/비용: `logs/ai_usage.log` + `scripts/ai_usage_report.py`

## 4. 민감정보 처리 원칙

아래는 **외부 AI 전송을 피하는 것을 권장**합니다. (방침 공개만으로 해결되지 않음)

- 법률·심리 상담 원문
- 관리자 메일 본문
- 얼굴·번호판이 포함된 이미지

대안:
- 얼굴: 이미 코드의 OpenCV 얼굴 검출/모자이크 활용
- 번호판: OCR/정규식 또는 국내 API
- 상담: 사람 검토 또는 국내/자체 모델

## 5. "모두의 AI" (2026-12-15 공개) 검토

- 정부의 **소비자용 무료 AI 서비스** (SKT·카카오·KT 컨소시엄)
- 사이트가 호출하는 **공개 API가 아님**
- 사용량 제한(하루 6~30회 수준), 혼잡 시 경량 모델 대체, 데이터 배당/학습 이슈
- **자동화 백엔드(심사·번역·모더레이션)에는 부적합**
- 국내 처리가 필요하면 KT/SKT/카카오/네이버의 **별도 API** 또는 **AWS 서울/자체 모델** 검토

## 6. 비용 참고 (Groq, 2026-12)

| 모델 | 입력 / 출력 (1M tokens) |
|---|---|
| gpt-oss-120b | $0.33 / $0.71 |
| gpt-oss-20b | $0.17 / $0.36 |
| qwen3.8-27b (비전) | $0.80 / $4.00 |

- 이미지 1장 ≈ 2,048 tokens
- 텍스트 심사 1,000회 ≈ $0.1~0.2
- 이미지 1,000장 ≈ $2.2
