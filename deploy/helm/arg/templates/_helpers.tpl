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
{{- if not .Values.networkPolicy.dbPodLabels -}}
{{- fail "networkPolicy.dbPodLabels 가 비었다. 인프라가 만든 DB 파드의 실제 라벨을 넣어야 DB egress 가 그 파드로만 제한된다(예: --set networkPolicy.dbPodLabels.app\\.kubernetes\\.io/name=arg-postgres)." -}}
{{- end -}}
{{- if and (eq .Values.api.executor "k8s") (not .Values.networkPolicy.kubeApiCidr) -}}
{{- fail "networkPolicy.kubeApiCidr 가 비었다. executor=k8s 면 API 가 평가 Job 을 만들러 kube-apiserver 로 나가야 한다. K3s 노드 private IP 를 넣어라(예: --set networkPolicy.kubeApiCidr=10.0.0.5/32). netpol 을 안 쓰는 로컬은 networkPolicy.enabled=false 로 둔다." -}}
{{- end -}}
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
