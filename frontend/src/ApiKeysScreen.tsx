import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";
import type { ApiKeyRow } from "./api";
import { TokenHelp } from "./ApiApp";
import { Callout, EmptyLine, KpiCard, KpiGrid, PageHeader, Panel, Split } from "./layout";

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

export default function ApiKeysScreen({ embedded = false }: { embedded?: boolean }) {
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

  const count = (st: Status) => (keys ?? []).filter((k) => statusOf(k) === st).length;
  const lastUsed = (keys ?? []).map((k) => k.last_used_at).filter((x): x is string => !!x).sort().pop();

  return (
    <div className="stack">
      {!embedded && <PageHeader eyebrow="KEYS" title="API 키" desc="CI·머신 인증용 키를 발급하고 폐기합니다." />}
      {keys && keys.length > 0 && (
        <KpiGrid compact>
          <KpiCard label="활성" tone="good" value={`${count("active")}개`} />
          <KpiCard label="만료" tone="warn" value={`${count("expired")}개`} />
          <KpiCard label="폐기" tone="bad" value={`${count("revoked")}개`} />
          <KpiCard label="최근 사용" tone="muted" value={lastUsed ? fmt(lastUsed) : "없음"} />
        </KpiGrid>
      )}
      <Split ratio="2-3">
        <Panel title="새 키 만들기" id="keys-new">
          <form onSubmit={onCreate} aria-label="API 키 생성">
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
            <button type="submit" className="btn-primary btn-block" disabled={creating || !name.trim()}>
              {creating ? "생성 중…" : "키 생성"}
            </button>
          </form>
        </Panel>
        <Panel title="발급된 키" id="keys-list" flush={!!keys && keys.length > 0}>
          {loadError ? (
            <p role="alert" className="error">{loadError}</p>
          ) : keys === null ? (
            <EmptyLine>불러오는 중…</EmptyLine>
          ) : keys.length === 0 ? (
            <EmptyLine>발급된 API 키가 없습니다.</EmptyLine>
          ) : (
            <div className="scroll">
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
                        <td><code>{k.masked}</code></td>
                        <td>{k.subject}</td>
                        <td className="nowrap">{fmt(k.created_at)}</td>
                        <td className="nowrap">{k.last_used_at ? fmt(k.last_used_at) : <span className="muted">사용 기록 없음</span>}</td>
                        <td className="nowrap">{k.expires_at ? fmt(k.expires_at) : <span className="muted">만료 없음</span>}</td>
                        <td><span className={`pill ${STATUS_TONE[st]}`}>{STATUS_LABEL[st]}</span></td>
                        <td>
                          {st === "active" && (
                            <button type="button" aria-label={`폐기: ${k.masked}`} disabled={revoking === k.id} onClick={() => onRevoke(k)}>
                              폐기
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </Split>

      {actionError && <p role="alert" className="error">{actionError}</p>}

      {token && (
        <div role="status">
          <Callout tone="accent" title="새 API 키가 생성되었습니다.">
            <p className="error">이 토큰은 다시 표시되지 않습니다. 지금 복사해 안전한 곳에 보관하세요.</p>
            <code style={{ wordBreak: "break-all", display: "block", margin: "0.5rem 0" }}>{token}</code>
            <button type="button" onClick={onCopy}>{copied ? "복사됨" : "복사"}</button>{" "}
            <button type="button" onClick={() => { setToken(null); setCopied(false); }}>닫기(완료)</button>
          </Callout>
        </div>
      )}

      {!embedded && <TokenHelp />}
    </div>
  );
}
