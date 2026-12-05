# rbk 임시 배포 패치

서버에서:

```bash
cd /home/ubuntu/yp_project
git pull origin dev

cd /home/ubuntu/rbk
patch -p1 --dry-run < /home/ubuntu/yp_project/_rbk_deploy/rbk_final.patch
patch -p1 < /home/ubuntu/yp_project/_rbk_deploy/rbk_final.patch

docker compose -f docker-compose.rbk-prod.yml up -d --build
```

- 적용 기준: rbk `0f51c2e` → `4ec0be4`
- 포함: 통합회원 가입 연동, 배포 문서, DB 이전 스크립트
- 배포 후 이 폴더는 삭제 예정
