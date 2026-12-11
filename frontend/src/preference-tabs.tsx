import { useState } from "react";

const examples = [
  "Каждый день езжу на работу по железной дороге. Парки тоже важны, остальное менее важно.",
  "Для семьи важнее всего школы и детские сады. Хотелось бы, чтобы в районе были парки.",
  "Больше всего меня интересуют поликлиники и аптеки. Спорт и кафе почти не важны."
];

export function PreferenceAssistant({ weights, onOpenMap }: {
  weights: Record<string, number>;
  onOpenMap: () => void;
}) {
  const [draft, setDraft] = useState("");

  return <main className="tab-content assistant-layout">
    <section className="panel assistant-chat">
      <div className="heading"><h2>Подбор весов</h2><span className="meta">Модель не подключена</span></div>
      <div className="chat-body">
        <p className="chat-intro">Что для вас важнее всего при выборе района? Расскажите, чем пользуетесь часто и без чего можете обойтись.</p>
        <div className="chat-examples">
          <h3>Примеры сообщений</h3>
          {examples.map(example => <button key={example} type="button" onClick={() => setDraft(example)}>{example}</button>)}
        </div>
      </div>
      <div className="chat-composer">
        <label htmlFor="preference-draft">Ваше сообщение</label>
        <textarea id="preference-draft" rows={3} value={draft} aria-describedby="draft-status"
          placeholder="Например, для меня важны станции и парки"
          onChange={event => setDraft(event.target.value)} />
        <div className="chat-actions">
          <p id="draft-status" className="hint">Пока доступен черновик. Отправка появится после подключения модели.</p>
          <button type="button" className="primary" disabled>Отправить</button>
        </div>
      </div>
    </section>
    <aside className="panel current-weights">
      <h2>Текущие веса</h2>
      <dl>
        {Object.entries(weights).map(([group, weight]) => <div key={group}><dt>{group}</dt><dd>{weight}</dd></div>)}
      </dl>
      <button type="button" className="primary" onClick={onOpenMap}>Настроить на карте</button>
    </aside>
  </main>;
}

export function ParameterGuide({ priced, total }: { priced: number; total: number }) {
  return <main className="tab-content guide">
    <section className="panel guide-intro">
      <h2>Что значат параметры</h2>
      <p>Веса определяют порядок районов в рейтинге. Бюджет и обязательные требования определяют, какие районы попадут в список.</p>
    </section>
    <section className="panel guide-criteria">
      <h3>Пять критериев рейтинга</h3>
      <dl>
        <div><dt>Транспорт</dt><dd>Станции метро, железной дороги и крупные транспортные узлы.</dd></div>
        <div><dt>Образование</dt><dd>Школы и детские сады. Учитывается плотность объектов, качество обучения и наличие мест не оценивались.</dd></div>
        <div><dt>Здравоохранение</dt><dd>Поликлиники, больницы, врачебные кабинеты и аптеки.</dd></div>
        <div><dt>Озеленение</dt><dd>Количество парков и садов на км². Большой парк и маленький сад учитываются как отдельные объекты, независимо от их площади.</dd></div>
        <div><dt>Спорт и досуг</dt><dd>Спортивные объекты, кафе, рестораны и точки быстрого питания. Плотности спортивных объектов и заведений питания вносят равный вклад внутри группы.</dd></div>
      </dl>
      <p className="guide-note"><strong>Что такое плотность.</strong> Если в районе 10 школ на 5 км², плотность равна 2 школам на км². По этой цифре нельзя узнать, сколько идти до ближайшей школы.</p>
    </section>
    <section className="panel">
      <h3>Веса от 0 до 100</h3>
      <p>Чем больше вес, тем сильнее критерий влияет на итог. Ноль убирает критерий из расчёта. Если вес 100 у транспорта и 50 у образования, а остальные равны нулю, транспорт влияет вдвое сильнее образования. Для расчёта нужен хотя бы один вес больше нуля.</p>
    </section>
    <section className="panel">
      <h3>Максимум за м², ₽</h3>
      <p>Введите максимальную цену квадратного метра. В выдачу попадут районы, где медиана цен объявлений равна лимиту или ниже. Если лимит пустой, цена не влияет на выдачу. Сейчас цены есть у {priced} из {total} районов. При включённом лимите районы без цены помечаются как «Нет данных».</p>
      <p>Медиана — середина цен в выборке. Она даёт ориентир по району, а цены отдельных квартир могут отличаться.</p>
    </section>
    <section className="panel">
      <h3>Обязательные требования</h3>
      <p>Отметьте объекты, без которых район вам не подходит. Можно выбрать станции или крупные транспортные узлы, парки или сады, спортобъекты, поликлиники, больницы или врачебные кабинеты. Район должен пройти все отмеченные проверки.</p>
      <p>Фильтр опирается на записи в выгрузке. Если наличие не подтверждено, район будет помечен как «Нет данных».</p>
    </section>
    <section className="panel">
      <h3>Балл и цвета на карте</h3>
      <p>Чем выше балл из 100, тем лучше район подходит под выбранные веса в рамках этой выборки. Тёмно-зелёный цвет означает высокий балл, серый — район не проходит ограничения, фиолетовый — данных для проверки не хватает.</p>
      <p>В карточке района видно, сколько баллов добавил каждый критерий. После сброса у всех критериев вес 50, бюджет пустой, обязательные требования сняты.</p>
    </section>
  </main>;
}
