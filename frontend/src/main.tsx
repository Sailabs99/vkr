import { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import L from "leaflet";
import type { FeatureCollection } from "geojson";
import { Profile } from "./profile";
import { PriceSource } from "./price-source";
import { Icon } from "./icon";
import { Comparison, display, extremes, share } from "./comparison";
import { Catalog, Link, districtPath, navigate, searchKey, slugFromPath } from "./catalog";
import { DistrictPage } from "./district";
import { AccountProvider, Favorite, useAccount, type Scenario, type Settings } from "./account";
import { SaveForm, Saved } from "./saved";
import { Assistant } from "./assistant";
import "leaflet/dist/leaflet.css";
import "./style.css";

export type District = {
  flags: Record<string, boolean | null>;
  infrastructure: Record<"metro" | "rail" | "adult" | "child" | "sport" | "park", number | null>;
  school_score: number;
  id: string; district_id: string; name: string; area: string; slug: string; metrics: Record<string, number | null>; price: number | null; listing_count: number | null };
export type Result = {
  weights: Record<string, number>;
  group_scores: Record<string, number | null>;
  rank: number | null;
  version: string;
  id: string;
  score: number | null;
  status: "eligible" | "excluded" | "missing";
  reasons: string[];
  contributions: Record<string, number | null>;
};
type Metric = { label: string; updated: string; source: string; direction: "min" | "max" };
export type Data = {
  metadata: { sources: { price: { url: string; origin: string; period: string; primary_url?: string } } };
  means: Record<string, number | null>;
  version: string;
  report: { confirmed: Record<string, number>; active: Record<string, string[]>; disabled: Record<string, string>; disabled_groups: string[] };
  districts: District[]; groups: string[]; requirements: string[]; metrics: Record<string, Metric>;
};
const versionError = "Набор данных изменился. Обновите страницу для нового расчёта.";

const colors = ["#c4dabf", "#90c3a6", "#54a588", "#227c69", "#084f41"];
const missingColor = "#aba69f";
const excludedColor = "#b2b0ac";
const color = (result: Result | undefined) => {
  if (result?.status === "excluded") return excludedColor;
  if (result?.status === "missing") return "url(#missing-district)";
  if (!result || result.score == null) return excludedColor;
  return colors[Math.min(4, Math.floor(result.score / 20))];
};
const resultLabel = (result?: Result) => {
  if (!result) return "Оценка недоступна";
  if (result.status === "eligible") return `${display(result.score)} из 100`;
  return result.reasons.join(". ");
};

async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : "Не удалось получить данные. Проверьте запуск сервера.");
  }
  return response.json();
}

