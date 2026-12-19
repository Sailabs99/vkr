import math
from statistics import fmean
from dataclasses import dataclass


def metric_means(districts, metrics):
    means = {}
    for metric in metrics:
        known = [d["metrics"][metric] for d in districts if d["metrics"][metric] is not None]
        means[metric] = fmean(known) if known else None
    return means


def normalize(values, maximize=True):
    known = [value for value in values if value is not None]
    if not known or min(known) == max(known):
        return [None for _ in values]
    low, high = min(known), max(known)
    return [
        None if value is None else
        ((value - low) if maximize else (high - value)) / (high - low)
        for value in values
    ]


def normalize_weights(weights, available=None):
    if any(not math.isfinite(value) or not 0 <= value <= 100 for value in weights.values()):
        raise ValueError("Вес должен быть числом от 0 до 100.")
    if available is not None:
        weights = {key: value for key, value in weights.items() if key in available}
    total = sum(weights.values())
    if not total:
        raise ValueError("Увеличьте вес хотя бы одной доступной группы.")
    return {group: value / total for group, value in weights.items() if value}


@dataclass
class Model:
    scores: dict[str, dict[str, float | None]]
    normalized: dict[str, dict[str, float | None]]
    active: dict[str, list[str]]
    disabled: dict[str, str]


def prepare_model(districts, groups) -> Model:
    columns, active, disabled = {}, {}, {}
    for group, metrics in groups.items():
        for metric in metrics:
            values = [district["metrics"].get(metric) for district in districts]
            column = normalize(values)
            if all(value is None for value in column):
                disabled[metric] = ("Нет наблюдений" if all(value is None for value in values)
                                    else "Все известные значения равны")
                continue
            columns[metric] = column
            active.setdefault(group, []).append(metric)
    scores, normalized = {}, {}
    for index, district in enumerate(districts):
        key = district["id"]
        normalized[key] = {metric: column[index] for metric, column in columns.items()}
        scores[key] = {}
        for group, metrics in active.items():
            values = [normalized[key][metric] for metric in metrics]
            scores[key][group] = None if None in values else sum(values) / len(values)
    return Model(scores, normalized, active, disabled)


def group_scores(districts, groups):
    return prepare_model(districts, groups).scores


def evaluate(districts, scores, weights, max_price=None, required=()):
    available = next(iter(scores.values()), {})
    normalized = normalize_weights(weights, available)
    names = {d["id"]: d.get("name", d["id"]) for d in districts}
    results = []
    for district in districts:
        groups = scores[district["id"]]
        missing, excluded = [], []
        if max_price is not None:
            price = district["price"]
            if price is None:
                missing.append("Нет данных о цене")
            elif price > max_price:
                excluded.append("Цена выше лимита")
        for requirement in required:
            flag = district["flags"].get(requirement)
            if flag is None:
                missing.append(f"Нет подтверждения: {requirement}")
            elif flag is False:
                excluded.append(f"Не выполнено: {requirement}")
        contributions = {
            group: 0.0 if group not in normalized else
            None if value is None else 100 * normalized[group] * value
            for group, value in groups.items()
        }
        score = None
        if any(groups[group] is None for group in normalized):
            missing.append("Не хватает показателей для оценки")
        else:
            # Строгое ограничение шкалы при погрешности двоичной арифметики.
            score = min(100.0, math.fsum(value for value in contributions.values() if value is not None))
        status = "excluded" if excluded else "missing" if missing else "eligible"
        results.append({"id": district["id"], "score": score, "status": status,
                        "reasons": excluded + missing, "contributions": contributions,
                        "group_scores": groups, "weights": {g: normalized.get(g, 0) for g in groups}})
    results.sort(key=lambda row: (
        row["status"] != "eligible", -(row["score"] or 0),
        names[row["id"]].casefold().replace("ё", "е"), row["id"]
    ))
    for rank, row in enumerate(results, 1):
        row["rank"] = rank if row["status"] == "eligible" else None
    return results
