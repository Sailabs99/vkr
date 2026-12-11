import { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import L from "leaflet";
import type { FeatureCollection } from "geojson";
import { ParameterGuide, PreferenceAssistant } from "./preference-tabs";
import "leaflet/dist/leaflet.css";
import "./style.css";

type District = { id: string; name: string; metrics: Record<string, number | null>; price: number | null; listing_count: number | null };
type Result = {
  id: string;
  score: number | null;
  status: "eligible" | "excluded" | "missing";
  reasons: string[];
  contributions: Record<string, number | null>;
};
type Metric = { label: string; updated: string; source: string };
type Data = { districts: District[]; groups: string[]; requirements: string[]; metrics: Record<string, Metric> };

const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const display = (value: number | null | undefined) => value == null ? "Нет данных" : number.format(value);
const colors = ["#d9eee8", "#a9d8c8", "#64b99f", "#26896d", "#075843"];
const missingColor = "#c8b7db";
const excludedColor = "#a9adae";
const color = (result: Result | undefined) => {
  if (result?.status === "excluded") return excludedColor;
  if (result?.status !== "eligible" || result.score == null) return missingColor;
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
  const polygons = useRef(new Map<string, L.Path>());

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
        if (!(polygon instanceof L.Path)) return;
        const id: string = feature.properties.id;
        layers.set(id, polygon);
        polygon.on("click", () => onSelect(id));
        polygon.bindTooltip(document.createElement("span"), { sticky: true });
      }
    }).addTo(instance);
    instance.fitBounds(layer.getBounds(), { padding: [12, 12] });
    const observer = new ResizeObserver(() => instance.invalidateSize());
    observer.observe(container.current);
    return () => { observer.disconnect(); instance.remove(); layers.clear(); };
  }, [geometry, onSelect]);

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

  return <div className="map" ref={container} aria-label="Интерактивная карта районов Москвы" />;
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