function DistrictMap({ geometry, districts, results, selected, onSelect }: {
  geometry: FeatureCollection; districts: Map<string, District>; results: Map<string, Result>;
  selected: string | null; onSelect: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const polygons = useRef(new Map<string, L.Polygon>());
  const view = useRef<{ map: L.Map; bounds: L.LatLngBounds } | null>(null);
  const [query, setQuery] = useState("");
  const term = searchKey(query);
  const matches = term ? Array.from(districts.values()).filter(d => searchKey(d.name).includes(term))
    .sort((a, b) => searchKey(a.name).indexOf(term) - searchKey(b.name).indexOf(term)
      || a.name.localeCompare(b.name, "ru")).slice(0, 7) : [];
  function choose(id: string) {
    setQuery("");
    onSelect(id);
  }

  useEffect(() => {
    if (!container.current) return;
    const instance = L.map(container.current, {
      attributionControl: false, minZoom: 8, maxZoom: 15, zoomSnap: 0.25
    });
    L.control.attribution({ prefix: false }).addAttribution(
      '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    ).addTo(instance);
    const layers = polygons.current;
    const layer = L.geoJSON(geometry, {
      style: { color: "#fcfcf6", weight: 1, fillOpacity: 0.96 },
      onEachFeature(feature, polygon) {
        if (!(polygon instanceof L.Polygon)) return;
        const id: string = feature.properties.id;
        layers.set(id, polygon);
        polygon.on("click", () => onSelect(id));
        polygon.bindTooltip(document.createElement("span"), { sticky: true });
      }
    }).addTo(instance);
    instance.fitBounds(layer.getBounds(), { padding: [12, 12] });
    view.current = { map: instance, bounds: layer.getBounds() };
    const observer = new ResizeObserver(() => instance.invalidateSize());
    observer.observe(container.current);
    return () => { observer.disconnect(); instance.remove(); layers.clear(); view.current = null; };
  }, [geometry, onSelect]);

  useEffect(() => {
    const polygon = selected && polygons.current.get(selected);
    if (polygon) view.current?.map.fitBounds(polygon.getBounds(), { padding: [28, 28], maxZoom: 12 });
  }, [selected]);

  useEffect(() => {
    for (const [id, polygon] of polygons.current) {
      const result = results.get(id);
      polygon.setStyle({ fillColor: color(result), color: selected === id ? "#132c28" : "#fcfcf6",
                         weight: selected === id ? 3 : 1 });
      const tooltip = document.createElement("span");
      tooltip.textContent = `${districts.get(id)?.name} · ${resultLabel(result)}`;
      polygon.setTooltipContent(tooltip);
      polygon.getElement()?.setAttribute("aria-label", tooltip.textContent);
      if (selected === id) polygon.bringToFront();
    }
  }, [results, selected, districts]);

  return <>
    <div className="map-tools">
      <form onSubmit={event => { event.preventDefault(); if (matches.length) choose(matches[0].id); }}
        onKeyDown={event => { if (event.key === "Escape") setQuery(""); }}
        onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setQuery(""); }}>
        <Icon name="search" />
        <input type="search" aria-label="Поиск района" placeholder="Найти район" value={query}
          onChange={event => setQuery(event.target.value)} />
        {query.trim() && <div className="matches">
          {!matches.length && <p role="status">Район не найден</p>}
          {matches.map(d => <button key={d.id} type="button" onMouseDown={event => event.preventDefault()}
            onClick={() => choose(d.id)}>{d.name}<small>{resultLabel(results.get(d.id))}</small></button>)}
        </div>}
      </form>
      <button className="link" aria-label="Вся карта" title="Вся карта" onClick={() => {
        const current = view.current;
        if (current) current.map.fitBounds(current.bounds, { padding: [12, 12] });
      }}><Icon name="expand" /></button>
    </div>
    <svg width="0" height="0" aria-hidden="true" style={{ position: "absolute" }}>
      <defs><pattern id="missing-district" width="7" height="7" patternUnits="userSpaceOnUse">
        <rect width="7" height="7" fill="#f3f0eb" />
        <path d="M-1 1L1 -1M0 7L7 0M6 8L8 6" stroke={missingColor} strokeWidth="1.5" />
      </pattern></defs>
    </svg>
    <div className="map" ref={container} aria-label="Интерактивная карта районов Москвы" />
  </>;
}

function Charts({ districts, metrics }: { districts: District[]; metrics: Data["metrics"] }) {
  return <div className="charts">
    {Object.entries(metrics).map(([id, metric]) => {
      const max = Math.max(0, ...districts.map(d => d.metrics[id] ?? 0));
      return <div className="chart" key={id}>
        <div className="chart-title">
          <strong>{metric.label}</strong>
          <a href={metric.source} target="_blank" rel="noreferrer">РеалСтат · {new Date(metric.updated + "T00:00:00").toLocaleDateString("ru-RU")}</a>
        </div>
        {districts.map((district, index) => {
          const value = district.metrics[id];
          return <div className="bar-row" key={district.id}>
            {districts.length > 1 && <span>{district.name}</span>}
            <div className="track" aria-hidden="true"><div className="bar" style={{
              width: `${max && value != null ? 100 * value / max : 0}%`,
              background: ["#26896d", "#727fb1", "#b77447", "#427f8f"][index]
            }} /></div>
            <span>{value == null ? "Нет данных" : `${display(value)} / км²`}</span>
          </div>;
        })}
      </div>;
    })}
  </div>;
}

