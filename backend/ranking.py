import math


def normalize(values, maximize=True):
    known = [value for value in values if value is not None]
    if not known:
        return [None for _ in values]
    low, high = min(known), max(known)
    return [
        None if value is None else 0.5 if low == high else
        ((value - low) if maximize else (high - value)) / (high - low)
        for value in values
    ]


def normalize_weights(weights):
    if any(not math.isfinite(value) or not 0 <= value <= 100 for value in weights.values()):
        raise ValueError("Вес должен быть числом от 0 до 100.")
    total = sum(weights.values())
    if not total:
        raise ValueError("Увеличьте вес хотя бы одной группы.")
    return {group: value / total for group, value in weights.items() if value}


def group_scores(districts, groups):
    columns = {
        metric: normalize([district["metrics"].get(metric) for district in districts])
        for metrics in groups.values() for metric in metrics
    }
    scores = {}
    for index, district in enumerate(districts):
        scores[district["id"]] = {}
        for group, metrics in groups.items():
            values = [columns[metric][index] for metric in metrics]
            scores[district["id"]][group] = (
                None if None in values else sum(values) / len(values)
            )
    return scores


def evaluate(districts, scores, weights, max_price=None, required=()):
    normalized = normalize_weights(weights)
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
                        "reasons": excluded + missing, "contributions": contributions})
    return sorted(results, key=lambda row: (
        row["status"] != "eligible", -(row["score"] or 0), row["id"]
    ))
