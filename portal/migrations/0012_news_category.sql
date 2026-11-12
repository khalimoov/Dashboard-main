-- Новости по разделам (views/news.py, CATEGORIES): news — «Новости», announce — «Объявления»,
-- congrats — «Поздравления», event — «Мероприятия». Прежние новости — в «Новостях».
-- updated_by — кто последним изменил (показывается рядом с «изменена»).
ALTER TABLE news ADD COLUMN category text NOT NULL DEFAULT 'news';
ALTER TABLE news ADD COLUMN updated_by bigint REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX news_cat_order ON news (category, pinned DESC, created_at DESC);