function Dashboard({ data, geometry, defaults, weights, setWeights }: {
  data: Data; geometry: FeatureCollection; defaults: Record<string, number>;
  weights: Record<string, number>; setWeights: (weights: Record<string, number>) => void;
}) {
  const districts = useMemo(() => new Map(data.districts.map(d => [d.id, d])), [data]);
  const [price, setPrice] = useState("");
  const [required, setRequired] = useState<string[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [compare, setCompare] = useState<string[]>([]);
  const [showCompare, setShowCompare] = useState(false);
  const [results, setResults] = useState<Result[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const detail = useRef<HTMLElement>(null);
  const comparisonPanel = useRef<HTMLElement>(null);
  const byId = useMemo(() => new Map(results.map(row => [row.id, row])), [results]);
  const eligible = results.filter(row => row.status === "eligible");
  const selected = active ? districts.get(active) : undefined;
  const selectedResult = selected ? byId.get(selected.id) : undefined;
  const priced = data.districts.filter(d => d.price !== null).length;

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
  }, [weights, price, required]);

  const comparison = compare.map(id => districts.get(id)!);
  return <main className="dashboard">
      <aside className="panel settings">
        <div className="heading"><h2>Настройки</h2><button className="link" onClick={() => {
          setWeights(defaults); setPrice(""); setRequired([]);
        }}>Сбросить</button></div>
        <h3>Важность критериев</h3>
        {data.groups.map(group => <label className="slider" key={group}>
          <span>{group}</span><output>{weights[group]}</output>
          <input type="range" min="0" max="100" value={weights[group]}
            onChange={event => setWeights({ ...weights, [group]: Number(event.target.value) })} />
        </label>)}
        <h3>Бюджет</h3>
        <label className="price-label">Максимум за м², ₽
          <input type="number" min="1" step="1" placeholder="Без ограничения" value={price} onChange={event => setPrice(event.target.value)} />
        </label>
        <p className="hint">Цены есть для {priced} из {data.districts.length} районов. Медиана объявлений не гарантирует, что в районе есть квартира по вашему бюджету.</p>
        <h3>Обязательные требования</h3>
        {data.requirements.map(label => <label className="check" key={label}>
          <input type="checkbox" checked={required.includes(label)} onChange={event => setRequired(event.target.checked
            ? [...required, label] : required.filter(requirement => requirement !== label))} />{label}
        </label>)}
        <p className="hint">Район должен соответствовать всем отмеченным требованиям.</p>
      </aside>
      <section className="panel map-panel">
        <div className="heading"><h2>Карта районов</h2><span className="meta">Границы OSM · 2021</span></div>
        <DistrictMap geometry={geometry} districts={districts} results={byId} selected={active} onSelect={setActive} />
        <div className="legend" aria-label="Легенда карты">
          <span className="scale"><span>0</span>{colors.map(fill => <i key={fill} style={{ background: fill }} />)}<span>100</span></span>
          <span><i style={{ background: excludedColor }} /> Не подходит</span>
          <span><i style={{ background: missingColor }} /> Нет данных</span>
        </div>
      </section>
      <aside className="panel ranking">
        <div className="heading"><h2>Рейтинг</h2><output aria-live="polite">{eligible.length} / {data.districts.length}</output></div>
        {loading && <p className="hint" role="status">Пересчёт…</p>}
        {!loading && error && <p className="error" role="alert">{error}</p>}
        {!loading && !error && !eligible.length && <p className="hint">Подходящих районов нет. Измените ограничения или сбросьте настройки.</p>}
        <ol className="results">
          {eligible.map(({ id, score }, index) => <li key={id}><button className={id === active ? "chosen" : ""} onClick={() => setActive(id)}>
            <span className="place">{index + 1}</span><span>{districts.get(id)?.name}</span><strong>{display(score)}</strong>
          </button></li>)}
        </ol>
        <button className="primary" disabled={compare.length < 2} onClick={() => setShowCompare(value => !value)}>
          {showCompare ? "Свернуть сравнение" : `Сравнить районы (${compare.length})`}
        </button>
      </aside>
      {selected && <section className="panel detail" ref={detail}>
        <div className="heading"><h2>{selected.name}</h2><button className="link" onClick={() => setActive(null)}>Закрыть</button></div>
        <p>{resultLabel(selectedResult)}</p>
        <p>Медиана цены предложения за м² · {selected.price == null ? "нет данных" : `${display(selected.price)} ₽ · ${selected.listing_count} объявлений · 12.10.2026`}</p>
        {selected.id === "хорошевомневники" && <p className="hint">В выборку по району попали новые дорогие корпуса, это могло повысить медиану.</p>}
        <button className="primary" disabled={compare.length === 4 && !compare.includes(selected.id)} onClick={() => {
          const next = compare.includes(selected.id) ? compare.filter(id => id !== selected.id) : [...compare, selected.id];
          setCompare(next);
          if (next.length < 2) setShowCompare(false);
        }}>{compare.includes(selected.id) ? "Убрать из сравнения" : "Добавить к сравнению"}</button>
        {compare.length === 4 && !compare.includes(selected.id) && <p className="hint">В сравнении уже четыре района.</p>}
        {selectedResult?.score != null && <div className="score-breakdown">
          <h3>Вклад критериев в оценку</h3>
          <dl>
            {data.groups.map(group => <div key={group}><dt>{group}</dt>
              <dd>{display(selectedResult.contributions[group])}</dd>
            </div>)}
            <div className="score-total"><dt>Итого</dt><dd>{display(selectedResult.score)} из 100</dd></div>
          </dl>
        </div>}
        <Charts districts={[selected]} metrics={data.metrics} />
      </section>}
      {showCompare && <section className="panel detail" ref={comparisonPanel}>
        <div className="heading"><h2>Сравнение районов</h2><button className="link" onClick={() => setShowCompare(false)}>Закрыть</button></div>
        <ul className="comparison">{comparison.map(district => <li key={district.id}>
          <strong>{district.name}</strong> · {resultLabel(byId.get(district.id))} · {district.price === null ? "цена неизвестна" : `${display(district.price)} ₽/м²`}
        </li>)}</ul>
        <Charts districts={comparison} metrics={data.metrics} />
      </section>}
      <section className="panel detail sources" id="sources"><h2>Источники данных</h2>
        <p>Плотность объектов · <a href="https://www.real-stats.ru/data/">РеалСтат</a>, данные <a href="https://www.openstreetmap.org/copyright">OpenStreetMap (ODbL)</a> от 28.06.2026. Плотность измеряется в объектах на км².</p>
        <p>Границы · OpenStreetMap, <a href="https://github.com/timurkanaz/Russia_geojson_OSM">слой 2021 года</a>. Например, границы Внукова и Южного Бутова менялись в 2024 году. Плотности взяты из таблиц источника, площадь по этой карте для них не пересчитывается.</p>
        <p>Цены предложения · <a href="https://xn--e1aaogredfgg9i.xn--p1ai/issledovaniya/obyavleniya-i-sdelki-moskva-2026">МетрЭксперт</a>, 12.10.2026. Снимок объявлений о 1–3-комнатных квартирах на вторичном рынке. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.</p>
      </section>
  </main>;
}

