import { useEffect, useRef } from "react";
import L from "leaflet";
import type { FeatureCollection } from "geojson";
import type { Data, District, Result } from "./main";
import { Actions, Link, priceText, type Selection } from "./catalog";
import { display, share } from "./comparison";
import { PriceSource } from "./price-source";

const registerFields = [
  ["metro", "Выходы метро"], ["rail", "Проходы ж/д станций"],
  ["adult", "Взрослые поликлиники"], ["child", "Детские поликлиники"],
  ["park", "Парковые территории"], ["sport", "Спортивные объекты"],
] as const;

const plurals = new Intl.PluralRules("ru-RU", { maximumFractionDigits: 2 });
function pointLabel(value: number) {
  const form = plurals.select(value);
  return `${display(value)} ${form === "one" ? "балл" : form === "many" ? "баллов" : "балла"}`;
}

function Boundary({ geometry, district }: { geometry: FeatureCollection; district: District }) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const feature = geometry.features.find(f => f.properties?.id === district.id);
    if (!container.current || !feature) return;
    const map = L.map(container.current, { attributionControl: false, scrollWheelZoom: false, zoomSnap: 0.25 });
    const polygon = L.geoJSON(feature, { style: { color: "#084f41", weight: 2, fillOpacity: 0.32 } }).addTo(map);
    const fit = () => map.invalidateSize().fitBounds(polygon.getBounds(), { padding: [18, 18], animate: false });
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(container.current);
    return () => { observer.disconnect(); map.remove(); };
  }, [district, geometry]);
  return <figure className="boundary">
    <div ref={container} aria-label={`Граница района ${district.name}`} />
    <figcaption>Граница · <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a>, 2026</figcaption>
  </figure>;
}

function Radar({ groups, row }: { groups: string[]; row: Result }) {
  if (groups.length < 3 || groups.some(g => row.group_scores[g] == null)) {
    return <p className="hint">Для лепестковой диаграммы нужны оценки всех групп и не менее трёх осей.</p>;
  }
  const point = (index: number, scale: number) => {
    const angle = 2 * Math.PI * index / groups.length;
    return [150 + 104 * Math.sin(angle) * scale, 138 - 104 * Math.cos(angle) * scale];
  };
  const ring = (scale: number) => groups.map((_, i) => point(i, scale).join(",")).join(" ");
  return <svg className="radar" viewBox="0 0 300 274" role="img" aria-label="Оценки групп до применения весов">
    {[1, .75, .5, .25].map(k => <polygon key={k} points={ring(k)} fill="var(--paper)" stroke="var(--line)" />)}
    {groups.map((g, i) => {
      const [x, y] = point(i, 1);
      const [tx, ty] = point(i, 1.18);
      return <g key={g}><line x1="150" y1="138" x2={x} y2={y} stroke="var(--line)" />
        <text x={tx} y={ty + 5} textAnchor="middle" fill="#084f41" fontWeight="bold">{i + 1}</text></g>;
    })}
    <polygon points={groups.map((g, i) => point(i, row.group_scores[g]!).join(",")).join(" ")}
      fill="#54a588" fillOpacity=".27" stroke="#084f41" strokeWidth="2" />
    {groups.map((g, i) => {
      const [cx, cy] = point(i, row.group_scores[g]!);
      return <circle key={g} cx={cx} cy={cy} r="4" fill="#084f41"><title>{g} · {display(100 * row.group_scores[g]!)}</title></circle>;
    })}
  </svg>;
}

function Breakdown({ row, groups }: { row: Result; groups: string[] }) {
  const known = groups.filter(g => row.contributions[g] != null && row.weights[g] > 0);
  const max = Math.max(...known.map(g => row.contributions[g]!));
  const leaders = known.filter(g => row.contributions[g] === max);
  return <section className="panel">
    <h2>Как сложилась оценка</h2>
    <p className="hint">На диаграмме видны оценки групп до применения весов. Центр — 0, внешний край — 100. Номера осей соответствуют строкам таблицы.</p>
    <div className="analysis-grid">
      <Radar groups={groups} row={row} />
      <div className="matrix breakdown-matrix" tabIndex={0} role="region" aria-label="Вклад групп в баллы района">
        <table>
          <thead><tr><th>Группа</th><th>Из 100</th><th>Доля</th><th>Вклад, баллы</th></tr></thead>
          <tbody>{groups.map((g, i) => <tr key={g}>
            <th scope="row">{i + 1}. {g}</th>
            <td>{display(row.group_scores[g] == null ? null : 100 * row.group_scores[g]!)}</td>
            <td>{share(row.weights[g])}</td>
            <td>{display(row.contributions[g])}
              {row.contributions[g] !== null && <div className="track"><div className="bar" style={{width: `${row.contributions[g]}%`}} /></div>}
            </td>
          </tr>)}</tbody>
          <tfoot><tr><th scope="row">Итого</th><td /><td>100 %</td><td><strong>{display(row.score)}</strong></td></tr></tfoot>
        </table>
      </div>
    </div>
    {row.score != null && max > 0 && <p>Наибольший вклад {leaders.length === 1 ? "дала группа" : "дали группы"} «{leaders.join("», «")}» — {pointLabel(max)}{leaders.length > 1 ? " каждая" : ""}.</p>}
    <p className="hint">Вклад равен оценке группы из 100, умноженной на её долю. Группы с нулевым весом не влияют на результат. Итог округляется после сложения.</p>
  </section>;
}

