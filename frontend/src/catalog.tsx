import { Icon } from "./icon";
import { useState, type MouseEvent, type ReactNode } from "react";
import type { Data, District, Result } from "./main";
import { display, extremes } from "./comparison";
import { Favorite } from "./account";
import { PriceSource } from "./price-source";

export const searchKey = (name: string) => name.toLowerCase().replaceAll("ё", "е").replace(/[^а-яa-z0-9]/g, "");
export const districtPath = (d: District) => "/districts/" + encodeURIComponent(d.slug);
export function slugFromPath(path: string) {
  if (!path.startsWith("/districts/")) return null;
  try {
    return decodeURIComponent(path.slice("/districts/".length));
  } catch {
    return null;
  }
}
export const priceText = (d: District) => d.price == null ? "Цена неизвестна" : `${display(d.price)} ₽/м²`;

export function navigate(path: string) {
  if (location.pathname !== path) history.pushState(null, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function Link({ path, children, current }: { path: string; children: ReactNode; current?: boolean }) {
  function follow(e: MouseEvent<HTMLAnchorElement>) {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(path);
  }
  return <a href={path} aria-current={current ? "page" : undefined} onClick={follow}>{children}</a>;
}

export type Selection = { compare: string[]; toggle: (id: string) => void; locate: (id: string) => void };

export function Actions({ district, selection }: { district: District; selection: Selection }) {
  const added = selection.compare.includes(district.id);
  return <div className="district-actions">
    <Favorite id={district.district_id} name={district.name} />
    <button className="link" onClick={() => selection.locate(district.id)}>На карте</button>
    <button className="compare-pick" aria-pressed={added} disabled={!added && selection.compare.length >= 4}
      onClick={() => selection.toggle(district.id)}><Icon name={added ? "check" : "plus"} />{added ? "В сравнении" : "К сравнению"}</button>
  </div>;
}

type Props = {
  visible: boolean; data: Data; results: Map<string, Result>; selection: Selection;
  pending: string; limit: string;
};

const collator = new Intl.Collator("ru");

export function Catalog({ visible, data, results, selection, pending, limit }: Props) {
  const [query, setQuery] = useState("");
  const [area, setArea] = useState("");
  const [sort, setSort] = useState("score");
  const [descending, setDescending] = useState(true);
  const [onlyEligible, setOnlyEligible] = useState(false);
  const [table, setTable] = useState(false);
  if (!visible) return null;
  const areas = [...new Set(data.districts.map(d => d.area))].sort(collator.compare);
  const term = searchKey(query);
  const rows = data.districts.filter(d => (!area || d.area === area)
    && (!query.trim() || (term && searchKey(d.name).includes(term)))
    && (!onlyEligible || results.get(d.id)?.status === "eligible"));
  const value = (d: District) => sort === "score" ? results.get(d.id)?.score
    : sort === "price" ? d.price : d.metrics[sort];
  rows.sort((a, b) => {
    const nameOrder = collator.compare(a.name, b.name);
    if (sort === "name") return descending ? -nameOrder : nameOrder;
    const x = value(a), y = value(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null) || nameOrder;
    return (descending ? y - x : x - y) || nameOrder;
  });
  const metric = data.metrics[sort];
  function status(district: District) {
    const row = results.get(district.id);
    if (!row) return "Нет оценки";
    if (row.rank !== null) return `№ ${row.rank} в рейтинге`;
    if (row.status === "missing" && limit && district.price === null
        && row.reasons.length === 1) return "Бюджет не проверен";
    return row.reasons.join(". ");
  }
  return <main className="catalog">
    <section className="panel">
      <div className="heading">
        <h2>Каталог районов</h2>
        <div className="view-switch">
          <button aria-pressed={!table} onClick={() => setTable(false)}>Карточки</button>
          <button aria-pressed={table} onClick={() => setTable(true)}>Таблица</button>
        </div>
      </div>
      <div className="catalog-tools">
        <label>Район<input type="search" placeholder="Поиск по названию" value={query} onChange={e => setQuery(e.target.value)} /></label>
        <label>Округ<select value={area} onChange={e => setArea(e.target.value)}>
          <option value="">Все округа</option>{areas.map(a => <option key={a}>{a}</option>)}
        </select></label>
        <label>Сортировка<select value={sort} onChange={e => {
          setSort(e.target.value);
          setDescending(!["price", "name"].includes(e.target.value));
        }}>
          <option value="score">Балл</option><option value="price">Цена за м²</option><option value="name">Название</option>
          {Object.entries(data.metrics).map(([id, m]) => <option key={id} value={id}>{m.label}</option>)}
        </select></label>
        <button className="link" onClick={() => setDescending(!descending)}>{descending ? "↓ По убыванию" : "↑ По возрастанию"}</button>
      </div>
      <div className="catalog-info">
        <b role="status">Найдено {rows.length} из {data.districts.length}</b>
        <label><input type="checkbox" checked={onlyEligible} onChange={e => setOnlyEligible(e.target.checked)} /> Только подходящие</label>
        <span>{limit ? `Лимит ${display(Number(limit))} ₽/м²` : "Без лимита цены"}</span>
        <span>Цены · <PriceSource data={data} /></span>
        <button className="link" onClick={() => {setQuery(""); setArea(""); setOnlyEligible(false); setSort("score"); setDescending(true);}}>Сбросить фильтры</button>
      </div>
      <p className="hint">Места соответствуют рейтингу на карте. Фильтры каталога не меняют оценки.
        {selection.compare.length < 2 && " Для сравнения выберите от двух до четырёх районов."}
        {selection.compare.length === 4 && " Выбрано четыре района. Уберите один, чтобы добавить другой."}</p>
    </section>
    {pending ? <p className="panel" role="status">{pending} <Link path="/">К настройкам</Link></p>
      : !rows.length ? <p className="panel">Районов с такими параметрами нет. Измените запрос или сбросьте фильтры.</p>
      : table ? <div className="matrix catalog-table" tabIndex={0} role="region" aria-label="Таблица районов">
        <table><thead><tr>{["Район", "Округ", "Отбор", "Балл", "Цена за м²", "Действия",
          ...Object.values(data.metrics).map(m => m.label + ", шт./км²")].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody>{rows.map(d => <tr key={d.id}>
            <th scope="row"><Link path={districtPath(d)}>{d.name}</Link></th><td>{d.area}</td>
            <td>{status(d)}</td><td>{display(results.get(d.id)?.score)}</td><td>{priceText(d)}</td>
            <td><Actions district={d} selection={selection} /></td>
            {Object.keys(data.metrics).map(key => <td key={key} className={sort === key ? "best" : ""}>{display(d.metrics[key])}</td>)}
          </tr>)}</tbody>
        </table>
      </div> : <div className="catalog-grid">{rows.map(d => {
        const row = results.get(d.id);
        const high = row && extremes(row)?.high;
        return <article className="panel district-card" key={d.id}>
          <div className="heading"><span className="meta">{d.area} округ</span>
            <b className="district-points">{row?.score == null ? "Нет балла" : `${display(row.score)} / 100`}</b></div>
          <h3><Link path={districtPath(d)}>{d.name}</Link></h3>
          <p>{priceText(d)}</p><p className="hint">{status(d)}</p>
          {metric ? <p className="hint">{metric.label} · {d.metrics[sort] == null ? "Нет данных" : `${display(d.metrics[sort])} / км²`}</p>
            : high && <p className="hint">Сильнее всего · {high}</p>}
          <Actions district={d} selection={selection} />
        </article>;
      })}</div>}
  </main>;
}