const tabs = [
  { id: "map", label: "Карта и рейтинг" },
  { id: "assistant", label: "Помощник" },
  { id: "guide", label: "Что значат параметры" }
] as const;
type Tab = typeof tabs[number]["id"];

function Workspace({ data, geometry }: { data: Data; geometry: FeatureCollection }) {
  const defaults = useMemo(() => Object.fromEntries(data.groups.map(group => [group, 50])), [data.groups]);
  const [weights, setWeights] = useState(defaults);
  const [tab, setTab] = useState<Tab>("map");
  const buttons = useRef<Partial<Record<Tab, HTMLButtonElement>>>({});
  const priced = data.districts.filter(district => district.price !== null).length;

  function openTab(id: Tab) {
    setTab(id);
    buttons.current[id]?.focus();
  }

  return <>
    <header className="top"><div><h1>Районы Москвы</h1><p>Выбор района для поиска жилья</p></div>
      {tab === "map" && <a href="#sources">Источники данных</a>}
    </header>
    <nav className="tab-nav" aria-label="Разделы проекта">
      <div role="tablist" aria-label="Районы Москвы">
        {tabs.map(({ id, label }, index) => <button type="button" role="tab" key={id}
          id={`tab-${id}`} aria-controls={`panel-${id}`} aria-selected={tab === id}
          tabIndex={tab === id ? 0 : -1}
          ref={button => { if (button) buttons.current[id] = button; }}
          onClick={() => setTab(id)}
          onKeyDown={event => {
            let next: number;
            switch (event.key) {
              case "ArrowRight": next = (index + 1) % tabs.length; break;
              case "ArrowLeft": next = (index + tabs.length - 1) % tabs.length; break;
              case "Home": next = 0; break;
              case "End": next = tabs.length - 1; break;
              default: return;
            }
            event.preventDefault();
            openTab(tabs[next].id);
          }}>{label}</button>)}
      </div>
    </nav>
    <div role="tabpanel" id="panel-map" aria-labelledby="tab-map" hidden={tab !== "map"}>
      <Dashboard data={data} geometry={geometry} defaults={defaults} weights={weights} setWeights={setWeights} />
    </div>
    <div role="tabpanel" id="panel-assistant" aria-labelledby="tab-assistant" hidden={tab !== "assistant"}>
      <PreferenceAssistant weights={weights} onOpenMap={() => openTab("map")} />
    </div>
    <div role="tabpanel" id="panel-guide" aria-labelledby="tab-guide" hidden={tab !== "guide"} tabIndex={0}>
      <ParameterGuide priced={priced} total={data.districts.length} />
    </div>
  </>;
}

function App() {
  const [snapshot, setSnapshot] = useState<[Data, FeatureCollection] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([api<Data>("/api/data"), api<FeatureCollection>("/api/geometry")])
      .then(setSnapshot).catch(reason => setError(reason.message));
  }, []);
  if (error) return <p className="boot error" role="alert">{error}</p>;
  return snapshot ? <Workspace data={snapshot[0]} geometry={snapshot[1]} /> : <p className="boot">Загрузка районов…</p>;
}

createRoot(document.getElementById("root")!).render(<App />);
