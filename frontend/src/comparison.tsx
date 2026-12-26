import type { Data, District, Result } from "./main";

const numeric = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
export const display = (value: number | null | undefined) => value == null ? "Нет данных" : numeric.format(value);
export const share = (weight: number) => `${display(100 * weight)} %`;

// Сопоставляем нормированные оценки групп. Нулевой вес исключает группу из пояснения.
export function extremes(row: Result) {
  const entries = Object.entries(row.group_scores)
    .filter(([group, score]) => row.weights[group] > 0 && score != null)
    .sort((a, b) => b[1]! - a[1]!);
  if (entries.length < 2 || entries[0][1] === entries.at(-1)![1]) return null;
  const names = (value: number | null) => entries.filter(([, score]) => score === value).map(([name]) => name).join(", ");
  return { high: names(entries[0][1]), low: names(entries.at(-1)![1]) };
}

type Props = {
  data: Data;
  districts: District[];
  results: Map<string, Result>;
  remove: (id: string) => void;
};

export function Comparison({ data, districts, results, remove }: Props) {
  const rows = districts.map(d => results.get(d.id)!);
  const sides = rows.map(extremes);
  function values(label: string, cells: (number | null)[], direction: "min" | "max" | null, bars = false) {
    const known = cells.filter((x): x is number => x !== null);
    const best = direction && new Set(known).size > 1 ? Math[direction](...known) : undefined;
    return <tr key={label}>
      <th scope="row">{label}</th>
      {cells.map((value, i) => <td key={districts[i].id} className={value === best ? "best" : ""}>
        {value === best && <span aria-label="Лучшее значение">✓ </span>}{display(value)}
        {bars && value !== null && <div className="track"><div className="bar" style={{ width: `${value}%` }} /></div>}
      </td>)}
    </tr>;
  }
  return <>
    <p className="hint">✓ Лучшее значение среди выбранных районов. Для цены лучше меньше, для плотностей и оценок — больше. Цена влияет только на отбор. <a href="#sources">Источники данных</a></p>
    <div className="matrix" tabIndex={0} role="region" aria-label="Сравнительная таблица">
      <table>
        <thead><tr><th scope="col">Показатель</th>{districts.map(d => <th scope="col" key={d.id}>
          {d.name} <button className="link" aria-label={`Убрать ${d.name} из сравнения`} onClick={() => remove(d.id)}>×</button>
        </th>)}</tr></thead>
        <tbody>
          <tr><th scope="row">Отбор</th>{rows.map(row => <td key={row.id}>
            {row.rank !== null ? `Место: ${row.rank}` : row.reasons.join(". ")}
          </td>)}</tr>
          {values("Цена, ₽/м²", districts.map(d => d.price), "min")}
          {values("Оценка из 100", rows.map(r => r.score), "max")}
          <tr><th scope="row">Сильнее всего</th>{sides.map((s, i) => <td key={rows[i].id}>{s?.high ?? "—"}</td>)}</tr>
          <tr><th scope="row">Слабее всего</th>{sides.map((s, i) => <td key={rows[i].id}>{s?.low ?? "—"}</td>)}</tr>
        </tbody>
        <tbody>
          <tr><th colSpan={rows.length + 1}>Вклад в оценку, баллы из 100</th></tr>
          {data.groups.map(group => values(`${group} · ${share(rows[0].weights[group])}`,
            rows.map(r => r.contributions[group]), "max", true))}
        </tbody>
        <tbody>
          <tr><th colSpan={rows.length + 1}>Обязательные требования</th></tr>
          {data.requirements.map(label => <tr key={label}><th scope="row">{label}</th>
            {districts.map(d => <td key={d.id}>{d.flags[label] == null ? "Нет данных" : d.flags[label] ? "Да" : "Нет"}</td>)}
          </tr>)}
        </tbody>
        <tbody>
          <tr><th colSpan={rows.length + 1}>Плотность, объектов на км²</th></tr>
          {Object.entries(data.metrics).map(([id, metric]) =>
            values(metric.label, districts.map(d => d.metrics[id]), metric.direction))}
        </tbody>
      </table>
    </div>
    <p className="hint">Сильные и слабые стороны определяются по оценкам групп до умножения на вес. Учитываются только группы с положительным весом. Прочерк означает, что сравнить группы нельзя. Итог рассчитан до округления вкладов.</p>
  </>;
}
