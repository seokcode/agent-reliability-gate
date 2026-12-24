{{- define "arg.labels" -}}
app.kubernetes.io/part-of: arg
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{/* 이미지 참조: digest 가 있으면 repo@digest. 없으면 allowTag=true 일 때만 repo:tag, 아니면 설치를 실패시킨다(배포는 digest 고정). */}}
{{- define "arg.image" -}}
{{- $i := .img -}}
{{- if $i.digest -}}
{{- printf "%s@%s" $i.repository $i.digest -}}
{{- else if and .root.Values.image.allowTag $i.tag -}}
{{- printf "%s:%s" $i.repository $i.tag -}}
{{- else -}}
{{- fail (printf "이미지 %s 는 digest 가 필요하다(image.*.digest=sha256:...). 로컬 개발에서만 image.allowTag=true 와 tag 를 쓴다." $i.repository) -}}
{{- end -}}
{{- end -}}

{{/* NetworkPolicy 필수 값 검증. 비어 있으면 조용히 잘못된 netpol 로 설치되는 것을 막는다(#8).
     - dbPodLabels: 비면 DB egress 의 podSelector 가 모든 파드를 매칭해 격리가 무너진다.
     - kubeApiCidr: executor=k8s 면 API 가 Job 을 만들러 kube-apiserver 로 나가야 한다. 비면 egress 규칙이 통째로 누락돼 Job 생성이 조용히 막힌다. */}}
{{- define "arg.validateNetworkPolicy" -}}
{{- if .Values.networkPolicy.enabled -}}
{{- if .Values.web.proxyApi -}}
{{- fail "web.proxyApi 는 로컬 전용이라 networkPolicy.enabled=true 와 함께 쓸 수 없다(웹 파드의 egress 가 막혀 있다). Ingress 가 /v1·/auth 를 API 로 보내게 한다." -}}
{{- end -}}
{{- if and (not .Values.localPostgres.enabled) (not .Values.networkPolicy.externalDb.cidr) (not .Values.networkPolicy.dbPodLabels) -}}
{{- fail "외부 DB 를 쓰는데(localPostgres.enabled=false) networkPolicy.externalDb.cidr 도 networkPolicy.dbPodLabels 도 비었다. 클러스터 밖 DB 면 --set networkPolicy.externalDb.cidr=<DB IP 또는 서브넷 CIDR>, 클러스터 안 인프라 DB 면 그 파드 라벨을 넣어라. 비우면 API·migrate·백업이 DB 로 나가지 못한다." -}}
{{- end -}}
{{- if and .Values.localPostgres.enabled (not .Values.networkPolicy.dbPodLabels) -}}
{{- fail "networkPolicy.dbPodLabels 가 비었다. DB 파드의 실제 라벨을 넣어야 DB egress 가 그 파드로만 제한된다(예: --set networkPolicy.dbPodLabels.app\\.kubernetes\\.io/name=arg-postgres)." -}}
{{- end -}}
{{- if and (eq .Values.api.executor "k8s") (not .Values.networkPolicy.kubeApiCidr) -}}
{{- fail "networkPolicy.kubeApiCidr 가 비었다. executor=k8s 면 API 가 평가 Job 을 만들러 kube-apiserver 로 나가야 한다. K3s 노드 private IP 를 넣어라(예: --set networkPolicy.kubeApiCidr=10.0.0.5/32). netpol 을 안 쓰는 로컬은 networkPolicy.enabled=false 로 둔다." -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* DB 출처 상호배타(#16). localPostgres.enabled=true 면 차트가 arg-db Secret 을 만들어 API 가 그것을 읽어야 한다.
     api.secrets.databaseUrl 이 다른 Secret(외부 DB 용)을 가리키면 '로컬 DB 를 띄웠는데 API 는 다른 DB 로 접속'하는 조용한 불일치가 생기므로 설치를 막는다. */}}
{{- define "arg.validateDatabaseSource" -}}
{{- if .Values.localPostgres.enabled -}}
{{- if or (ne .Values.api.secrets.databaseUrl.name .Values.localPostgres.dbSecret.name) (ne .Values.api.secrets.databaseUrl.key .Values.localPostgres.dbSecret.key) -}}
{{- fail (printf "localPostgres.enabled=true 인데 api.secrets.databaseUrl(%s/%s)이 로컬 DB Secret(%s/%s)과 다르다. 외부 PostgreSQL 을 쓰려면 localPostgres.enabled=false 로 하고 api.secrets.databaseUrl 이 가리키는 Secret 을 직접 만들어라(docs/external-db.md)." .Values.api.secrets.databaseUrl.name .Values.api.secrets.databaseUrl.key .Values.localPostgres.dbSecret.name .Values.localPostgres.dbSecret.key) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* OTLP 헤더 Secret 은 엔드포인트가 있을 때만 의미가 있다. 헤더만 주고 엔드포인트를 비우면 조용히 무시되므로 막는다. */}}
{{- define "arg.validateOtlp" -}}
{{- if and .Values.api.secrets.otlpHeaders.name (not .Values.api.otlpEndpoint) -}}
{{- fail "api.secrets.otlpHeaders 가 있는데 api.otlpEndpoint 가 비었다. OTLP 를 켜려면 엔드포인트를 함께 주어라(docs/monitoring.md)." -}}
{{- end -}}
{{- end -}}

{{- define "arg.podSecurity" -}}
runAsNonRoot: true
runAsUser: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "arg.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}

{{- define "arg.pullSecrets" -}}
{{- with .Values.image.pullSecrets }}
imagePullSecrets:
{{- range . }}
  - name: {{ . }}
{{- end }}
{{- end }}
{{- end -}}


{{/* DB 로 나가는 egress 규칙(API·migrate·백업·부트스트랩 공통).
     externalDb.cidr 가 있으면 클러스터 밖 DB(그 CIDR:port)만, 없으면 클러스터 안 DB 파드(번들 DB 는 릴리스 네임스페이스, 아니면 dbNamespace)의 5432 만 연다.
     외부 DB 를 쓰면서 클러스터 안 DB 규칙까지 남기지 않도록 둘 중 하나만 렌더한다. */}}
{{- define "arg.dbEgress" -}}
{{- if .Values.networkPolicy.externalDb.cidr -}}
# 클러스터 밖 외부 DB(networkPolicy.externalDb). 이 CIDR 하나와 지정한 포트만 연다.
- to:
    - ipBlock:
        cidr: {{ .Values.networkPolicy.externalDb.cidr | quote }}
  ports:
    - port: {{ .Values.networkPolicy.externalDb.port }}
      protocol: TCP
{{- else -}}
# 클러스터 안 ARG PostgreSQL(dbPodLabels 파드, 5432 만). 번들 DB 는 항상 릴리스 네임스페이스에 있다
- to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: {{ ternary .Release.Namespace .Values.networkPolicy.dbNamespace .Values.localPostgres.enabled }}
      podSelector:
        matchLabels:
          {{- toYaml .Values.networkPolicy.dbPodLabels | nindent 10 }}
  ports:
    - port: 5432
      protocol: TCP
{{- end -}}
{{- end -}}

{{/* Non-public IPv4 ranges excluded from the "public internet" egress rules (API upstream, eval Job).
     Private RFC1918 plus cloud metadata (169.254.169.254 issues instance credentials), CGNAT, loopback, "this network". */}}
{{- define "arg.publicEgressExcept" -}}
["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"]
{{- end -}}

{{/* 모델 게이트웨이 주소: api.upstream.litellmBaseUrl 이 있으면 그것, 없고 클러스터 안 LiteLLM(gateway.litellm)이 켜져 있으면 그 서비스, 둘 다 아니면 빈 문자열. */}}
{{- define "arg.gatewayUrl" -}}
{{- if .Values.api.upstream.litellmBaseUrl -}}
{{- .Values.api.upstream.litellmBaseUrl -}}
{{- else if .Values.gateway.litellm.enabled -}}
{{- printf "http://arg-litellm.%s.svc:4000" .Release.Namespace -}}
{{- end -}}
{{- end -}}

{{/* 게이트웨이 네트워크 정책 대상: networkPolicy.gateway 를 직접 줬으면 그것, 아니면 클러스터 안 LiteLLM 이 켜져 있을 때 릴리스 네임스페이스의 arg-litellm 파드. */}}
{{- define "arg.gatewayNamespace" -}}
{{- if .Values.networkPolicy.gateway.namespace -}}
{{- .Values.networkPolicy.gateway.namespace -}}
{{- else if .Values.gateway.litellm.enabled -}}
{{- .Release.Namespace -}}
{{- end -}}
{{- end -}}

{{- define "arg.gatewayPodLabels" -}}
{{- if .Values.networkPolicy.gateway.podLabels -}}
{{- toYaml .Values.networkPolicy.gateway.podLabels -}}
{{- else if .Values.gateway.litellm.enabled -}}
app.kubernetes.io/name: arg-litellm
{{- end -}}
{{- end -}}


{{/* DB server certificate verification (#355). When database.caSecret.name is set, libpq clients get the CA through
     PGSSLROOTCERT, so the URL can use sslmode=verify-full without a file path. Empty name renders nothing. */}}
{{- define "arg.dbCaEnv" -}}
{{- if .Values.database.caSecret.name }}
- name: PGSSLROOTCERT
  value: /etc/arg/db-ca/{{ .Values.database.caSecret.key }}
{{- end }}
{{- end -}}

{{- define "arg.dbCaMount" -}}
{{- if .Values.database.caSecret.name }}
- { name: db-ca, mountPath: /etc/arg/db-ca, readOnly: true }
{{- end }}
{{- end -}}

{{- define "arg.dbCaVolume" -}}
{{- if .Values.database.caSecret.name }}
- name: db-ca
  secret:
    secretName: {{ .Values.database.caSecret.name }}
    items: [{ key: {{ .Values.database.caSecret.key }}, path: {{ .Values.database.caSecret.key }} }]
{{- end }}
{{- end -}}
