-- Есть ли сайт в карточке на карте по отметке самой карты (2ГИС, фильтр has_site):
-- 'no' — сайта нет, 'yes' — есть (адрес может быть закрыт), '' — карта не сказала.
ALTER TABLE places ADD COLUMN site_on_map text NOT NULL DEFAULT '';
-- 2ГИС теперь спрашивается отдельно «без сайта» и «с сайтом» — старый кэш не про это
DELETE FROM source_fetches WHERE source = '2gis';
