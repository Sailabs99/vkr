import { useState } from "react";
import { date, errorText, useAccount, type Scenario, type Settings } from "./account";
import { Actions, Link, districtPath, priceText, type Selection } from "./catalog";
import { display } from "./comparison";
import type { Data, Result } from "./main";

type Preset = { settings: Settings; districts: string[] };
export function SaveForm({ settings, districts, disabled }: Preset & { disabled: boolean }) {
  const {user, request, refresh, login} = useAccount();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const title = districts.length ? "Сохранить сравнение" : "Сохранить сценарий";
  if (!user) return <button className="link" onClick={login}>{title}</button>;
  async function save() {
    setBusy(true); setFeedback("");
    try {
      await request("scenarios", "POST", { settings, districts, name });
      await refresh(); setName(""); setFeedback("Сохранено в разделе «Избранное».");
    } catch (reason) { setFeedback(errorText(reason)); }
    finally { setBusy(false); }
  }
  return <details className="save-form"><summary>{title}</summary>
    <form onSubmit={e => {e.preventDefault(); void save();}}>
      <label>Название<input required maxLength={70} value={name} onChange={e => {setName(e.target.value); setFeedback("");}} /></label>
      <button className="primary" disabled={!name.trim() || busy || disabled}>Сохранить</button>
    </form>
    {feedback && <p className="hint" role="status">{feedback}</p>}
  </details>;
}

function SavedItem({ item, current, data, restore, ready }: {
  item: Scenario; current: Preset; data: Data; restore: (item: Scenario) => void; ready: boolean;
}) {
  const { request, refresh } = useAccount();
  const [name, setName] = useState(item.name);
  const [replace, setReplace] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const comparison = item.districts.length > 0;
  const districts = item.districts.map(id => data.districts.find(d => d.district_id === id));
  const unavailable = districts.some(d => !d) || data.groups.some(g => !(g in item.settings.weights))
    || item.settings.required.some(r => !data.requirements.includes(r));
  async function update(remove = false) {
    if (remove && !window.confirm(`Удалить «${item.name}»?`)) return;
    setBusy(true); setError("");
    try {
      const body = { name, settings: replace ? current.settings : item.settings,
        districts: comparison && replace ? current.districts : item.districts };
      await request(`scenarios/${item.id}`, remove ? "DELETE" : "PUT", remove ? undefined : body);
      await refresh(); setEditing(false); setReplace(false);
    } catch (reason) { setError(errorText(reason)); }
    finally { setBusy(false); }
  }
  return <article className="panel saved-item">
    <small>{comparison ? "Сравнение" : "Сценарий"} · {date(item.created)} · обновлено {date(item.updated)}</small>
    <h3>{item.name}</h3>
    {comparison && <p>{districts.map(d => d?.name ?? "Район недоступен").join(" · ")}</p>}
    <p>{item.settings.max_price === null ? "Без лимита" : `До ${display(item.settings.max_price)} ₽/м²`}
      {item.settings.required.length > 0 && ` · ${item.settings.required.join(", ")}`}</p>
    <p className="hint">{Object.entries(item.settings.weights).map(([g,w]) => `${g} ${w}`).join(" · ")}</p>
    {unavailable && <p className="error">Некоторые параметры больше недоступны. Замените их текущими настройками.</p>}
    {editing ? <form onSubmit={e => {e.preventDefault(); void update();}}>
      <label>Название<input required maxLength={70} value={name} onChange={e => setName(e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={replace} onChange={e => setReplace(e.target.checked)} />
        Заменить настройки текущими{comparison && " вместе с выбранными районами"}</label>
      {replace && comparison && current.districts.length < 2 && <p className="hint">Сначала выберите 2–4 района на карте.</p>}
      <button className="primary" disabled={busy || !name.trim() || (replace && (!ready || (comparison && current.districts.length < 2)))}>Сохранить</button>
      <button className="link" type="button" onClick={() => {setEditing(false); setReplace(false); setName(item.name);}}>Отмена</button>
    </form> : <div className="actions-row">
      <button className="primary" disabled={busy || unavailable} onClick={() => restore(item)}>Открыть</button>
      <button className="link" disabled={busy} onClick={() => setEditing(true)}>Изменить</button>
      <button className="link" disabled={busy} onClick={() => update(true)}>Удалить</button>
    </div>}
    {error && <p className="error" role="alert">{error}</p>}
  </article>;
}

export function Saved({ current, data, selection, results, restore, ready }: {
  current: Preset; data: Data; selection: Selection; results: Map<string, Result>;
  restore: (item: Scenario) => void; ready: boolean;
}) {
  const { user, loading, login, library } = useAccount();
  if (loading) return <main className="boot">Загрузка…</main>;
  const favorites = data.districts.filter(d => library.favorites.includes(d.district_id));
  return <main className="catalog saved">
    <section className="panel">
      <h2>Избранное и сценарии</h2>
      {!user ? <>
        <p>Войдите, чтобы сохранять районы, настройки подбора и сравнения.</p>
        <button className="primary" onClick={login}>Войти в аккаунт</button>
      </> : <p className="hint">При открытии оценки пересчитываются по текущим данным · {data.version.slice(0,12)}.</p>}
    </section>
    {user && <>
      <h2>Избранные районы · {favorites.length}</h2>
      {!favorites.length && <p>Отметьте звёздочкой район в <Link path="/districts">каталоге</Link> или на карте.</p>}
      <div className="catalog-grid">{favorites.map(d => <article key={d.id} className="panel district-card">
        <div className="heading"><span>{d.area} округ</span>
          <b className="district-points">{display(results.get(d.id)?.score)}</b></div>
        <h3><Link path={districtPath(d)}>{d.name}</Link></h3><p>{priceText(d)}</p>
        <p className="hint">{results.get(d.id)?.reasons.join(". ")}</p>
        <Actions district={d} selection={selection} />
      </article>)}</div>
      <h2>Сценарии и сравнения · {library.scenarios.length}</h2>
      {!library.scenarios.length && <p>Сохраните текущие настройки в панели подбора или в разделе сравнения <Link path="/">на карте</Link>.</p>}
      <div className="catalog-grid">{library.scenarios.map(item => <SavedItem key={item.id} item={item}
        data={data} current={current} ready={ready} restore={restore} />)}</div>
    </>}
  </main>;
}