type Props = {
  data: Data; district: District; row?: Result; pending: string; geometry: FeatureCollection; selection: Selection;
};

export function DistrictPage({ data, district, row, pending, geometry, selection }: Props) {
  const comparable = Object.keys(data.metrics).filter(k => data.means[k] != null && district.metrics[k] != null);
  const above = comparable.filter(k => district.metrics[k]! > data.means[k]!);
  return <article className="district-page">
    <section className="panel district-overview">
      <div>
        <Link path="/districts">‹ Все районы</Link>
        <h2>{district.name}</h2>
        <p>{district.area} административный округ · <a href="#sources">ОМК ТЕ, 2025</a></p>
        <div className="district-score">
          {pending ? <span role="status">{pending}</span> : <>
            <strong>{row?.score == null ? "Нет оценки" : `${display(row.score)} из 100`}</strong>
            <span>{row?.rank ? `Место в рейтинге · ${row.rank}` : row?.reasons.join(". ")}</span>
          </>}
        </div>
        <b>{priceText(district)}</b>
        {row?.score === null && <p className="hint">Не хватает показателей для оценки по выбранным группам.</p>}
        <p className="hint">{district.price == null ? "При включённом лимите район без цены не получает места."
          : <>Медиана цен предложения на вторичном рынке · <PriceSource data={data} />.
            {data.metadata.sources.price.primary_url
              ? ` Во всей выдаче Циана — ${display(district.listing_count)} объявл. Для расчёта брали до 84 свежих предложений.`
              : ` Объявлений в выборке — ${display(district.listing_count)}.`}</>}</p>
        {comparable.length > 0 && <p>Плотность объектов выше среднего по выборке для {above.length} из {comparable.length} показателей.
          {above.length > 0 && ` Среди них — ${above.slice(0, 2).map(k => data.metrics[k].label.toLowerCase()).join(", ")}.`}</p>}
        <Actions district={district} selection={selection} />
      </div>
      <Boundary geometry={geometry} district={district} />
    </section>
    <section className="panel">
      <h2>Инфраструктура по реестрам</h2>
      <dl className="registers">
        {registerFields.map(([key, title]) => <div key={key}>
          <dt>{title}</dt><dd>{district.infrastructure[key] ?? "—"}</dd>
        </div>)}
        <div><dt>Баллы школ RAEX · 2025</dt><dd>{display(district.school_score)}</dd></div>
      </dl>
      <p className="hint">Указано число записей в <a href="#sources">реестрах</a>. У одной станции может быть несколько выходов. Прочерк означает, что подтверждения нет. Эти данные влияют только на отбор по требованиям.</p>
    </section>
    {!pending && row && <Breakdown row={row} groups={data.groups} />}
    <section className="panel">
      <h2>Плотность объектов на км²</h2>
      <p className="hint">Среднее рассчитано по известным значениям всех {data.districts.length} районов до фильтрации. Плотность не показывает пешую доступность.</p>
      <div className="matrix statistics" tabIndex={0} role="region" aria-label="Статистика района">
        <table><thead><tr><th>Показатель</th><th>Район</th><th>Среднее</th><th>Разница</th></tr></thead>
          <tbody>{Object.entries(data.metrics).map(([id, metric]) => {
            const value = district.metrics[id], mean = data.means[id];
            const delta = value == null || mean == null ? null : value - mean;
            return <tr key={id}><th scope="row"><a href={metric.source} target="_blank" rel="noreferrer">{metric.label}</a></th>
              <td>{display(value)}</td><td>{display(mean)}</td><td>{delta != null && delta >= .005 ? "+" : ""}{display(delta)}</td></tr>;
          })}</tbody>
        </table>
      </div>
    </section>
  </article>;
}
