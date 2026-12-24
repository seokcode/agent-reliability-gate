# 의존성 라이선스 인벤토리 (자동 생성)

> `python scripts/license_inventory.py` 가 만든 파일입니다. **직접 고치지 마세요.** 기계적 1차 분류이며 법률 판단이 아닙니다.
> LICENSE 선택은 하지 않았습니다(이슈 #6: 소유권·법무 검토 후 결정). 이 표는 그 검토의 입력 자료입니다.

## 범위와 방법
- Python: `requirements.lock` 의 모든 핀 99개. 설치된 패키지 메타데이터(License-Expression → Classifier → License)를 읽음. 설치되지 않아 못 읽은 것은 `불명`으로 표시.
- npm: `frontend/package-lock.json` 의 모든 항목 521개(lock 이 dev 로 표시하지 않은 것 392, 표시한 것 129). lock 의 `license` 필드를 읽음.
- 포함하지 않은 것: 컨테이너 베이스 이미지의 OS 패키지, 선택 설치 구성요소(LiteLLM·Langfuse·관측 스택 서버), 데이터셋. 이들은 아래 '이 표가 다루지 않는 것' 참고.
- `requirements.lock` 에는 시험·도구 패키지(pytest 계열 등)도 들어 있어 런타임 배포물보다 넓은 범위입니다. npm 의 'dev 표시'는 lock 이 그렇게 적은 것만이며, 표시가 없어도 빌드 도구의 선택 의존(peer)일 수 있습니다.
- 분류: 허용형(MIT/BSD/Apache/ISC/PSF·CC-BY 데이터 등; CC-BY 는 **저작자 표시 의무**가 있어 NOTICE 대상) · 약한 copyleft(LGPL/MPL/EPL 등) · 강한 copyleft·비상업(GPL/AGPL/SSPL/NC 등) · 불명. `A OR B` 식은 보수적으로 더 위험한 쪽으로 분류했습니다.

## 요약

| 구분 | 허용형 | 약한 copyleft | 강한 copyleft·비상업 | 불명 | 합계 |
|---|---|---|---|---|---|
| Python | 93 | 6 | 0 | 0 | 99 |
| npm | 509 | 12 | 0 | 0 | 521 |

### 라이선스 표기별 개수 (상위)

| 표기 | 개수 | 분류 |
|---|---|---|
| `MIT` | 467 | 허용형 |
| `Apache-2.0` | 47 | 허용형 |
| `BSD-3-Clause` | 18 | 허용형 |
| `ISC` | 16 | 허용형 |
| `MPL-2.0` | 13 | 약한 copyleft |
| `MIT License` | 12 | 허용형 |
| `BlueOak-1.0.0` | 9 | 허용형 |
| `BSD-2-Clause` | 8 | 허용형 |
| `BSD License` | 5 | 허용형 |
| `Apache Software License` | 4 | 허용형 |
| `MIT-0` | 3 | 허용형 |
| `Mozilla Public License 2.0 (MPL 2.0)` | 2 | 약한 copyleft |
| `LGPL-3.0-only` | 2 | 약한 copyleft |
| `Python Software Foundation License` | 1 | 허용형 |
| `Apache-2.0 AND MIT` | 1 | 허용형 |
| `Apache-2.0 OR BSD-3-Clause` | 1 | 허용형 |
| `Apache License 2.0` | 1 | 허용형 |
| `Apache-2.0 OR BSD-2-Clause` | 1 | 허용형 |
| `Apache-2.0 AND BSD-2-Clause` | 1 | 허용형 |
| `3-Clause BSD License` | 1 | 허용형 |
| `ISC License (ISCL)` | 1 | 허용형 |
| `MIT License / Apache Software License` | 1 | 허용형 |
| `MPL-2.0 AND MIT` | 1 | 약한 copyleft |
| `PSF-2.0` | 1 | 허용형 |
| `CC-BY-4.0` | 1 | 허용형 |

## 검토가 필요한 항목 (허용형이 아닌 것 18개)

| 생태계 | 패키지 | 버전 | 라이선스 표기 | 분류 | lock 의 dev 표시 |
|---|---|---|---|---|---|
| npm | lightningcss | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-android-arm64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-darwin-arm64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-darwin-x64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-freebsd-x64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm-gnueabihf | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm64-gnu | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm64-musl | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-x64-gnu | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-x64-musl | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-win32-arm64-msvc | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-win32-x64-msvc | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| python | certifi | 2026.10.23 | `Mozilla Public License 2.0 (MPL 2.0)` | 약한 copyleft | 아니오 |
| python | psycopg | 3.3.6 | `LGPL-3.0-only` | 약한 copyleft | 아니오 |
| python | psycopg-binary | 3.3.6 | `LGPL-3.0-only` | 약한 copyleft | 아니오 |
| python | pytest-repeat | 0.9.4 | `Mozilla Public License 2.0 (MPL 2.0)` | 약한 copyleft | 아니오 |
| python | pytest-rerunfailures | 16.7 | `MPL-2.0` | 약한 copyleft | 아니오 |
| python | tqdm | 4.70.1 | `MPL-2.0 AND MIT` | 약한 copyleft | 아니오 |

## 읽는 법 (go/no-go 체크리스트와의 연결)

- GPL/AGPL/SSPL/비상업 라이선스: **0개** (이 기계 분류 기준, 인벤토리 범위 안).
- 약한 copyleft(예: `psycopg` LGPL-3.0)는 링크·패키징 방식에 따라 의무가 달라지므로 `docs/license-notes.md` 의 항목으로 사람이 확인해야 합니다.
- `불명` 은 라이선스 필드가 비었거나 인식하지 못한 표기입니다. 패키지 소스·저장소에서 직접 확인해야 하며, 확인 전에는 허용형으로 간주하지 마세요.

## 이 표가 다루지 않는 것 (별도 확인 필요)
- 컨테이너 이미지의 OS 패키지(`python:3.12-slim`, `postgres:17`, `node:24-slim`, `nginxinc/nginx-unprivileged`)와 이미지에 번들된 라이브러리(예: `psycopg[binary]` 가 포함하는 libpq·OpenSSL). 게시 워크플로가 만드는 SBOM(syft)이 이 범위를 채우는 도구입니다 — **아직 실제 게시를 하지 않아** SBOM 은 없습니다.
- 선택 구성요소(LiteLLM·Langfuse·DeepEval 은 설치 시 별도, Grafana·Loki·Tempo 등 관측 서버): ARG 배포물에 포함되지 않는 별도 설치물이라는 전제이며, 그 전제와 각 제품의 현재 라이선스는 사람이 확인해야 합니다(이슈 #45 방향 변경: 런타임 의존을 줄이는 중).
- 전이 의존성의 이중 라이선스 선택(`A OR B` 중 무엇을 채택하는지)과 NOTICE 요구사항, 저작권 고지 문구.

## 전체 목록

<details><summary>펼치기 (620개)</summary>

| 생태계 | 패키지 | 버전 | 라이선스 표기 | 분류 | lock 의 dev 표시 |
|---|---|---|---|---|---|
| npm | @adobe/css-tools | 4.5.0 | `MIT` | 허용형 | 예 |
| npm | @apideck/better-ajv-errors | 0.3.7 | `MIT` | 허용형 | 아니오 |
| npm | @asamuzakjp/css-color | 5.1.11 | `MIT` | 허용형 | 예 |
| npm | @asamuzakjp/dom-selector | 7.1.1 | `MIT` | 허용형 | 예 |
| npm | @asamuzakjp/generational-cache | 1.0.1 | `MIT` | 허용형 | 예 |
| npm | @asamuzakjp/nwsapi | 2.3.9 | `MIT` | 허용형 | 예 |
| npm | @babel/code-frame | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/compat-data | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/core | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/generator | 7.29.8 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-annotate-as-pure | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-compilation-targets | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-create-class-features-plugin | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-create-regexp-features-plugin | 7.29.10 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-define-polyfill-provider | 0.6.8 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-globals | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-member-expression-to-functions | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-module-imports | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-module-transforms | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-optimise-call-expression | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-plugin-utils | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-remap-async-to-generator | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-replace-supers | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-skip-transparent-expression-wrappers | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-string-parser | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-validator-identifier | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-validator-option | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helper-wrap-function | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/helpers | 7.29.10 | `MIT` | 허용형 | 아니오 |
| npm | @babel/parser | 7.29.9 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-firefox-class-in-computed-class-key | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-safari-class-field-initializer-scope | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-safari-id-destructuring-collision-in-function-expression | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-safari-rest-destructuring-rhs-array | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-v8-spread-parameters-in-optional-chaining | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-bugfix-v8-static-class-fields-redefine-readonly | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-proposal-private-property-in-object | 7.21.0-placeholder-for-preset-env.2 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-syntax-import-assertions | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-syntax-import-attributes | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-syntax-unicode-sets-regex | 7.18.6 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-arrow-functions | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-async-generator-functions | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-async-to-generator | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-block-scoped-functions | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-block-scoping | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-class-properties | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-class-static-block | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-classes | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-computed-properties | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-destructuring | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-dotall-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-duplicate-keys | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-duplicate-named-capturing-groups-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-dynamic-import | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-explicit-resource-management | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-exponentiation-operator | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-export-namespace-from | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-for-of | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-function-name | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-json-strings | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-literals | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-logical-assignment-operators | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-member-expression-literals | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-modules-amd | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-modules-commonjs | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-modules-systemjs | 7.29.8 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-modules-umd | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-named-capturing-groups-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-new-target | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-nullish-coalescing-operator | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-numeric-separator | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-object-rest-spread | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-object-super | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-optional-catch-binding | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-optional-chaining | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-parameters | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-private-methods | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-private-property-in-object | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-property-literals | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-regenerator | 7.29.8 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-regexp-modifiers | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-reserved-words | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-shorthand-properties | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-spread | 7.29.8 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-sticky-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-template-literals | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-typeof-symbol | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-unicode-escapes | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-unicode-property-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-unicode-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/plugin-transform-unicode-sets-regex | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/preset-env | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/preset-modules | 0.1.6-no-external-plugins | `MIT` | 허용형 | 아니오 |
| npm | @babel/runtime | 7.29.10 | `MIT` | 허용형 | 아니오 |
| npm | @babel/template | 7.29.7 | `MIT` | 허용형 | 아니오 |
| npm | @babel/traverse | 7.29.10 | `MIT` | 허용형 | 아니오 |
| npm | @babel/types | 7.29.8 | `MIT` | 허용형 | 아니오 |
| npm | @bramus/specificity | 2.4.3 | `MIT` | 허용형 | 예 |
| npm | @csstools/color-helpers | 6.1.2 | `MIT-0` | 허용형 | 예 |
| npm | @csstools/css-calc | 3.4.3 | `MIT` | 허용형 | 예 |
| npm | @csstools/css-color-parser | 4.2.6 | `MIT` | 허용형 | 예 |
| npm | @csstools/css-parser-algorithms | 4.0.2 | `MIT` | 허용형 | 예 |
| npm | @csstools/css-syntax-patches-for-csstree | 1.1.15 | `MIT-0` | 허용형 | 예 |
| npm | @csstools/css-tokenizer | 4.0.2 | `MIT` | 허용형 | 예 |
| npm | @exodus/bytes | 1.16.0 | `MIT` | 허용형 | 예 |
| npm | @isaacs/cliui | 9.0.0 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | @jridgewell/gen-mapping | 0.3.13 | `MIT` | 허용형 | 아니오 |
| npm | @jridgewell/remapping | 2.3.5 | `MIT` | 허용형 | 아니오 |
| npm | @jridgewell/resolve-uri | 3.1.2 | `MIT` | 허용형 | 아니오 |
| npm | @jridgewell/source-map | 0.3.11 | `MIT` | 허용형 | 아니오 |
| npm | @jridgewell/sourcemap-codec | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @jridgewell/trace-mapping | 0.3.31 | `MIT` | 허용형 | 아니오 |
| npm | @napi-rs/lzma-linux-x64-gnu | 1.5.1 | `MIT` | 허용형 | 아니오 |
| npm | @oxc-project/types | 0.164.0 | `MIT` | 허용형 | 아니오 |
| npm | @oxlint/binding-android-arm-eabi | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-android-arm64 | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-darwin-arm64 | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-darwin-x64 | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-freebsd-x64 | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-arm-gnueabihf | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-arm-musleabihf | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-arm64-gnu | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-arm64-musl | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-ppc64-gnu | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-riscv64-gnu | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-riscv64-musl | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-s390x-gnu | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-x64-gnu | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-linux-x64-musl | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-openharmony-arm64 | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-win32-arm64-msvc | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-win32-ia32-msvc | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @oxlint/binding-win32-x64-msvc | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | @rolldown/binding-android-arm-eabi | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-android-arm64 | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-darwin-arm64 | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-darwin-x64 | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-freebsd-x64 | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-arm-gnueabihf | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-arm64-gnu | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-arm64-musl | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-ppc64-gnu | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-s390x-gnu | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-x64-gnu | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-linux-x64-musl | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-openharmony-arm64 | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-wasm32-wasi | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-win32-arm64-msvc | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/binding-win32-x64-msvc | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | @rolldown/pluginutils | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/plugin-babel | 6.1.0 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/plugin-node-resolve | 16.0.3 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/plugin-replace | 6.0.3 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/plugin-terser | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/pluginutils | 5.4.0 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-android-arm-eabi | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-android-arm64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-darwin-arm64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-darwin-x64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-freebsd-arm64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-freebsd-x64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-arm-gnueabihf | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-arm-musleabihf | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-arm64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-arm64-musl | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-loong64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-loong64-musl | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-ppc64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-ppc64-musl | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-riscv64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-riscv64-musl | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-s390x-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-x64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-linux-x64-musl | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-openbsd-x64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-openharmony-arm64 | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-win32-arm64-msvc | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-win32-ia32-msvc | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-win32-x64-gnu | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @rollup/rollup-win32-x64-msvc | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | @standard-schema/spec | 1.1.0 | `MIT` | 허용형 | 예 |
| npm | @testing-library/dom | 10.4.2 | `MIT` | 허용형 | 예 |
| npm | @testing-library/jest-dom | 7.0.1 | `MIT` | 허용형 | 예 |
| npm | @testing-library/react | 16.3.3 | `MIT` | 허용형 | 예 |
| npm | @testing-library/user-event | 14.6.8 | `MIT` | 허용형 | 예 |
| npm | @trickfilm400/rollup-plugin-off-main-thread | 3.0.0-pre1 | `Apache-2.0` | 허용형 | 아니오 |
| npm | @types/aria-query | 5.0.4 | `MIT` | 허용형 | 예 |
| npm | @types/chai | 5.2.3 | `MIT` | 허용형 | 예 |
| npm | @types/deep-eql | 4.0.2 | `MIT` | 허용형 | 예 |
| npm | @types/estree | 1.0.9 | `MIT` | 허용형 | 아니오 |
| npm | @types/node | 24.19.2 | `MIT` | 허용형 | 예 |
| npm | @types/react | 19.3.0 | `MIT` | 허용형 | 예 |
| npm | @types/react-dom | 19.3.0 | `MIT` | 허용형 | 예 |
| npm | @types/resolve | 1.20.2 | `MIT` | 허용형 | 아니오 |
| npm | @types/trusted-types | 2.0.7 | `MIT` | 허용형 | 아니오 |
| npm | @typescript/typescript-aix-ppc64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-darwin-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-darwin-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-freebsd-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-freebsd-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-arm | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-loong64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-mips64el | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-ppc64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-riscv64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-s390x | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-linux-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-netbsd-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-netbsd-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-openbsd-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-openbsd-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-sunos-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-win32-arm64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @typescript/typescript-win32-x64 | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | @vitejs/plugin-react | 6.1.2 | `MIT` | 허용형 | 예 |
| npm | @vitest/expect | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/mocker | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/pretty-format | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/runner | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/snapshot | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/spy | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | @vitest/utils | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | acorn | 8.19.0 | `MIT` | 허용형 | 아니오 |
| npm | ajv | 8.20.0 | `MIT` | 허용형 | 아니오 |
| npm | ansi-regex | 5.0.1 | `MIT` | 허용형 | 예 |
| npm | ansi-styles | 5.2.0 | `MIT` | 허용형 | 예 |
| npm | aria-query | 5.3.0 | `Apache-2.0` | 허용형 | 예 |
| npm | array-buffer-byte-length | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | arraybuffer.prototype.slice | 1.0.4 | `MIT` | 허용형 | 아니오 |
| npm | assertion-error | 2.0.1 | `MIT` | 허용형 | 예 |
| npm | async | 3.2.6 | `MIT` | 허용형 | 아니오 |
| npm | async-function | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | at-least-node | 1.0.0 | `ISC` | 허용형 | 아니오 |
| npm | available-typed-arrays | 1.0.7 | `MIT` | 허용형 | 아니오 |
| npm | babel-plugin-polyfill-corejs2 | 0.4.17 | `MIT` | 허용형 | 아니오 |
| npm | babel-plugin-polyfill-corejs3 | 0.14.2 | `MIT` | 허용형 | 아니오 |
| npm | babel-plugin-polyfill-regenerator | 0.6.8 | `MIT` | 허용형 | 아니오 |
| npm | balanced-match | 4.0.4 | `MIT` | 허용형 | 아니오 |
| npm | balanced-match | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | baseline-browser-mapping | 2.11.29 | `Apache-2.0` | 허용형 | 아니오 |
| npm | bidi-js | 1.1.0 | `MIT` | 허용형 | 예 |
| npm | brace-expansion | 5.0.12 | `MIT` | 허용형 | 아니오 |
| npm | brace-expansion | 2.1.7 | `MIT` | 허용형 | 아니오 |
| npm | browserslist | 4.29.4 | `MIT` | 허용형 | 아니오 |
| npm | buffer-from | 1.1.2 | `MIT` | 허용형 | 아니오 |
| npm | call-bind | 1.0.9 | `MIT` | 허용형 | 아니오 |
| npm | call-bind-apply-helpers | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | call-bound | 1.0.4 | `MIT` | 허용형 | 아니오 |
| npm | caniuse-lite | 1.0.30001816 | `CC-BY-4.0` | 허용형 | 아니오 |
| npm | chai | 6.3.0 | `MIT` | 허용형 | 예 |
| npm | commander | 2.20.3 | `MIT` | 허용형 | 아니오 |
| npm | common-tags | 1.8.2 | `MIT` | 허용형 | 아니오 |
| npm | convert-source-map | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | core-js-compat | 3.51.0 | `MIT` | 허용형 | 아니오 |
| npm | cross-spawn | 7.1.2 | `MIT` | 허용형 | 아니오 |
| npm | crypto-random-string | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | css-tree | 3.2.1 | `MIT` | 허용형 | 예 |
| npm | css.escape | 1.5.1 | `MIT` | 허용형 | 예 |
| npm | csstype | 3.2.3 | `MIT` | 허용형 | 예 |
| npm | data-urls | 7.0.0 | `MIT` | 허용형 | 예 |
| npm | data-view-buffer | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | data-view-byte-length | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | data-view-byte-offset | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | debug | 4.4.3 | `MIT` | 허용형 | 아니오 |
| npm | decimal.js | 10.6.0 | `MIT` | 허용형 | 예 |
| npm | deepmerge | 4.3.1 | `MIT` | 허용형 | 아니오 |
| npm | define-data-property | 1.1.4 | `MIT` | 허용형 | 아니오 |
| npm | define-properties | 1.2.1 | `MIT` | 허용형 | 아니오 |
| npm | dequal | 2.0.3 | `MIT` | 허용형 | 예 |
| npm | detect-libc | 2.1.2 | `Apache-2.0` | 허용형 | 아니오 |
| npm | dom-accessibility-api | 0.6.3 | `MIT` | 허용형 | 예 |
| npm | dom-accessibility-api | 0.5.16 | `MIT` | 허용형 | 예 |
| npm | dunder-proto | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | ejs | 3.1.10 | `Apache-2.0` | 허용형 | 아니오 |
| npm | electron-to-chromium | 1.5.459 | `ISC` | 허용형 | 아니오 |
| npm | entities | 9.0.0 | `BSD-2-Clause` | 허용형 | 예 |
| npm | es-abstract | 1.24.2 | `MIT` | 허용형 | 아니오 |
| npm | es-abstract-get | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | es-define-property | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | es-errors | 1.3.0 | `MIT` | 허용형 | 아니오 |
| npm | es-module-lexer | 2.3.2 | `MIT` | 허용형 | 예 |
| npm | es-object-atoms | 1.1.2 | `MIT` | 허용형 | 아니오 |
| npm | es-set-tostringtag | 2.1.0 | `MIT` | 허용형 | 아니오 |
| npm | es-to-primitive | 1.3.4 | `MIT` | 허용형 | 아니오 |
| npm | escalade | 3.2.0 | `MIT` | 허용형 | 아니오 |
| npm | estree-walker | 3.0.3 | `MIT` | 허용형 | 예 |
| npm | estree-walker | 2.0.2 | `MIT` | 허용형 | 아니오 |
| npm | esutils | 2.0.3 | `BSD-2-Clause` | 허용형 | 아니오 |
| npm | eta | 4.6.0 | `MIT` | 허용형 | 아니오 |
| npm | expect-type | 1.4.0 | `Apache-2.0` | 허용형 | 예 |
| npm | fast-deep-equal | 3.1.3 | `MIT` | 허용형 | 아니오 |
| npm | fast-json-stable-stringify | 2.1.0 | `MIT` | 허용형 | 아니오 |
| npm | fast-uri | 3.1.9 | `BSD-3-Clause` | 허용형 | 아니오 |
| npm | fdir | 6.5.0 | `MIT` | 허용형 | 아니오 |
| npm | filelist | 1.0.6 | `Apache-2.0` | 허용형 | 아니오 |
| npm | for-each | 0.3.5 | `MIT` | 허용형 | 아니오 |
| npm | foreground-child | 3.3.1 | `ISC` | 허용형 | 아니오 |
| npm | fs-extra | 9.1.0 | `MIT` | 허용형 | 아니오 |
| npm | fsevents | 2.3.3 | `MIT` | 허용형 | 아니오 |
| npm | function-bind | 1.1.2 | `MIT` | 허용형 | 아니오 |
| npm | function.prototype.name | 1.2.0 | `MIT` | 허용형 | 아니오 |
| npm | functions-have-names | 1.2.3 | `MIT` | 허용형 | 아니오 |
| npm | generator-function | 2.0.1 | `MIT` | 허용형 | 아니오 |
| npm | gensync | 1.0.0-beta.2 | `MIT` | 허용형 | 아니오 |
| npm | get-intrinsic | 1.3.0 | `MIT` | 허용형 | 아니오 |
| npm | get-own-enumerable-property-symbols | 3.0.2 | `ISC` | 허용형 | 아니오 |
| npm | get-proto | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | get-symbol-description | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | glob | 11.1.0 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | globalthis | 1.0.4 | `MIT` | 허용형 | 아니오 |
| npm | gopd | 1.2.0 | `MIT` | 허용형 | 아니오 |
| npm | graceful-fs | 4.2.11 | `ISC` | 허용형 | 아니오 |
| npm | has-bigints | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | has-property-descriptors | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | has-proto | 1.2.0 | `MIT` | 허용형 | 아니오 |
| npm | has-symbols | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | has-tostringtag | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | hasown | 2.0.4 | `MIT` | 허용형 | 아니오 |
| npm | html-encoding-sniffer | 6.0.0 | `MIT` | 허용형 | 예 |
| npm | idb | 7.1.1 | `ISC` | 허용형 | 아니오 |
| npm | indent-string | 4.0.0 | `MIT` | 허용형 | 예 |
| npm | internal-slot | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | is-array-buffer | 3.0.5 | `MIT` | 허용형 | 아니오 |
| npm | is-async-function | 2.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-bigint | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | is-boolean-object | 1.2.2 | `MIT` | 허용형 | 아니오 |
| npm | is-callable | 1.2.7 | `MIT` | 허용형 | 아니오 |
| npm | is-core-module | 2.17.0 | `MIT` | 허용형 | 아니오 |
| npm | is-data-view | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | is-date-object | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | is-document.all | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | is-finalizationregistry | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-generator-function | 1.1.2 | `MIT` | 허용형 | 아니오 |
| npm | is-map | 2.0.3 | `MIT` | 허용형 | 아니오 |
| npm | is-module | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | is-negative-zero | 2.0.3 | `MIT` | 허용형 | 아니오 |
| npm | is-number-object | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-obj | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | is-potential-custom-element-name | 1.0.1 | `MIT` | 허용형 | 예 |
| npm | is-regex | 1.2.1 | `MIT` | 허용형 | 아니오 |
| npm | is-regexp | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | is-set | 2.0.3 | `MIT` | 허용형 | 아니오 |
| npm | is-shared-array-buffer | 1.0.4 | `MIT` | 허용형 | 아니오 |
| npm | is-stream | 2.0.1 | `MIT` | 허용형 | 아니오 |
| npm | is-string | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-symbol | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-typed-array | 1.1.15 | `MIT` | 허용형 | 아니오 |
| npm | is-weakmap | 2.0.2 | `MIT` | 허용형 | 아니오 |
| npm | is-weakref | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | is-weakset | 2.0.4 | `MIT` | 허용형 | 아니오 |
| npm | isarray | 2.0.5 | `MIT` | 허용형 | 아니오 |
| npm | isexe | 2.0.0 | `ISC` | 허용형 | 아니오 |
| npm | jackspeak | 4.2.3 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | jake | 10.9.4 | `Apache-2.0` | 허용형 | 아니오 |
| npm | js-tokens | 4.0.0 | `MIT` | 허용형 | 아니오 |
| npm | jsdom | 29.1.1 | `MIT` | 허용형 | 예 |
| npm | jsesc | 3.1.0 | `MIT` | 허용형 | 아니오 |
| npm | json-schema-traverse | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | json5 | 2.2.3 | `MIT` | 허용형 | 아니오 |
| npm | jsonfile | 6.2.1 | `MIT` | 허용형 | 아니오 |
| npm | jsonpointer | 5.0.1 | `MIT` | 허용형 | 아니오 |
| npm | leven | 3.1.0 | `MIT` | 허용형 | 아니오 |
| npm | lightningcss | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-android-arm64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-darwin-arm64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-darwin-x64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-freebsd-x64 | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm-gnueabihf | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm64-gnu | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-arm64-musl | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-x64-gnu | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-linux-x64-musl | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-win32-arm64-msvc | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lightningcss-win32-x64-msvc | 1.33.0 | `MPL-2.0` | 약한 copyleft | 아니오 |
| npm | lodash.debounce | 4.0.8 | `MIT` | 허용형 | 아니오 |
| npm | lru-cache | 11.5.3 | `BlueOak-1.0.0` | 허용형 | 예 |
| npm | lru-cache | 5.1.1 | `ISC` | 허용형 | 아니오 |
| npm | lru-cache | 11.5.3 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | lz-string | 1.5.0 | `MIT` | 허용형 | 예 |
| npm | magic-string | 0.30.21 | `MIT` | 허용형 | 아니오 |
| npm | math-intrinsics | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | mdn-data | 2.27.1 | `CC0-1.0` | 허용형 | 예 |
| npm | min-indent | 1.0.1 | `MIT` | 허용형 | 예 |
| npm | minimatch | 5.1.9 | `ISC` | 허용형 | 아니오 |
| npm | minimatch | 10.2.6 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | minipass | 7.1.3 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | ms | 2.1.3 | `MIT` | 허용형 | 아니오 |
| npm | nanoid | 3.3.20 | `MIT` | 허용형 | 아니오 |
| npm | napi-windows-process-start-time | 0.1.0 | `MIT` | 허용형 | 아니오 |
| npm | node-releases | 2.0.59 | `MIT` | 허용형 | 아니오 |
| npm | object-inspect | 1.13.4 | `MIT` | 허용형 | 아니오 |
| npm | object-keys | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | object.assign | 4.1.7 | `MIT` | 허용형 | 아니오 |
| npm | obug | 2.2.1 | `MIT` | 허용형 | 예 |
| npm | own-keys | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | oxlint | 1.88.0 | `MIT` | 허용형 | 예 |
| npm | package-json-from-dist | 1.0.1 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | parse5 | 8.1.1 | `MIT` | 허용형 | 예 |
| npm | path-key | 3.1.1 | `MIT` | 허용형 | 아니오 |
| npm | path-parse | 1.0.7 | `MIT` | 허용형 | 아니오 |
| npm | path-scurry | 2.0.2 | `BlueOak-1.0.0` | 허용형 | 아니오 |
| npm | pathe | 2.0.3 | `MIT` | 허용형 | 예 |
| npm | picocolors | 1.1.1 | `ISC` | 허용형 | 아니오 |
| npm | picomatch | 4.0.7 | `MIT` | 허용형 | 아니오 |
| npm | possible-typed-array-names | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | postcss | 8.5.35 | `MIT` | 허용형 | 아니오 |
| npm | pretty-bytes | 6.1.1 | `MIT` | 허용형 | 아니오 |
| npm | pretty-bytes | 5.6.0 | `MIT` | 허용형 | 아니오 |
| npm | pretty-format | 27.5.1 | `MIT` | 허용형 | 예 |
| npm | punycode | 2.3.1 | `MIT` | 허용형 | 예 |
| npm | react | 19.3.1 | `MIT` | 허용형 | 아니오 |
| npm | react-dom | 19.3.1 | `MIT` | 허용형 | 아니오 |
| npm | react-is | 17.0.2 | `MIT` | 허용형 | 예 |
| npm | redent | 3.0.0 | `MIT` | 허용형 | 예 |
| npm | reflect.getprototypeof | 1.0.10 | `MIT` | 허용형 | 아니오 |
| npm | regenerate | 1.5.0 | `MIT` | 허용형 | 아니오 |
| npm | regenerate-unicode-properties | 10.3.0 | `MIT` | 허용형 | 아니오 |
| npm | regexp.prototype.flags | 1.5.4 | `MIT` | 허용형 | 아니오 |
| npm | regexpu-core | 6.5.3 | `MIT` | 허용형 | 아니오 |
| npm | regjsgen | 0.8.0 | `MIT` | 허용형 | 아니오 |
| npm | regjsparser | 0.13.4 | `BSD-2-Clause` | 허용형 | 아니오 |
| npm | require-from-string | 2.0.2 | `MIT` | 허용형 | 아니오 |
| npm | resolve | 1.22.13 | `MIT` | 허용형 | 아니오 |
| npm | rolldown | 1.6.0 | `MIT` | 허용형 | 아니오 |
| npm | rollup | 4.64.10 | `MIT` | 허용형 | 아니오 |
| npm | safe-array-concat | 1.1.4 | `MIT` | 허용형 | 아니오 |
| npm | safe-push-apply | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | safe-regex-test | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | saxes | 6.0.0 | `ISC` | 허용형 | 예 |
| npm | scheduler | 0.28.0 | `MIT` | 허용형 | 아니오 |
| npm | semver | 6.3.2 | `ISC` | 허용형 | 아니오 |
| npm | serialize-javascript | 7.1.6 | `BSD-3-Clause` | 허용형 | 아니오 |
| npm | set-function-length | 1.2.2 | `MIT` | 허용형 | 아니오 |
| npm | set-function-name | 2.0.2 | `MIT` | 허용형 | 아니오 |
| npm | set-proto | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | shebang-command | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | shebang-regex | 3.0.0 | `MIT` | 허용형 | 아니오 |
| npm | side-channel | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | side-channel-list | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | side-channel-map | 1.0.1 | `MIT` | 허용형 | 아니오 |
| npm | side-channel-weakmap | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | siginfo | 2.0.0 | `ISC` | 허용형 | 예 |
| npm | signal-exit | 4.1.0 | `ISC` | 허용형 | 아니오 |
| npm | smob | 1.6.2 | `MIT` | 허용형 | 아니오 |
| npm | source-map | 0.8.0 | `BSD-3-Clause` | 허용형 | 아니오 |
| npm | source-map | 0.6.1 | `BSD-3-Clause` | 허용형 | 아니오 |
| npm | source-map-js | 1.3.0 | `BSD-3-Clause` | 허용형 | 아니오 |
| npm | source-map-support | 0.5.21 | `MIT` | 허용형 | 아니오 |
| npm | stackback | 0.0.2 | `MIT` | 허용형 | 예 |
| npm | std-env | 4.3.0 | `MIT` | 허용형 | 예 |
| npm | stop-iteration-iterator | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | string.prototype.matchall | 4.1.0 | `MIT` | 허용형 | 아니오 |
| npm | string.prototype.trim | 1.2.11 | `MIT` | 허용형 | 아니오 |
| npm | string.prototype.trimend | 1.0.10 | `MIT` | 허용형 | 아니오 |
| npm | string.prototype.trimstart | 1.0.8 | `MIT` | 허용형 | 아니오 |
| npm | stringify-object | 3.3.0 | `BSD-2-Clause` | 허용형 | 아니오 |
| npm | strip-comments | 2.0.1 | `MIT` | 허용형 | 아니오 |
| npm | strip-indent | 3.0.0 | `MIT` | 허용형 | 예 |
| npm | supports-preserve-symlinks-flag | 1.0.0 | `MIT` | 허용형 | 아니오 |
| npm | symbol-tree | 3.2.4 | `MIT` | 허용형 | 예 |
| npm | temp-dir | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | tempy | 0.6.0 | `MIT` | 허용형 | 아니오 |
| npm | terser | 5.51.4 | `BSD-2-Clause` | 허용형 | 아니오 |
| npm | tinybench | 2.9.0 | `MIT` | 허용형 | 예 |
| npm | tinyexec | 1.3.1 | `MIT` | 허용형 | 예 |
| npm | tinyglobby | 0.2.17 | `MIT` | 허용형 | 아니오 |
| npm | tinyrainbow | 3.2.0 | `MIT` | 허용형 | 예 |
| npm | tldts | 7.4.18 | `MIT` | 허용형 | 예 |
| npm | tldts-core | 7.4.18 | `MIT` | 허용형 | 예 |
| npm | tough-cookie | 6.0.2 | `BSD-3-Clause` | 허용형 | 예 |
| npm | tr46 | 6.0.0 | `MIT` | 허용형 | 예 |
| npm | type-fest | 0.16.0 | `(MIT OR CC0-1.0)` | 허용형 | 아니오 |
| npm | typed-array-buffer | 1.0.3 | `MIT` | 허용형 | 아니오 |
| npm | typed-array-byte-length | 1.0.3 | `MIT` | 허용형 | 아니오 |
| npm | typed-array-byte-offset | 1.0.5 | `MIT` | 허용형 | 아니오 |
| npm | typed-array-length | 1.0.8 | `MIT` | 허용형 | 아니오 |
| npm | typescript | 7.0.2 | `Apache-2.0` | 허용형 | 예 |
| npm | unbox-primitive | 1.1.0 | `MIT` | 허용형 | 아니오 |
| npm | undici | 7.30.1 | `MIT` | 허용형 | 예 |
| npm | undici-types | 7.24.6 | `MIT` | 허용형 | 예 |
| npm | unicode-canonical-property-names-ecmascript | 2.0.1 | `MIT` | 허용형 | 아니오 |
| npm | unicode-match-property-ecmascript | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | unicode-match-property-value-ecmascript | 2.2.1 | `MIT` | 허용형 | 아니오 |
| npm | unicode-property-aliases-ecmascript | 2.2.0 | `MIT` | 허용형 | 아니오 |
| npm | unique-string | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | universalify | 2.0.1 | `MIT` | 허용형 | 아니오 |
| npm | upath | 1.2.0 | `MIT` | 허용형 | 아니오 |
| npm | update-browserslist-db | 1.3.4 | `MIT` | 허용형 | 아니오 |
| npm | vite | 8.4.6 | `MIT` | 허용형 | 아니오 |
| npm | vite-plugin-pwa | 2.0.0 | `MIT` | 허용형 | 아니오 |
| npm | vitest | 4.1.12 | `MIT` | 허용형 | 예 |
| npm | w3c-xmlserializer | 5.0.0 | `MIT` | 허용형 | 예 |
| npm | webidl-conversions | 8.0.1 | `BSD-2-Clause` | 허용형 | 예 |
| npm | whatwg-mimetype | 5.0.0 | `MIT` | 허용형 | 예 |
| npm | whatwg-url | 16.0.1 | `MIT` | 허용형 | 예 |
| npm | which | 2.0.2 | `ISC` | 허용형 | 아니오 |
| npm | which-boxed-primitive | 1.1.1 | `MIT` | 허용형 | 아니오 |
| npm | which-builtin-type | 1.2.1 | `MIT` | 허용형 | 아니오 |
| npm | which-collection | 1.0.2 | `MIT` | 허용형 | 아니오 |
| npm | which-typed-array | 1.1.24 | `MIT` | 허용형 | 아니오 |
| npm | why-is-node-running | 2.3.0 | `MIT` | 허용형 | 예 |
| npm | workbox-background-sync | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-broadcast-update | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-build | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-cacheable-response | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-core | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-expiration | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-google-analytics | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-navigation-preload | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-precaching | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-range-requests | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-recipes | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-routing | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-strategies | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-streams | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-sw | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | workbox-window | 7.4.1 | `MIT` | 허용형 | 아니오 |
| npm | xml-name-validator | 5.0.0 | `Apache-2.0` | 허용형 | 예 |
| npm | xmlchars | 2.2.0 | `MIT` | 허용형 | 예 |
| npm | yallist | 3.1.1 | `ISC` | 허용형 | 아니오 |
| python | aiohappyeyeballs | 2.7.1 | `Python Software Foundation License` | 허용형 | 아니오 |
| python | aiohttp | 3.14.4 | `Apache-2.0 AND MIT` | 허용형 | 아니오 |
| python | aiosignal | 1.4.0 | `Apache Software License` | 허용형 | 아니오 |
| python | alembic | 1.20.1 | `MIT` | 허용형 | 아니오 |
| python | annotated-doc | 0.0.5 | `MIT` | 허용형 | 아니오 |
| python | annotated-types | 0.8.0 | `MIT` | 허용형 | 아니오 |
| python | anyio | 4.15.1 | `MIT` | 허용형 | 아니오 |
| python | attrs | 26.1.0 | `MIT` | 허용형 | 아니오 |
| python | backoff | 2.2.1 | `MIT License` | 허용형 | 아니오 |
| python | certifi | 2026.10.23 | `Mozilla Public License 2.0 (MPL 2.0)` | 약한 copyleft | 아니오 |
| python | cffi | 2.1.1 | `MIT-0` | 허용형 | 아니오 |
| python | charset-normalizer | 3.5.2 | `MIT` | 허용형 | 아니오 |
| python | click | 8.3.3 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | colorama | 0.4.6 | `BSD License` | 허용형 | 아니오 |
| python | cryptography | 50.0.2 | `Apache-2.0 OR BSD-3-Clause` | 허용형 | 아니오 |
| python | deepeval | 4.2.8 | `Apache Software License` | 허용형 | 아니오 |
| python | distro | 1.9.0 | `Apache Software License` | 허용형 | 아니오 |
| python | execnet | 2.1.2 | `MIT` | 허용형 | 아니오 |
| python | fastapi | 0.162.0 | `MIT` | 허용형 | 아니오 |
| python | frozenlist | 1.8.0 | `Apache-2.0` | 허용형 | 아니오 |
| python | googleapis-common-protos | 1.75.5 | `Apache-2.0` | 허용형 | 아니오 |
| python | grpcio | 1.84.0 | `Apache-2.0` | 허용형 | 아니오 |
| python | h11 | 0.16.0 | `MIT License` | 허용형 | 아니오 |
| python | httpcore | 1.0.9 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | httpcore2 | 2.13.1 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | httptools | 0.9.0 | `MIT` | 허용형 | 아니오 |
| python | httpx | 0.28.1 | `BSD License` | 허용형 | 아니오 |
| python | httpx2 | 2.13.1 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | idna | 3.20 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | iniconfig | 2.3.1 | `MIT` | 허용형 | 아니오 |
| python | Jinja2 | 3.1.6 | `BSD License` | 허용형 | 아니오 |
| python | jiter | 0.17.0 | `MIT` | 허용형 | 아니오 |
| python | jsonschema | 4.26.0 | `MIT` | 허용형 | 아니오 |
| python | jsonschema-specifications | 2025.9.1 | `MIT` | 허용형 | 아니오 |
| python | langfuse | 4.17.0 | `MIT` | 허용형 | 아니오 |
| python | Mako | 1.4.3 | `MIT` | 허용형 | 아니오 |
| python | markdown-it-py | 4.2.0 | `MIT License` | 허용형 | 아니오 |
| python | MarkupSafe | 3.0.4 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | mdurl | 0.1.2 | `MIT License` | 허용형 | 아니오 |
| python | multidict | 6.9.1 | `Apache License 2.0` | 허용형 | 아니오 |
| python | nest-asyncio | 1.6.0 | `BSD License` | 허용형 | 아니오 |
| python | openai | 3.26.0 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-api | 1.45.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-exporter-http-transport | 0.66b1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-exporter-otlp-common | 0.66b1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-exporter-otlp-proto-common | 1.45.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-exporter-otlp-proto-http | 1.45.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-proto | 1.45.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-sdk | 1.45.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | opentelemetry-semantic-conventions | 0.66b1 | `Apache-2.0` | 허용형 | 아니오 |
| python | packaging | 26.3 | `Apache-2.0 OR BSD-2-Clause` | 허용형 | 아니오 |
| python | pluggy | 1.6.0 | `MIT License` | 허용형 | 아니오 |
| python | portalocker | 4.4.0 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | posthog | 7.64.1 | `MIT` | 허용형 | 아니오 |
| python | prometheus_client | 0.26.0 | `Apache-2.0 AND BSD-2-Clause` | 허용형 | 아니오 |
| python | prompt_toolkit | 3.0.53 | `BSD License` | 허용형 | 아니오 |
| python | propcache | 0.5.4 | `Apache-2.0` | 허용형 | 아니오 |
| python | protobuf | 7.36.2 | `3-Clause BSD License` | 허용형 | 아니오 |
| python | psycopg | 3.3.6 | `LGPL-3.0-only` | 약한 copyleft | 아니오 |
| python | psycopg-binary | 3.3.6 | `LGPL-3.0-only` | 약한 copyleft | 아니오 |
| python | pycparser | 3.12 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | pydantic | 2.13.5 | `MIT` | 허용형 | 아니오 |
| python | pydantic-settings | 2.15.0 | `MIT` | 허용형 | 아니오 |
| python | pydantic_core | 2.46.5 | `MIT` | 허용형 | 아니오 |
| python | pyfiglet | 1.0.4 | `MIT License` | 허용형 | 아니오 |
| python | Pygments | 2.21.0 | `BSD-2-Clause` | 허용형 | 아니오 |
| python | pytest | 9.1.1 | `MIT` | 허용형 | 아니오 |
| python | pytest-asyncio | 1.4.0 | `Apache-2.0` | 허용형 | 아니오 |
| python | pytest-repeat | 0.9.4 | `Mozilla Public License 2.0 (MPL 2.0)` | 약한 copyleft | 아니오 |
| python | pytest-rerunfailures | 16.7 | `MPL-2.0` | 약한 copyleft | 아니오 |
| python | pytest-xdist | 3.8.0 | `MIT` | 허용형 | 아니오 |
| python | python-dotenv | 1.2.4 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | PyYAML | 6.0.3 | `MIT License` | 허용형 | 아니오 |
| python | questionary | 2.1.1 | `MIT License` | 허용형 | 아니오 |
| python | referencing | 0.37.0 | `MIT` | 허용형 | 아니오 |
| python | requests | 2.34.2 | `Apache Software License` | 허용형 | 아니오 |
| python | rich | 14.3.4 | `MIT License` | 허용형 | 아니오 |
| python | rpds-py | 2026.9.1 | `MIT` | 허용형 | 아니오 |
| python | setuptools | 84.0.0 | `MIT` | 허용형 | 아니오 |
| python | shellingham | 1.5.4 | `ISC License (ISCL)` | 허용형 | 아니오 |
| python | sniffio | 1.3.1 | `MIT License / Apache Software License` | 허용형 | 아니오 |
| python | SQLAlchemy | 2.1.6 | `MIT` | 허용형 | 아니오 |
| python | starlette | 1.10.0 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | tabulate | 0.9.0 | `MIT License` | 허용형 | 아니오 |
| python | tenacity | 9.2.1 | `Apache-2.0` | 허용형 | 아니오 |
| python | tqdm | 4.70.1 | `MPL-2.0 AND MIT` | 약한 copyleft | 아니오 |
| python | truststore | 0.10.4 | `MIT` | 허용형 | 아니오 |
| python | typer | 0.27.3 | `MIT` | 허용형 | 아니오 |
| python | typing-inspection | 0.4.4 | `MIT` | 허용형 | 아니오 |
| python | typing_extensions | 4.16.0 | `PSF-2.0` | 허용형 | 아니오 |
| python | tzdata | 2026.5 | `Apache-2.0` | 허용형 | 아니오 |
| python | urllib3 | 2.8.0 | `MIT` | 허용형 | 아니오 |
| python | uvicorn | 0.54.0 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | watchfiles | 1.3.0 | `MIT License` | 허용형 | 아니오 |
| python | wcwidth | 0.9.2 | `MIT License` | 허용형 | 아니오 |
| python | websockets | 17.3 | `BSD-3-Clause` | 허용형 | 아니오 |
| python | wheel | 0.48.0 | `MIT` | 허용형 | 아니오 |
| python | wrapt | 2.5.0 | `BSD-2-Clause` | 허용형 | 아니오 |
| python | yarl | 1.25.1 | `Apache-2.0` | 허용형 | 아니오 |

</details>
