<#
ARG 로컬 데모: base/head 실행 → 비교 → PR 리포트 → 화면 데이터 복사 → 화면 미리보기 안내.
전제: Docker Desktop 실행 중, .env 채워짐(Upstage 키는 LiteLLM 쪽 .env), Python .venv 와 frontend npm install 완료.
사용:  powershell -ExecutionPolicy Bypass -File scripts\demo.ps1 [-Repeats 3] [-SkipRun]
  -SkipRun : 모델 호출 없이 이미 있는 out/final_*.json 으로 compare 이후만 진행(비용 0).
이 스크립트는 읽기·실행만 한다. push, PR 생성, 배포는 하지 않는다.
#>
param([int]$Repeats = 3, [switch]$SkipRun)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:PYTHONUTF8 = '1'; $env:DEEPEVAL_TELEMETRY_OPT_OUT = 'YES'
$arg = Join-Path $root '.venv\Scripts\arg.exe'
function Step($name, [scriptblock]$body) {
    $t = Get-Date; Write-Host "`n== $name" -ForegroundColor Cyan
    & $body
    Write-Host ("   ({0:N1}s)" -f ((Get-Date) - $t).TotalSeconds) -ForegroundColor DarkGray
}

Step '서비스 확인 (LiteLLM, Langfuse)' {
    foreach ($u in 'http://127.0.0.1:4000/health/liveliness', 'http://localhost:3000/api/public/health') {
        try { $c = (Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 5).StatusCode } catch { $c = 'DOWN' }
        Write-Host "   $u -> $c"
        if ($c -ne 200) {
            # 모델 호출이 없는 -SkipRun(저장된 결과로 화면만 보여 주는 시연)에는 Docker 가 필요 없다
            if ($SkipRun) { Write-Host '   (경고) 서비스가 꺼져 있지만 -SkipRun 이라 계속합니다. Langfuse 링크는 열리지 않습니다.' -ForegroundColor Yellow }
            else { throw "서비스가 꺼져 있습니다. spikes\litellm, spikes\langfuse 에서 'docker compose up -d' 를 먼저 실행하세요." }
        }
    }
}

if (-not $SkipRun) {
    $d = Get-Date -Format 'MMdd'
    Step 'base 실행 (solar-mini4 / ci_terse)' {
        & $arg run --ref base --run-id "demo-base-$d" --model solar-mini4 --prompt ci_terse --repeats $Repeats --queue --out out\final_base.json
    }
    Step 'head 실행 (solar-mini4 / ci_full)' {
        & $arg run --ref head --run-id "demo-head-$d" --model solar-mini4 --prompt ci_full --repeats $Repeats --queue --out out\final_head.json
    }
}

Step '비교 (report-only, 종료 코드 0)' {
    & $arg compare out\final_base.json out\final_head.json --out-dir out --name final_base_vs_head
}
Step 'PR 코멘트 미리보기' {
    & $arg report out\final_base_vs_head.json --format github --out out\pr_comment.md
    Write-Host '   out\pr_comment.md 생성 (GitHub 게시는 하지 않음)'
}
Step '화면용 데이터 복사' {
    & $arg publish out\final_base_vs_head.json --to frontend\public\data --title '간략 → 상세 프롬프트 (mini4)'
}
Step '화면 빌드' {
    Push-Location frontend; npm run build --silent; Pop-Location
}
Write-Host "`n완료. 화면 보기:  cd frontend; npm run preview   → http://localhost:4173" -ForegroundColor Green
Write-Host '사람 검토 대기 항목은 "arg review list --run out\final_head.json" 로 확인합니다.'
