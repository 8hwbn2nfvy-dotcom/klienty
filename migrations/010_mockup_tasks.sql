-- Часы работы с карты: нужны снимку карточки для макета.
ALTER TABLE places ADD COLUMN opening_hours text NOT NULL DEFAULT '';

-- Задачи на сборку макета (кнопка «Сборка М» и страница «Макеты»).
-- card_snapshot — снимок карточки на момент постановки: правки места его не меняют.
CREATE TABLE mockup_tasks (
    id            bigserial PRIMARY KEY,
    place_id      bigint REFERENCES places(id) ON DELETE SET NULL,
    card_snapshot jsonb NOT NULL,
    slug          text NOT NULL UNIQUE,
    mode          text NOT NULL,
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'built', 'error')),
    prompt_text   text NOT NULL,
    mockup_url    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'built' OR mockup_url IS NOT NULL),
    CHECK (mockup_url IS NULL OR mockup_url LIKE 'https://%')
);
-- Не больше одной задачи «в очереди» на одно заведение.
CREATE UNIQUE INDEX mockup_tasks_one_queued ON mockup_tasks (place_id) WHERE status = 'queued';
