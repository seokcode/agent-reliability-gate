import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";
import type { ApiKeyRow } from "./api";
import { TokenHelp } from "./ApiApp";

const fmt = (x: string) => new Date(x).toLocaleString("ko-KR");
const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Status = "active" | "revoked" | "expired";

function statusOf(k: ApiKeyRow): Status {
  if (k.revoked_at) return "revoked";
  if (!k.active || (k.expires_at && new Date(k.expires_at).getTime() <= Date.now())) return "expired";
  return "active";
}

const STATUS_LABEL: Record<Status, string> = {
  active: "활성",
  revoked: "폐기됨",
  expired: "만료됨",
};
const STATUS_TONE: Record<Status, string> = {
  active: "tone-good",
  revoked: "tone-bad",
  expired: "tone-warn",
};

export default function ApiKeysScreen() {
  const [keys, setKeys] = useState<ApiKeyRow[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [days, setDays] = useState("");
  const [creating, setCreating] = useState(false);

  // 전체 토큰은 생성 직후 이 state 에만 존재하고 '닫기' 시 제거된다.
  const [token, setToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [revoking, setRevoking] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api.listKeys();
      setKeys(Array.isArray(rows) ? rows : []);
      setLoadError(null);
    } catch (e) {
      setLoadError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setCreating(true);
    setActionError(null);
    try {
      const n = days.trim() === "" ? undefined : Number(days);
      const created = await api.createKey({ name: trimmed, expires_in_days: n });
      setToken(created.token);
      setCopied(false);
      setName("");
      setDays("");
      await load();
    } catch (err) {
      setActionError(errMsg(err));
    } finally {
      setCreating(false);
    }
  }

  async function onCopy() {
    if (!token) return;
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
    } catch (err) {
      setActionError(`복사 실패: ${errMsg(err)}`);
    }
  }

  async function onRevoke(k: ApiKeyRow) {
    if (!window.confirm(`API 키 ${k.masked} 를 폐기할까요? 되돌릴 수 없습니다.`)) return;
    setRevoking(k.id);
    setActionError(null);
    try {
      await api.revokeKey(k.id);
      await load();
    } catch (err) {
      setActionError(errMsg(err));
    } finally {
      setRevoking(null);
    }
  }

  return (
    <section aria-labelledby="keys-h">
      <h2 id="keys-h">API 키</h2>
      <p className="muted">CI/머신 인증용 API 키를 발급하고 폐기합니다.</p>

      <form onSubmit={onCreate} aria-label="API 키 생성" className="field-row">
        <div className="field">
          <label htmlFor="apikey-name">이름</label>
          <input id="apikey-name" name="name" type="text" required value={name}
                 onChange={(e) => setName(e.target.value)} placeholder="예: github-actions" />
        </div>
        <div className="field">
          <label htmlFor="apikey-days">만료(일)</label>
          <input id="apikey-days" name="expires_in_days" type="number" min={1} step={1} value={days}
                 onChange={(e) => setDays(e.target.value)} placeholder="비우면 만료 없음" />
        </div>
        <button type="submit" className="btn-primary" disabled={creating || !name.trim()}>
          {creating ? "생성 중…" : "키 생성"}
        </button>
      </form>

      {actionError && (
        <p role="alert" className="error">
          {actionError}
        </p>
      )}

      {token && (
        <div
          role="status"
          style={{
            margin: "1rem 0",
            padding: "1rem",
            border: "2px solid var(--warn)",
            background: "var(--warn-bg)",
            borderRadius: 6,
          }}
        >
          <strong>새 API 키가 생성되었습니다.</strong>
          <p className="error">
            이 토큰은 다시 표시되지 않습니다. 지금 복사해 안전한 곳에 보관하세요.
          </p>
          <code style={{ wordBreak: "break-all", display: "block", margin: "0.5rem 0" }}>{token}</code>
          <button type="button" onClick={onCopy}>
            {copied ? "복사됨" : "복사"}
          </button>{" "}
          <button
            type="button"
            onClick={() => {
              setToken(null);
              setCopied(false);
            }}
          >
            닫기(완료)
          </button>
        </div>
      )}

      <h3>발급된 키</h3>
      {loadError ? (
        <p role="alert" className="error">
          {loadError}
        </p>
      ) : keys === null ? (
        <p className="muted">불러오는 중…</p>
      ) : keys.length === 0 ? (
        <p className="muted">발급된 API 키가 없습니다.</p>
      ) : (
        <table className="cases">
          <thead>
            <tr>
              <th>키</th>
              <th>이름(subject)</th>
              <th>생성일</th>
              <th>마지막 사용</th>
              <th>만료</th>
              <th>상태</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => {
              const st = statusOf(k);
              return (
                <tr key={k.id}>
                  <td>
                    <code>{k.masked}</code>
                  </td>
                  <td>{k.subject}</td>
                  <td>{fmt(k.created_at)}</td>
                  <td>{k.last_used_at ? fmt(k.last_used_at) : <span className="muted">사용 기록 없음</span>}</td>
                  <td>{k.expires_at ? fmt(k.expires_at) : <span className="muted">만료 없음</span>}</td>
                  <td>
                    <span className={`pill ${STATUS_TONE[st]}`}>{STATUS_LABEL[st]}</span>
                  </td>
                  <td>
                    {st === "active" && (
                      <button
                        type="button"
                        aria-label={`폐기: ${k.masked}`}
                        disabled={revoking === k.id}
                        onClick={() => onRevoke(k)}
                      >
                        폐기
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      <TokenHelp />
    </section>
  );
}
