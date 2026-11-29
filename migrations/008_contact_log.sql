-- Отметки контакта: по какому каналу связался, когда и ответили ли.
-- По ним страница «В работе» показывает, какой канал работает.
CREATE TABLE contact_log (
    id           bigserial PRIMARY KEY,
    place_id     bigint NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    channel      text NOT NULL,          -- call / whatsapp / telegram / instagram / vk / site / email / other
    contacted_at timestamptz NOT NULL DEFAULT now(),
    answered     boolean,                -- NULL — ждём ответа, true — ответили, false — не ответили
    answered_at  timestamptz
);
CREATE INDEX contact_log_place_idx ON contact_log (place_id);

-- Контакты из OpenStreetMap теперь берутся из всех тегов (все номера, WhatsApp номером и т. п.).
-- Сбрасываем суточный кэш запросов к карте, чтобы следующий поиск перечитал контакты.
DELETE FROM source_fetches;
