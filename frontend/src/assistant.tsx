import { useEffect, useRef, useState } from "react";
import { date, errorText, useAccount, type Settings } from "./account";
import { Link } from "./catalog";
import { display } from "./comparison";

type Answer = {
  status: "proposal" | "clarify"; text: string; questions: string[];
  changes: Partial<Settings>;
};
type Turn = { question: string; answer: Answer };
type Props = {
  page: boolean; panel: boolean; close: () => void;
  settings: Settings; apply: (next: Settings) => void;
};
const examples = ["Для семьи с детьми", "Молодой специалист", "Работаю из дома", "Лимит 400 000 ₽ за м²"];

export function Assistant({ page, panel, close, settings, apply }: Props) {
  const {user, library, request, refresh, loading} = useAccount();
  const [dialog, setDialog] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<Partial<Settings> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [turns, page, panel]);
  function reset() {
    setDialog(null); setTurns([]); setPreview(null); setMessage(""); setError("");
  }
  async function run(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); } catch (reason) { setError(errorText(reason)); }
    finally { setBusy(false); }
  }
  function send() {
    if (!message.trim() || busy || preview) return;
    void run(async () => {
      const turn = await request<Turn & {dialog_id: number | null}>("chat", "POST",
        { message, settings, dialog_id: dialog });
      setTurns(prev => [...prev, turn]);
      setMessage(""); setDialog(turn.dialog_id);
      setPreview(turn.answer.status === "proposal" ? turn.answer.changes : null);
      await refresh();
    });
  }
  function open(id: number) {
    void run(async () => {
      const history = await request<Turn[]>(`dialogs/${id}`);
      reset(); setTurns(history); setDialog(id);
    });
  }
  function remove(id: number) {
    if (!window.confirm("Удалить диалог вместе с историей?")) return;
    void run(async () => {
      await request(`dialogs/${id}`, "DELETE");
      if (dialog === id) reset();
      await refresh();
    });
  }
  if (!page && !panel) return null;
  const draft = { ...settings, ...preview, weights: { ...settings.weights, ...preview?.weights } };
  const valid = Object.values(draft.weights).some(weight => weight > 0) &&
    (draft.max_price === null || (Number.isSafeInteger(draft.max_price) && draft.max_price > 0));
  return <section className={page ? "chat-page" : "chat-popup panel"} aria-label="Помощник">
    <div className={page ? "panel chat-main" : "chat-main"}>
      <div className="heading"><h2>Помощник</h2>
        <button className="link" disabled={busy} onClick={reset}>Новый диалог</button>
        {!page && <button className="link" onClick={close}>Закрыть</button>}
      </div>
      <p className="demo">Демонстрационный режим — ИИ не подключён</p>
      <p className="hint">Подбираю веса и лимит по ключевым словам. Изменения требуют подтверждения.
        {user ? " Сообщения сохраняются в вашем аккаунте." : " Гостевой чат доступен до обновления страницы или входа."}</p>
      {!turns.length && <div className="examples">{examples.map(text =>
        <button key={text} onClick={() => setMessage(text)}>{text}</button>)}</div>}
      <div className="messages" role="log" ref={log}>{turns.map((turn, i) => <div key={i}>
        <p className="question">{turn.question}</p><p>{turn.answer.text} {turn.answer.questions.join(" ")}</p>
        {!preview && turn.answer.status === "proposal" &&
          <button className="link" disabled={busy} onClick={() => setPreview(turn.answer.changes)}>Просмотреть предложение</button>}
      </div>)}</div>
      {preview && <div className="proposal">
        <h3>Предпросмотр настроек</h3>
        {Object.entries(draft.weights).map(([group, weight]) => <label key={group}>
          <span>{group} · {display(settings.weights[group])} → <b>{display(weight)}</b></span>
          <input type="range" min="0" max="100" aria-label={`Предложение · ${group}`} value={weight} style={{ backgroundSize: weight + "% 3px" }}
            onChange={e => setPreview({...preview, weights: {...preview.weights, [group]: Number(e.target.value)}})} />
        </label>)}
        <label>Лимит, ₽/м² · сейчас {settings.max_price === null ? "без ограничения" : display(settings.max_price)}
          <input type="number" min="1" step="1" placeholder="Без ограничения" value={draft.max_price ?? ""}
            onChange={e => setPreview({...preview, max_price: e.target.value ? Number(e.target.value) : null})} />
        </label>
        {!valid && <p className="error">Укажите положительный вес и целый лимит от 1 ₽ или очистите лимит.</p>}
        <div className="actions-row">
          <button className="primary" disabled={!valid || busy} onClick={() => {setPreview(null); apply(draft);}}>Применить к карте</button>
          <button className="link" onClick={() => setPreview(null)}>Отменить</button>
        </div>
      </div>}
      {!preview && <form className="chat-input" onSubmit={e => {e.preventDefault(); send();}}>
        <input aria-label="Сообщение помощнику" placeholder="Например, увеличь вес транспорта" maxLength={600}
          value={message} onChange={e => setMessage(e.target.value)} disabled={busy} />
        <button className="primary" disabled={busy || loading || !message.trim()}>Отправить</button>
      </form>}
      {error && <p className="error" role="alert">{error}</p>}
      {!page && <Link path="/assistant">Открыть на странице</Link>}
    </div>
    {page && <aside className="panel chat-history"><h2>История</h2>
      {!library.dialogs.length && <p className="hint">{user ? "Здесь появятся ваши диалоги." : "Войдите, чтобы сохранять диалоги."}</p>}
      {library.dialogs.map(d => <div key={d.id} className={dialog === d.id ? "current-dialog" : ""}>
        <button className="link" disabled={busy} onClick={() => open(d.id)}>{d.title}<small>{date(d.updated)}</small></button>
        <button className="link" disabled={busy} aria-label={`Удалить диалог · ${d.title}`} onClick={() => remove(d.id)}>×</button>
      </div>)}
    </aside>}
  </section>;
}
