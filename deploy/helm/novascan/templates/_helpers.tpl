{{- define "novascan.fullname" -}}
{{- printf "%s" .Release.Name | trunc 50 | trimSuffix "-" -}}
{{- end -}}

{{- define "novascan.labels" -}}
app.kubernetes.io/name: novascan
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "novascan.selector" -}}
app.kubernetes.io/name: novascan
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "novascan.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{ .Values.secrets.existingSecret }}
{{- else -}}
{{ include "novascan.fullname" . }}-secrets
{{- end -}}
{{- end -}}
