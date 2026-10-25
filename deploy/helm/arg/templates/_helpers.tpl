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