function Dashboard({ data, geometry }: { data: Data; geometry: FeatureCollection }) {
  const defaults = useMemo(() => Object.fromEntries(data.groups.map(group => [group, 50])), [data]);
  const districts = useMemo(() => new Map(data.districts.map(d => [d.id, d])), [data]);
  const [weights, setWeights] = useState(defaults);
  const [price, setPrice] = useState("");
  const [required, setRequired] = useState<string[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [compare, setCompare] = useState<string[]>([]);
  const [showCompare, setShowCompare] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(true);
  const [rankingOpen, setRankingOpen] = useState(true);
  const [path, setPath] = useState(location.pathname);
  const onMap = path === "/";
  const inCatalog = path === "/districts";
  const inSaved = path === "/saved";
  const inChat = path === "/assistant";
  const {user, notice, setNotice} = useAccount();
  const [chatOpen, setChatOpen] = useState(false);
  const previousAccount = useRef(user?.id);
  useEffect(() => {
    if (previousAccount.current && previousAccount.current !== user?.id) {
      setCompare([]); setShowCompare(false); setActive(null);
      setWeights(defaults); setRequired([]); setPrice("");
    }
    previousAccount.current = user?.id;
  }, [user?.id, defaults]);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 6000);
    return () => window.clearTimeout(timer);
  }, [notice, setNotice]);
  const settings = { weights, max_price: price === "" ? null : Number(price), required };
  const comparisonIds = compare.map(id => districts.get(id)!.district_id);
  function applySettings(next: Settings) {
    setWeights(Object.fromEntries(data.groups.map(group => [group, next.weights[group]])));
    setPrice(next.max_price === null ? "" : String(next.max_price));
    setRequired(next.required);
    setSettingsOpen(true);
    setRankingOpen(true);
    setChatOpen(false);
    navigate("/");
  }
  function restore(item: Scenario) {
    applySettings(item.settings);
    setNotice(`«${item.name}» · Пересчёт по текущему снимку ${data.version.slice(0,12)}.`);
    if (item.districts.length) {
      setCompare(item.districts.map(id => data.districts.find(d => d.district_id === id)!.id));
      setShowCompare(true);
      requestAnimationFrame(() => comparisonPanel.current?.scrollIntoView({block: "start"}));
    } else setShowCompare(false);
  }
  const slug = slugFromPath(path);
  const pageDistrict = data.districts.find(d => d.slug === slug);
  useEffect(() => {
    function syncPath() {
      setPath(location.pathname);
      window.scrollTo(0, 0);
    }
    window.addEventListener("popstate", syncPath);
    return () => window.removeEventListener("popstate", syncPath);
  }, []);
  useEffect(() => {
    document.title = inSaved ? "Избранное и сценарии" : inChat ? "Помощник · Районы Москвы" : pageDistrict ? `${pageDistrict.name} · Районы Москвы`
      : inCatalog ? "Каталог районов Москвы" : "Среда · Районы Москвы";
  }, [pageDistrict, inCatalog, inSaved, inChat]);
  const [results, setResults] = useState<Result[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const detail = useRef<HTMLElement>(null);
  const comparisonPanel = useRef<HTMLElement>(null);
  const byId = useMemo(() => new Map(results.map(row => [row.id, row])), [results]);
  const eligible = results.filter(row => row.status === "eligible");
  const excluded = results.filter(row => row.status === "excluded").length;
  const missing = results.filter(row => row.status === "missing");
  const budgetOnly = price !== "" && required.length === 0;
  const missingPrices = budgetOnly && missing.every(row => districts.get(row.id)?.price === null);
  const ready = !loading && !error;
  const selected = active ? districts.get(active) : undefined;
  const selectedResult = selected ? byId.get(selected.id) : undefined;
  const priced = data.districts.filter(d => d.price !== null).length;
  const maxPrice = Math.ceil(Math.max(1, ...data.districts.map(d => d.price ?? 0)) / 10000) * 10000;
  const sliderPrice = Math.min(maxPrice, Math.max(0, Number(price) || 0));
  const shares = ready ? results[0]?.weights : undefined;
  function toggleDistrict(id: string) {
    const next = compare.includes(id) ? compare.filter(item => item !== id) : [...compare, id];
    if (next.length > 4) return;
    setCompare(next);
    if (next.length < 2) setShowCompare(false);
  }

  useEffect(() => { if (active) detail.current?.scrollIntoView({ block: "nearest" }); }, [active]);
  useEffect(() => { if (showCompare) comparisonPanel.current?.scrollIntoView({ block: "start" }); }, [showCompare]);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setLoading(true);
    if (price !== "" && (!Number.isSafeInteger(Number(price)) || Number(price) < 1)) {
      setResults([]);
      setError("Введите целую цену от 1 ₽ за м².");
      setLoading(false);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const result = await api<Result[]>("/api/ranking", {
          method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
          body: JSON.stringify({ weights, max_price: price === "" ? null : Number(price), required })
        });
        if (result.some(row => row.version !== data.version)) throw new Error(versionError);
        if (!controller.signal.aborted) setResults(result);
      } catch (reason) {
        if (!controller.signal.aborted) {
          setResults([]);
          setError(reason instanceof Error ? reason.message : "Ошибка расчёта");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 140);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [weights, price, required, data.version]);

  const comparison = compare.map(id => districts.get(id)!);
  const selection = { compare, toggle: toggleDistrict, locate: (id: string) => {
    setActive(id);
    navigate("/");
  }};
  const pending = loading ? "Пересчёт…" : error;
  function openComparison() {
    if (compare.length < 2) {
      navigate("/districts");
      return;
    }
    navigate("/");
    setShowCompare(true);
    requestAnimationFrame(() => comparisonPanel.current?.scrollIntoView({ block: "start" }));
  }
  return <>
    <header className="top">
      <h1 className="wordmark"><Link path="/"><span className="visually-hidden">Среда · Районы Москвы</span></Link></h1>
      <nav className="navigation" aria-label="Разделы">
        <Link path="/" current={onMap}>Карта</Link>
        <Link path="/districts" current={inCatalog || !!pageDistrict}>Районы</Link>
        <button onClick={openComparison}>Сравнение ({compare.length})</button>
        <Link path="/assistant" current={inChat}>Помощник</Link>
        <Link path="/saved" current={inSaved}>Избранное</Link>
      </nav>
      <div className="top-actions">
        <a href="#sources">Источники<span className="visually-hidden"> данных</span></a>
        <Profile />
      </div>
    </header>
    {notice && <div className="notice" role="status">{notice}<button className="link" onClick={() => setNotice("")}>Закрыть</button></div>}
    <Assistant key={user?.id ?? 0} page={inChat} panel={onMap && chatOpen} close={() => setChatOpen(false)}
      settings={settings} apply={next => {applySettings(next); setNotice("Настройки помощника применены.");}} />
    {inSaved && <Saved data={data} current={{ settings, districts: comparisonIds }} ready={ready}
       selection={selection} results={byId} restore={restore} />}
    <Catalog visible={inCatalog} data={data} results={byId} selection={selection} pending={pending} limit={price} />
    {!inCatalog && !inSaved && !inChat && <main className={onMap
      ? `dashboard map-view${settingsOpen ? "" : " hide-settings"}${rankingOpen ? "" : " hide-ranking"}`
      : "dashboard district-layout"}>
      <aside className="panel settings" id="settings" hidden={onMap && !settingsOpen}>
        <div className="heading"><h2>Критерии</h2><button className="link" title="Сбросить" aria-label="Сбросить" onClick={() => {
          setWeights(defaults); setPrice(""); setRequired([]);
        }}><Icon name="reset" /></button></div>
        <div className="save-settings">
          <Icon name="bookmark" />
          <SaveForm key={user?.id} settings={settings} districts={[]} disabled={!ready} />
        </div>
        <details className="requirements">
          <summary>Обязательные требования{required.length > 0 && <strong> · {required.length}</strong>}</summary>
          <p className="hint" id="require-hint">Нужны все отмеченные условия. Числа показывают, в скольких районах из {data.districts.length} есть подтверждение.</p>
          {data.requirements.map(label => <label className="check" key={label}>
            <input type="checkbox" checked={required.includes(label)} aria-describedby="require-hint"
              onChange={event => setRequired(event.target.checked
                ? [...required, label] : required.filter(item => item !== label))} />
            {label}<span>{data.report.confirmed[label]}</span>
          </label>)}
          <p className="hint">Без подтверждения район не получает места. Балл не меняется.</p>
          {required.length > 0 && <button className="link" onClick={() => setRequired([])}>Снять требования</button>}
        </details>
        <h3 className="visually-hidden">Важность критериев</h3>
        {Object.entries(data.report.disabled).map(([id, reason]) =>
          <p key={id} className="hint">Показатель «{data.metrics[id].label}» исключён. {reason}.</p>)}
        {data.report.disabled_groups.length > 0 &&
          <p className="hint">Нет доступных показателей в группах «{data.report.disabled_groups.join("», «")}».</p>}
        {data.groups.map(group => <div className="slider" key={group}>
          <details><summary>{group}</summary>
            <p className="hint">{data.report.active[group].map(id => data.metrics[id].label).join(" · ")}</p>
          </details>
          <output>{weights[group]} <b>{shares ? share(shares[group]) : "—"}</b></output>
          <input type="range" min="0" max="100" aria-label={group} value={weights[group]}
            style={{ backgroundSize: `${weights[group]}% 3px` }}
            onChange={event => setWeights({ ...weights, [group]: Number(event.target.value) })} />
        </div>)}
        <p className="hint">Процент показывает долю группы в оценке. Нажмите на название, чтобы увидеть состав.</p>
        <h3>Бюджет</h3>
        <label className="price-label">Максимум за м², ₽
          <input type="number" min="1" step="1" placeholder="Без ограничения" value={price} aria-describedby="price-note" onChange={event => setPrice(event.target.value)} />
        </label>
        <input className="budget-slider" type="range" min="0" max={maxPrice} step="1"
          style={{ backgroundSize: `${sliderPrice / maxPrice * 100}% 3px` }}
          aria-label="Лимит цены за м²" aria-valuetext={price ? `${display(Number(price))} ₽/м²` : "Без ограничения"}
          value={sliderPrice}
          onChange={event => setPrice(event.target.value === "0" ? "" : event.target.value)} />
        <p className="hint" id="price-note">Медиана цен предложения на вторичном рынке · {priced} из {data.districts.length} районов.
          <br /><PriceSource data={data} />
          {priced < data.districts.length && <><br />При заданном лимите районы без цены остаются без места.</>}</p>
        <p className="hint">Лимит не меняет баллы. Медиана не гарантирует, что найдётся квартира в пределах бюджета.</p>
      </aside>
      {!onMap ? (pageDistrict
        ? <DistrictPage data={data} district={pageDistrict} row={byId.get(pageDistrict.id)}
            geometry={geometry} selection={selection} pending={pending} />
        : <section className="panel"><h2>Район не найден</h2><Link path="/districts">Вернуться в каталог</Link></section>)
      : <>
      <section className="panel map-panel">
        <h2 className="visually-hidden">Карта районов Москвы</h2>
        <button className="link panel-toggle" aria-controls="settings" aria-expanded={settingsOpen}
          title={settingsOpen ? "Скрыть настройки" : "Показать настройки"}
          onClick={() => setSettingsOpen(!settingsOpen)}><Icon name="left" /><span>Настройки</span></button>
        <DistrictMap geometry={geometry} districts={districts} results={byId} selected={active} onSelect={setActive} />
        <button className="link panel-toggle" aria-controls="ranking" aria-expanded={rankingOpen}
          title={rankingOpen ? "Скрыть рейтинг" : "Показать рейтинг"}
          onClick={() => setRankingOpen(!rankingOpen)}><Icon name="right" /><span>Рейтинг</span></button>
        <div className="legend" aria-label="Легенда карты">
          <span className="scale"><span>0</span>{colors.map(fill => <i key={fill} style={{ background: fill }} />)}<span>100</span></span>
          <span><i style={{ background: excludedColor }} /> Не подходит</span>
          <span><i className="hatched" /> Нет данных</span>
          <span className="meta">Границы OSM · 2026</span>
          <button className="link" aria-expanded={chatOpen} onClick={() => setChatOpen(!chatOpen)}><Icon name="chat" />Чат с помощником</button>
        </div>
      </section>
      <aside className="panel ranking" id="ranking" hidden={!rankingOpen}>
        <div className="heading"><h2>Рейтинг</h2><output aria-live="polite">{ready && `Подходят ${eligible.length} из ${data.districts.length}`}</output></div>
        {ready && (price !== "" || required.length > 0 || missing.length > 0) && <div className="coverage" role="status">
          <span><i style={{ background: excludedColor }} />{budgetOnly ? "Выше лимита" : "Не подходят"} <b>{excluded}</b></span>
          <span><i className="hatched" />{missingPrices ? "Цена неизвестна" : "Недостаточно данных"} <b>{missing.length}</b></span>
        </div>}
        {loading && <p className="hint" role="status">Пересчёт…</p>}
        {!loading && error && <p className="error" role="alert">{error}</p>}
        {!loading && !error && !eligible.length && <p className="hint">Подходящих районов нет. Измените ограничения или сбросьте настройки.</p>}
        <ol className="results">
          {eligible.map(row => {
            const district = districts.get(row.id)!;
            const high = extremes(row)?.high;
            const added = compare.includes(row.id);
            return <li key={row.id}>
              <button className={row.id === active ? "chosen" : ""} onClick={() => setActive(row.id)}>
                <span className="place">{row.rank}</span><span>{district.name}</span><strong>{display(row.score)}</strong>
                <small>{district.price == null ? "Цена неизвестна" : `${display(district.price)} ₽/м²`}
                  {high && <span>Выше всего · {high}</span>}</small>
              </button>
              <button className="quick" aria-label={`${added ? "Убрать из сравнения" : "Сравнить"} · ${district.name}`}
                title={added ? "Убрать из сравнения" : "Добавить к сравнению"}
                disabled={!added && compare.length >= 4} aria-pressed={added}
                onClick={() => toggleDistrict(row.id)}><Icon name={added ? "check" : "plus"} /></button>
            </li>;
          })}
        </ol>
        <button className="primary" disabled={compare.length < 2} onClick={() => setShowCompare(value => !value)}>
          {showCompare ? "Свернуть сравнение" : `Сравнить районы (${compare.length})`}
        </button>
      </aside>
      {selected && <section className="panel detail" ref={detail}>
        <div className="heading"><h2>{selected.name}</h2><button className="link" onClick={() => setActive(null)}>Закрыть</button></div>
        <Link path={districtPath(selected)}>Подробнее о районе</Link>
        <Favorite id={selected.district_id} name={selected.name} />
        <p>{resultLabel(selectedResult)}</p>
        {(selected.price != null || price === "" || !selectedResult) &&
          <p>Медиана цены предложения за м² · {selected.price == null ? "нет данных" : `${display(selected.price)} ₽`} · <PriceSource data={data} /></p>}
        <button className="primary" disabled={compare.length === 4 && !compare.includes(selected.id)}
          onClick={() => toggleDistrict(selected.id)}>{compare.includes(selected.id) ? "Убрать из сравнения" : "Добавить к сравнению"}</button>
        {compare.length === 4 && !compare.includes(selected.id) && <p className="hint">В сравнении уже четыре района.</p>}
        {selectedResult?.score != null && <div className="score-breakdown">
          <h3>Вклад критериев в оценку</h3>
          <dl>
            {data.groups.map(group => <div key={group}><dt>{group} · {share(selectedResult.weights[group])}</dt>
              <dd>{display(selectedResult.contributions[group])}</dd>
            </div>)}
            <div className="score-total"><dt>Итого</dt><dd>{display(selectedResult.score)} из 100</dd></div>
          </dl>
        </div>}
        <Charts districts={[selected]} metrics={data.metrics} />
      </section>}
      {showCompare && <section className="panel detail" ref={comparisonPanel}>
        <div className="heading"><h2>Сравнение районов</h2><button className="link" onClick={() => setShowCompare(false)}>Закрыть</button></div>
        <SaveForm key={user?.id} settings={settings} districts={comparisonIds} disabled={!ready} />
        {ready ? <Comparison data={data} districts={comparison} results={byId} remove={toggleDistrict} />
          : <p role="status">{error || "Пересчёт…"}</p>}
        <Charts districts={comparison} metrics={data.metrics} />
      </section>}
      </>}
    </main>}
    <footer className="source-wrap">
      <section className="panel detail sources" id="sources"><h2>Источники данных</h2>
        <p>Округа · <a href="https://data.mos.ru/opendata/2039">ОМК ТЕ Москвы</a>, 03.02.2025. В выборке {data.districts.length} из 132 районов. Внуково относится к Новомосковскому округу.</p>
        <p>Обязательные требования · открытые данные Правительства Москвы за 2026 год. Учитываем действующие входы и выходы <a href="https://data.mos.ru/opendata/624">метро</a> и <a href="https://data.mos.ru/opendata/62890">ж/д</a>,
          действующие поликлиники для <a href="https://data.mos.ru/opendata/503">взрослых</a> или <a href="https://data.mos.ru/opendata/505">детей</a>,
          записи о <a href="https://data.mos.ru/opendata/629">спортивных объектах</a> и <a href="https://data.mos.ru/opendata/1465">парковых территориях</a>.</p>
        <p>Школы · положительная сумма баллов по <a href="https://www.real-stats.ru/reyting/msk/school-rating-score/">данным РеалСтат о топ-500 RAEX за 2025 год</a>. Нулевой балл не подтверждает отсутствие школы.</p>
        <p className="hint" title={data.version}>Версия данных · {data.version.slice(0, 12)}</p>
        <p>Плотность объектов · <a href="https://www.real-stats.ru/data/">РеалСтат</a>, данные <a href="https://www.openstreetmap.org/copyright">OpenStreetMap (ODbL)</a> от 28.06.2026. Плотность измеряется в объектах на км².</p>
        <p>Границы · © OpenStreetMap, <a href="https://geo2day.com/russia/central_federal_district/moscow.html">выгрузка Geo2day от 26.12.2026</a>. Контуры используются для карты и привязки транспортных выходов. Плотности взяты у РеалСтат. Названия районов в разных источниках могут относиться к разным границам.</p>
        <p>Цены предложения · <PriceSource data={data} />. {data.metadata.sources.price.primary_url
          ? <>Для каждого района Атлас рассчитал медиану цены за м²
          по выборке до 84 свежих объявлений о продаже вторичного жилья на <a href={data.metadata.sources.price.primary_url}>Циане</a>.
          Данные используются в учебном проекте.</>
          : <>Медианы для 1–3-комнатных квартир на вторичном рынке. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.</>}
          {" "}Цена сделки может отличаться.</p>
      </section>
    </footer>
  </>;
}

function App() {
  const [snapshot, setSnapshot] = useState<[Data, FeatureCollection] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([api<Data>("/api/data"), api<FeatureCollection & { version: string }>("/api/geometry")])
      .then(([data, geometry]) => {
        if (geometry.version !== data.version) throw new Error(versionError);
        setSnapshot([data, geometry]);
      }).catch(reason => setError(reason.message));
  }, []);
  if (error) return <p className="boot error" role="alert">{error}</p>;
  return snapshot ? <Dashboard data={snapshot[0]} geometry={snapshot[1]} /> : <p className="boot">Загрузка районов…</p>;
}

createRoot(document.getElementById("root")!).render(<AccountProvider><App /></AccountProvider>);
