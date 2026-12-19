"""Локальные предложения. Настройки меняет только пользователь в интерфейсе."""
import re
from typing import Protocol

from .settings import Settings


class AIProvider(Protocol):
    def suggest(self, message: str, current: Settings) -> dict: ...


GROUPS = ("Транспорт", "Образование", "Здравоохранение", "Озеленение", "Спорт и досуг")
PRESETS = [
    (r"семь|семе[йь]|ребен|деть|детск", (60, 100, 85, 80, 35), "Для семьи предлагаю выделить образование и медицину."),
    (r"удален|дистанцион|из дома", (30, 30, 60, 100, 85), "Для работы из дома предлагаю акцент на озеленении и досуге."),
    (r"молод|специалист|студент", (100, 30, 40, 55, 90), "Для молодого специалиста предлагаю выделить транспорт и досуг."),
]
TERMS = ("транспорт|метро", "образован|школ", "здравоохран|здоров|медицин", "озелен|парк", "спорт|досуг")


def clarify(question):
    return {"text": "Уточните запрос. Настройки не изменены.", "status": "clarify",
            "questions": [question], "changes": {}}


class MockAIProvider:
    def suggest(self, message: str, current: Settings) -> dict:
        text = message.lower().replace("ё", "е")
        changes, notes = {}, []
        weights = {}
        for pattern, preset, note in PRESETS:
            if re.search(pattern, text):
                weights = {g: w for g, w in zip(GROUPS, preset) if g in current.weights}
                notes.append(note)
                break
        if re.search(r"без (?:лимита|ограничени|бюджета)|(?:убер|сними|отключ|сброс)\w* (?:лимит|бюджет|ограничени)", text):
            changes["max_price"] = None
            notes.append("Предлагаю снять лимит цены.")
        else:
            numbers = re.finditer(r"(?<![\d.,-])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:\s*(тыс\w*|[кk])\b)?", text)
            price = next((m for m in numbers if m[2] or len(m[1]) >= 5
                          or re.search(r"(?:лимит|бюджет|цен[ауые])\D{0,14}$", text[:m.start()])
                          or re.match(r"\s*(?:₽|руб)", text[m.end():])), None)
            if price:
                if re.search(r"\d[.,]\d|млн|миллион|[-−]\s*\d", text):
                    return clarify("Укажите целое число рублей за м², например 400 000.")
                limit = int("".join(price[1].split())) * (1000 if price[2] else 1)
                if not 1 <= limit <= 2**53 - 1:
                    return clarify("Какой положительный лимит в рублях за м² установить?")
                changes["max_price"] = limit
                notes.append("Предлагаю изменить лимит за м². Цена влияет только на отбор.")
            elif re.search(r"бюджет|лимит", text):
                return clarify("Какой лимит в рублях за м² задать?")
            if price:
                text = text[:price.start()] + " " + text[price.end():]
        for group, pattern in zip(GROUPS, TERMS):
            if group not in current.weights or not re.search(rf"\b(?:{pattern})", text):
                continue
            explicit = re.search(rf"\b(?:{pattern})\w*\s*(?:на|до|=|:)?\s*(\d+)\b", text)
            if explicit:
                weight = int(explicit[1])
                if weight > 100:
                    return clarify("Укажите важность группы от 0 до 100.")
            elif re.search(r"меньше|сниз|уменьш", text):
                weight = max(0, current.weights[group] - 20)
            elif re.search(r"важн|повысь|больше|увелич|приоритет", text):
                weight = min(100, current.weights[group] + 20)
            else:
                continue
            weights[group] = weight
            notes.append(f"Предлагаю изменить важность группы «{group}».")
        if weights:
            changes["weights"] = weights
        if not changes:
            return clarify("Попробуйте «Для семьи», «Работаю из дома» или «Лимит 400 000 ₽ за м²».")
        return {"text": " ".join(notes), "status": "proposal", "questions": [], "changes": changes}
